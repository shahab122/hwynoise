"""Where side streets and driveways meet roads without access control, and the wall gaps they need.

On limited-access highways a noise wall can run unbroken along the right of way. On a high-speed road with
side streets and driveways (FDOT access control "none"), every access point needs an opening, and the
openings let noise through. This module finds those access points and cuts candidate walls there, so the
noise model credits only the wall pieces that could be built.

Side streets come from the Census TIGER/Line road network (TIGERweb), which covers the whole country.
Driveways are inferred from parcels: a parcel next to the road whose nearest street is the road itself
is assumed to have one driveway onto it, at the middle of its frontage. Corner lots and lots that back onto
the road (a local street is closer) get none.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import geopandas as gpd
import shapely
from shapely.geometry import LineString, MultiLineString, Point, box
from shapely.ops import nearest_points, substring

from . import arcgis
from .settings import Settings

TIGER = "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/Transportation/MapServer"
TIGER_LAYERS = (6, 8)          # secondary roads (72k-1k scale) and local roads
NO_CONTROL = ("none",)          # driveways are only assumed where FDOT records no access control
STREET_GAPS = ("none", "partial")


def side_roads(roads, crs, cache, verbose=True):
    """TIGER secondary and local roads around the screened roads without full access control."""
    sub = roads[roads.road_access.isin(STREET_GAPS)]
    if not len(sub):
        return gpd.GeoDataFrame(geometry=[], crs=crs)
    bb = gpd.GeoSeries([box(*sub.total_bounds).buffer(500)], crs=crs).to_crs(4326).total_bounds
    name = "side_roads_" + "_".join(f"{v:.3f}" for v in bb)

    def fetch():
        parts = [arcgis.query(f"{TIGER}/{k}", crs, bbox=bb, fields="MTFCC,NAME") for k in TIGER_LAYERS]
        parts = [p for p in parts if len(p)]
        return gpd.GeoDataFrame(pd.concat(parts, ignore_index=True), crs=crs) if parts else gpd.GeoDataFrame(geometry=[], crs=crs)

    g = cache.get(name, fetch) if cache is not None else fetch()
    return g.explode(index_parts=False).reset_index(drop=True)


def _direction(line, at):
    """Unit direction of `line` near point `at`."""
    s = line.project(at)
    a, b = line.interpolate(max(s - 10, 0)), line.interpolate(min(s + 10, line.length))
    v = np.array([b.x - a.x, b.y - a.y])
    n = np.hypot(*v)
    return v / n if n else v


def access_points(roads, side, parcels, s: Settings, verbose=True):
    """Access points along screened roads without full access control.

    Returns a GeoDataFrame with kind ("street" or "driveway"), ROADWAY, and a short connector line from the
    road outwards (the side street, or the parcel centre to the road), which tells on which side of the road
    the opening is. A wall gets an opening wherever a connector crosses it.
    """
    out = []
    for access, kinds in (("none", ("street", "driveway")), ("partial", ("street",))):
        sub = roads[roads.road_access == access]
        if not len(sub):
            continue
        hw = sub.geometry.union_all()
        corridor = hw.buffer(s.gap_corridor_m)
        reach = hw.buffer(s.gap_connector_m)
        # side streets: TIGER lines that enter the corridor across the road (not along it)
        if "street" in kinds and len(side):
            near = side[side.intersects(corridor)]
            for ln in near.geometry:
                inside = ln.intersection(corridor)
                if inside.is_empty or inside.length > s.gap_parallel_m:
                    continue                                   # the road itself or a frontage road along it
                p_hw, p_in = nearest_points(hw, inside)
                d_road = _direction(hw if hw.geom_type == "LineString" else
                                    min(shapely.get_parts(hw), key=lambda q: q.distance(p_hw)), p_hw)
                part = ln.intersection(reach)
                if part.is_empty:
                    continue
                pts = np.asarray([c for q in shapely.get_parts(part) for c in q.coords])[:, :2]
                far = pts[np.argmax(np.hypot(*(pts - [p_hw.x, p_hw.y]).T))]
                v = far - [p_hw.x, p_hw.y]
                if np.hypot(*v) < s.gap_corridor_m:            # stops at the road edge: nothing reaches a wall
                    continue
                if abs(v @ d_road) / np.hypot(*v) > np.cos(np.radians(s.gap_min_angle_deg)):
                    continue                                   # runs along the road
                out.append(dict(kind="street", road_access=access, geometry=LineString([(p_hw.x, p_hw.y), tuple(far)])))
        # driveways: parcels next to the road whose nearest street is the road itself
        if "driveway" in kinds and parcels is not None and len(parcels):
            P = parcels[parcels.geometry.notna()]
            P = P[P.distance(hw) <= s.driveway_frontage_m]
            if len(P):
                # local streets other than the road itself (TIGER also maps the road: drop what lies in the corridor)
                streets = side.geometry.union_all().difference(corridor) if len(side) else None
                streets = None if streets is not None and streets.is_empty else streets
                d_hw = P.distance(hw).values
                d_st = P.distance(streets).values if streets is not None else np.full(len(P), np.inf)
                front = d_st > d_hw + s.driveway_corner_m
                cand = []
                for poly in P.geometry.values[front]:
                    c = poly.representative_point() if not poly.centroid.within(poly) else poly.centroid
                    f = nearest_points(hw, c)[0]
                    if c.distance(f) < 1:
                        continue
                    piece = min(shapely.get_parts(hw), key=lambda q: q.distance(f))
                    d = _direction(piece, f)
                    side = np.sign(d[0] * (c.y - f.y) - d[1] * (c.x - f.x))
                    cand.append((side, hw.project(f), f, c))
                # one driveway per stretch of frontage: blocks of tiny parcels (condo common areas, cemetery or
                # timeshare lots) do not each get a driveway
                last = {}
                for side, m, f, c in sorted(cand, key=lambda t: (t[0], t[1])):
                    if side in last and m - last[side] < s.driveway_spacing_m:
                        continue
                    last[side] = m
                    out.append(dict(kind="driveway", road_access=access, geometry=LineString([(f.x, f.y), (c.x, c.y)])))
    g = gpd.GeoDataFrame(out, geometry="geometry", crs=roads.crs) if out else \
        gpd.GeoDataFrame(dict(kind=[], road_access=[]), geometry=[], crs=roads.crs)
    if verbose and (len(roads[roads.road_access.isin(STREET_GAPS)])):
        n = g.kind.value_counts()
        print(f"Access points on roads without full access control: {n.get('street', 0)} side streets, "
              f"{n.get('driveway', 0)} driveways (walls there get openings)")
    return g


def cut_wall(wall: LineString, points, s: Settings):
    """Openings in a wall where access connectors cross it. Returns (wall pieces or None, number of openings)."""
    if wall is None or points is None or not len(points):
        return wall, 0
    hits = points[points.intersects(wall)]
    if not len(hits):
        return wall, 0
    spans = []
    for kind, ln in zip(hits.kind, hits.geometry):
        x = ln.intersection(wall)
        for p in shapely.get_parts(x):
            p = p if p.geom_type == "Point" else p.centroid
            m = wall.project(p)
            half = (s.gap_street_m if kind == "street" else s.gap_driveway_m) / 2
            spans.append((max(m - half, 0), min(m + half, wall.length)))
    spans.sort()
    merged = []
    for a, b in spans:                                         # openings that touch become one
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    pieces, start = [], 0.0
    for a, b in merged + [[wall.length, wall.length]]:
        if a - start >= s.min_wall_piece_m:
            pieces.append(substring(wall, start, a))
        start = max(start, b)
    pieces = [p for p in pieces if p.length > 0]
    if not pieces:
        return None, len(merged)
    return (pieces[0] if len(pieces) == 1 else MultiLineString(pieces)), len(merged)
