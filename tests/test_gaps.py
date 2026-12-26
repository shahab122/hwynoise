import numpy as np
import geopandas as gpd
from shapely.geometry import LineString, box

from hwynoise import gaps, noise
from hwynoise.settings import Settings

CRS = "EPSG:26917"


def scene():
    """An east-west road without access control, one side street to the north at x=500,
    a row of lots fronting the road on the north side, and a lot backing onto a local street."""
    roads = gpd.GeoDataFrame(dict(ROADWAY=["R"], road_access=["none"]), geometry=[LineString([(0, 0), (1000, 0)])], crs=CRS)
    side = gpd.GeoDataFrame(dict(NAME=["Side St", "Main road in TIGER", "Back St"]), geometry=[
        LineString([(500, 0), (500, 300)]),           # side street, north only
        LineString([(100, 0), (160, 0)]),             # a TIGER piece of the road itself: not a side street
        LineString([(700, 90), (900, 90)])], crs=CRS)  # local street behind lots at x 700-900
    lots = [box(x, 15, x + 30, 60) for x in range(100, 400, 30)]          # front the road
    lots += [box(x, 40, x + 30, 85) for x in range(700, 900, 30)]         # closer to Back St than to the road? no: see test
    parcels = gpd.GeoDataFrame(dict(PARCEL_ID=[str(i) for i in range(len(lots))]), geometry=lots, crs=CRS)
    return roads, side, parcels


def test_access_points():
    roads, side, parcels = scene()
    s = Settings()
    pts = gaps.access_points(roads, side, parcels, s, verbose=False)
    st = pts[pts.kind == "street"]
    assert len(st) == 1 and abs(st.geometry.iloc[0].coords[0][0] - 500) < 1     # only the real side street
    dw = pts[pts.kind == "driveway"]
    xs = sorted(round(g.coords[0][0]) for g in dw.geometry)
    assert xs == [115 + 30 * i for i in range(10)]                                # one per fronting lot, none behind Back St


def test_cut_wall_and_noise():
    roads, side, parcels = scene()
    s = Settings()
    pts = gaps.access_points(roads, side, parcels, s, verbose=False)
    wall = LineString([(50, 12), (950, 12)])
    cut, n = gaps.cut_wall(wall, pts, s)
    assert n == 11 and cut.geom_type == "MultiLineString"
    # openings: 10 driveways (8 m) + 1 street (20 m); pieces shorter than 15 m between driveways are dropped
    assert cut.length < wall.length - 10 * 8 - 20 + 1
    # a home behind the side street opening gets less reduction than with a continuous wall
    P = noise.make_pieces(gpd.GeoDataFrame(dict(n_auto=[3000.], n_mt=[100.], n_ht=[100.], speed_mph=[55.]),
                                           geometry=roads.geometry, crs=CRS), 15)
    x, y = np.array([500.]), np.array([60.])
    open_ = noise.leq(x, y, P, noise.NO_WALLS)
    full = noise.leq(x, y, P, noise.wall_segments([wall], [16]))
    gap = noise.leq(x, y, P, noise.wall_segments([cut], [16]))
    assert open_[0] - full[0] > 7 and open_[0] - gap[0] < open_[0] - full[0] - 2


def test_cut_wall_without_points():
    wall = LineString([(0, 10), (100, 10)])
    w, n = gaps.cut_wall(wall, None, Settings())
    assert w is wall and n == 0


def test_tiny_parcels_get_one_driveway_per_stretch():
    roads, side, _ = scene()
    tiny = [box(x, 20, x + 3, 30) for x in range(600, 690, 3)]        # 30 slivers along 90 m
    parcels = gpd.GeoDataFrame(dict(PARCEL_ID=[str(i) for i in range(len(tiny))]), geometry=tiny, crs=CRS)
    pts = gaps.access_points(roads, side, parcels, Settings(), verbose=False)
    assert (pts.kind == "driveway").sum() == 4                         # 600, 625, 650, 675 (25 m apart)
