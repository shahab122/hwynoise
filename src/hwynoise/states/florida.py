"""Florida: FDOT traffic, speed and lanes; Florida Department of Revenue statewide parcels;
FDOT noise barrier inventory (hosted by UF GeoPlan / FGDL)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import geopandas as gpd
from shapely.geometry import LineString, Point, box

from .. import arcgis
from ..geo import plain_cols
from ..settings import Settings

FDOT = "https://services1.arcgis.com/O1JpcwDW8sjYuddV/arcgis/rest/services"
URL = dict(
    traffic=f"{FDOT}/Truck_Volume_TDA/FeatureServer/0",
    speed=f"{FDOT}/Maximum_Speed_Limit_TDA/FeatureServer/0",
    lanes=f"{FDOT}/Number_of_Lanes_TDA/FeatureServer/0",   # optional: estimated if unavailable
    access=f"{FDOT}/Access_Control_Type_TDA/FeatureServer/0",   # RCI feature 122, RDACCESS; optional
    barriers="https://sagittarius.at.geoplan.ufl.edu/arcgis/rest/services/fgdl/FDOT_various/MapServer/4",
    parcels="https://services9.arcgis.com/Gh9awoU677aKree0/arcgis/rest/services/Florida_Statewide_Cadastral/FeatureServer/0")

# FDOT county codes (not the usual county numbers), as used in FDOT's traffic data
FDOT_COUNTY = {"Alachua": "26", "Baker": "27", "Bay": "46", "Bradford": "28", "Brevard": "70", "Broward": "86", "Calhoun": "47",
    "Charlotte": "01", "Citrus": "02", "Clay": "71", "Collier": "03", "Columbia": "29", "Desoto": "04", "Dixie": "30", "Duval": "72",
    "Escambia": "48", "Flagler": "73", "Franklin": "49", "Gadsden": "50", "Gilchrist": "31", "Glades": "05", "Gulf": "51",
    "Hamilton": "32", "Hardee": "06", "Hendry": "07", "Hernando": "08", "Highlands": "09", "Hillsborough": "10", "Holmes": "52",
    "Indian River": "88", "Jackson": "53", "Jefferson": "54", "Lafayette": "33", "Lake": "11", "Lee": "12", "Leon": "55", "Levy": "34",
    "Liberty": "56", "Madison": "35", "Manatee": "13", "Marion": "36", "Martin": "89", "Miami-Dade": "87", "Monroe": "90",
    "Nassau": "74", "Okaloosa": "57", "Okeechobee": "91", "Orange": "75", "Osceola": "92", "Palm Beach": "93", "Pasco": "14",
    "Pinellas": "15", "Polk": "16", "Putnam": "76", "Santa Rosa": "58", "Sarasota": "17", "Seminole": "77", "St. Johns": "78",
    "St. Lucie": "94", "Sumter": "18", "Suwannee": "37", "Taylor": "38", "Union": "39", "Volusia": "79", "Wakulla": "59",
    "Walton": "60", "Washington": "61"}
# Counties mostly west of 84 W use UTM zone 16; the rest use zone 17, so distances stay accurate
UTM16 = {"Escambia", "Santa Rosa", "Okaloosa", "Walton", "Holmes", "Washington", "Jackson", "Bay", "Calhoun", "Gulf",
         "Liberty", "Gadsden", "Franklin", "Leon", "Wakulla"}
# Florida DOR use codes: houses, mobile homes, apartments, condos, co-ops, retirement homes, 28 = mobile home parks
RESIDENTIAL = {1, 2, 3, 4, 5, 6, 8, 28}
PARCEL_FIELDS = "PARCEL_ID,DOR_UC,NO_RES_UNT,ACT_YR_BLT"


def _key(n):
    return "".join(ch for ch in n.lower() if ch.isalpha()).replace("saint", "st").replace("dade", "miamidade").replace("miamimiami", "miami")


@dataclass(frozen=True)
class County:
    state: str
    name: str
    code: str        # FDOT county code
    crs: str

    @property
    def slug(self):
        return "_".join("".join(ch if ch.isalnum() else " " for ch in self.name.lower()).split())


class Florida:
    state = "FL"
    counties = tuple(FDOT_COUNTY)

    def county(self, name: str) -> County:
        m = [n for n in FDOT_COUNTY if _key(n) == _key(name)]
        if not m:
            raise ValueError(f"Unknown Florida county '{name}'. Choose one of: {', '.join(FDOT_COUNTY)}")
        n = m[0]
        return County("FL", n, FDOT_COUNTY[n], "EPSG:26916" if n in UTM16 else "EPSG:26917")

    # ---------- roads ----------
    def raw_roads(self, county: County, cache: arcgis.Cache):
        w = f"COUNTYDOT='{county.code}'"
        traffic = cache.get("traffic", lambda: arcgis.query(URL["traffic"], county.crs, w))
        speed = cache.get("speed", lambda: arcgis.query(URL["speed"], county.crs, w))
        try:
            lanes = cache.get("lanes", lambda: arcgis.query(URL["lanes"], county.crs, w))
        except Exception as e:
            print("Lane layer unavailable, so lanes will be estimated from traffic.", e)
            lanes = None
        return traffic, speed, lanes

    def access(self, county: County, cache: arcgis.Cache):
        """FDOT access control type (RCI feature 122): 1 full, 2 partial, 3 none. None if unavailable."""
        try:
            return cache.get("access", lambda: arcgis.query(URL["access"], county.crs, f"COUNTYDOT='{county.code}'"))
        except Exception as e:
            print("Access control layer unavailable, so road access will be 'not recorded'.", e)
            return None

    @staticmethod
    def access_label(t, access):
        """Access control over most of each segment's length: full, partial, none, or not recorded."""
        names = {"1": "full", "2": "partial", "3": "none"}
        if access is None or not len(access):
            return np.array(["not recorded"] * len(t), object)
        a = access.assign(code=access["ACCESS_CON"].astype(str).str.strip())
        groups = {k: g for k, g in a.groupby(a["ROADWAY"].astype(str))}
        out = []
        for r in t.itertuples():
            g = groups.get(str(r.ROADWAY))
            if g is None:
                out.append("not recorded"); continue
            ov = (np.minimum(g["END_POST"], r.END_POST) - np.maximum(g["BEGIN_POST"], r.BEGIN_POST)).clip(lower=0)
            seg = max(float(r.END_POST) - float(r.BEGIN_POST), 1e-9)
            by = ov.groupby(g["code"].values).sum()
            # the segment's majority type, unless more of it is unrecorded than recorded
            if by.sum() < 0.5 * seg or by.max() <= 0:
                out.append("not recorded")
            else:
                out.append(names.get(by.idxmax(), "not recorded"))
        return np.array(out, object)

    @staticmethod
    def overlay_value(t, other, col, how):
        """Value of `col` on the same roadway over the same mileposts."""
        if other is None or len(other) == 0 or col is None:
            return np.full(len(t), np.nan)
        groups = {k: g for k, g in other.groupby(other["ROADWAY"].astype(str))}
        out = []
        for r in t.itertuples():
            g = groups.get(str(r.ROADWAY))
            if g is None:
                out.append(np.nan)
                continue
            ov = (np.minimum(g["END_POST"], r.END_POST) - np.maximum(g["BEGIN_POST"], r.BEGIN_POST)).clip(lower=0)
            v = pd.to_numeric(g[col], errors="coerce")
            ok = (ov > 0) & v.notna()
            if not ok.any():
                out.append(np.nan)
            elif how == "both_sides":      # FDOT lists left (L) and right (R) roadways separately: add them. C covers both.
                side = g["ROAD_SIDE"].astype(str).str.upper() if "ROAD_SIDE" in g else pd.Series("C", index=g.index)
                covered = ov[ok & (side == "C")].sum() + ov[ok & (side != "C")].sum() / 2
                out.append((v[ok] * ov[ok]).sum() / covered)
            else:
                out.append(np.average(v[ok], weights=ov[ok]))
        return np.array(out, float)

    def roads(self, county: County, cache, s: Settings, area="county", test_bbox=None, raw=None, access=None, verbose=True):
        """Screened highways with worst-hour volumes by vehicle class, labelled by FDOT access control."""
        traffic, speed, lanes = raw if raw is not None else self.raw_roads(county, cache)
        if access is None and raw is None:
            access = self.access(county, cache)
        if verbose:
            print(f"{len(traffic)} traffic segments, year {', '.join(str(int(y)) for y in sorted(traffic['YEAR_'].unique()))}; {len(speed)} speed segments")
        roads = traffic.copy()
        for c in ("AADT", "TruckAADT", "KFCTR"):
            roads[c] = pd.to_numeric(roads[c], errors="coerce")
        roads["speed_mph"] = self.overlay_value(roads, speed, "SPEED", "mean")
        lane_col = None if lanes is None else next((c for c in lanes.columns if "LANE" in c.upper()), None)
        roads["lanes"] = self.overlay_value(roads, lanes, lane_col, "both_sides")
        est = roads["lanes"].isna() | (roads["lanes"] < 2)
        roads.loc[est, "lanes"] = np.clip(np.ceil(roads.loc[est, "AADT"] / 20000 / 2) * 2, 4, 14)
        if verbose:
            print(f"Highest posted speed {roads.speed_mph.max():g} mph, highest AADT {roads.AADT.max():,.0f}; "
                  f"speed missing on {roads.speed_mph.isna().sum()} of {len(roads)}")
        roads = plain_cols(roads)
        lost = roads[roads.speed_mph.isna() & (roads.AADT >= s.min_aadt)]
        if len(lost) and verbose:
            mx = lost.groupby('ROADWAY').AADT.max().sort_values(ascending=False)
            print(f"Skipped {len(mx)} busy roads with no posted speed (check that none are highways): " + ", ".join(f"{k} ({int(v):,})" for k, v in mx.items()))
        roads = roads[(roads.speed_mph >= s.min_speed_mph) & (roads.AADT >= s.min_aadt)].copy()
        roads["road_access"] = self.access_label(roads, access)
        if verbose and len(roads):
            mi = (roads.length / 1609.34).groupby(roads.road_access).sum()
            print("Access control of screened roads (miles): " + ", ".join(f"{k} {v:.1f}" for k, v in mi.items()))
            other = roads[~roads.road_access.isin(["full", "partial"])]
            if len(other):
                o = other.assign(mi=other.length / 1609.34).groupby(["ROADWAY", "road_access"]).agg(mi=("mi", "sum"), AADT=("AADT", "max"), mph=("speed_mph", "max"))
                print("  Without full or partial access control: " + "; ".join(
                    f"{rw} ({ac}, {r.mi:.1f} mi, {r.mph:.0f} mph, AADT {r.AADT:,.0f})" for (rw, ac), r in o.iterrows()))
        if s.road_access == "limited":
            roads = roads[roads.road_access != "none"]
        elif s.road_access != "all":
            raise ValueError("road_access must be 'all' or 'limited'")
        roads = roads.explode(index_parts=False)
        roads = roads[roads.length > 1].reset_index(drop=True)
        if not len(roads):
            extra = " with access control" if s.road_access == "limited" else ""
            raise NoHighways(f"No roads in {county.name} County meet {s.min_speed_mph:g} mph and {s.min_aadt:,.0f} vehicles a day{extra}.")
        if area == "test":
            if test_bbox:
                tb = gpd.GeoSeries([box(*test_bbox)], crs=4326).to_crs(county.crs).iloc[0]
            else:
                c = roads.geometry[roads.AADT.idxmax()].interpolate(0.5, normalized=True)
                tb = box(c.x - 4000, c.y - 4000, c.x + 4000, c.y + 4000)
            roads = roads.clip(tb).explode(index_parts=False)
            roads = roads[roads.length > 1].reset_index(drop=True)
            if verbose:
                print("Test area (lon/lat):", np.round(gpd.GeoSeries([tb], crs=county.crs).to_crs(4326).total_bounds, 3))
        k = roads.KFCTR.where(roads.KFCTR > 1, s.default_k_factor) / 100
        roads["veh_hr"] = np.minimum(roads.AADT * k, roads.lanes * s.max_veh_per_lane)
        trk = (roads.TruckAADT / roads.AADT).fillna(0.06).clip(0, 0.4) * s.peak_truck_ratio
        roads["n_auto"] = roads.veh_hr * (1 - trk)
        roads["n_mt"] = roads.veh_hr * trk * s.medium_truck_share
        roads["n_ht"] = roads.veh_hr * trk * (1 - s.medium_truck_share)
        if verbose:
            print(f"{len(roads)} highway segments, {roads.length.sum() / 1609.34:.1f} miles; "
                  f"lanes estimated on {int(est.sum())} of {len(est)} input segments")
        return roads

    # ---------- parcels ----------
    def parcels(self, roads, county: County, cache: arcgis.Cache, s: Settings, saved_only=False, retry_missing=True,
                tile=1000, min_tile=250, verbose=True):
        """Download parcels tile by tile. A tile the server can't answer is split into smaller tiles; if even
        the smallest fails, it is skipped and listed, and the next run tries it again.
        Returns (parcels in standard form, missing tiles)."""
        crs = county.crs
        area = roads.buffer(s.receptor_buffer_m).union_all()
        x0, y0, x1, y1 = area.bounds
        tiles = [b for x in np.arange(x0, x1, tile) for y in np.arange(y0, y1, tile)
                 if (b := box(x, y, x + tile, y + tile)).intersects(area)]
        if verbose:
            print(f"{len(tiles)} parcel tiles to check (saved tiles are read from disk, not downloaded)")
        d = cache.folder / "parcel_tiles"
        d.mkdir(exist_ok=True)
        parts, failed = [], []

        def fetch(b, **kw):
            bb = gpd.GeoSeries([b], crs=crs).to_crs(4326).total_bounds
            return arcgis.query(URL["parcels"], crs, bbox=bb, fields=PARCEL_FIELDS, **kw)

        def get(b):
            f = d / f"{int(b.bounds[0])}_{int(b.bounds[1])}_{int(b.bounds[2] - b.bounds[0])}.pkl"
            old = d / f"{int(b.bounds[0])}_{int(b.bounds[1])}.pkl"     # tiles saved by earlier versions
            split = f.with_suffix(".split")                              # this tile was split before
            if f.exists():
                return pd.read_pickle(f)
            if abs(b.bounds[2] - b.bounds[0] - 1000) < 1 and old.exists():
                return pd.read_pickle(old)
            try:
                if split.exists() or saved_only:
                    raise RuntimeError("use saved pieces")
                g = fetch(b, tries=3)
            except RuntimeError:
                w = (b.bounds[2] - b.bounds[0]) / 2
                if w >= min_tile and not saved_only:
                    split.touch()
                if w < min_tile:
                    if retry_missing:                                    # last try: small pages of 200 parcels
                        try:
                            g = fetch(b, tries=2, page_size=200)
                            g.to_pickle(f)
                            return g
                        except RuntimeError:
                            pass
                    failed.append(b)
                    return None
                bx, by = b.bounds[:2]
                subs = [get(box(bx + i * w, by + j * w, bx + (i + 1) * w, by + (j + 1) * w)) for i in (0, 1) for j in (0, 1)
                        if box(bx + i * w, by + j * w, bx + (i + 1) * w, by + (j + 1) * w).intersects(area)]
                subs = [q for q in subs if q is not None and len(q)]
                return pd.concat(subs, ignore_index=True) if subs else None
            g.to_pickle(f)
            return g

        for i, b in enumerate(tiles):
            g = get(b)
            if g is not None and len(g):
                parts.append(g)
            if verbose and (i + 1) % 20 == 0:
                print(f"  {i + 1}/{len(tiles)} tiles")
        if failed and verbose:
            print(f"Using saved tiles only: {len(failed)} small tiles were never downloaded, so homes there are missing."
                  if saved_only else
                  f"WARNING: {len(failed)} small tiles could not be downloaded, so homes there are missing. "
                  "Run again later; only the missing tiles will be requested.")
        missing = gpd.GeoDataFrame(geometry=failed, crs=crs)
        raw = plain_cols(pd.concat(parts, ignore_index=True).drop_duplicates("PARCEL_ID"))
        self.raw_parcels = raw            # every parcel, residential or not: used to place driveways
        return self.standard_parcels(raw), missing

    @staticmethod
    def standard_parcels(raw):
        """Florida DOR parcels to the standard form: residential only, with units, mh and park."""
        h = raw.copy()
        h["uc"] = pd.to_numeric(h["DOR_UC"], errors="coerce")
        h = h[h.uc.isin(RESIDENTIAL)].copy()
        h["units"] = pd.to_numeric(h["NO_RES_UNT"], errors="coerce").fillna(1).clip(lower=1)
        h["mh"] = h.uc.isin([2, 28])
        h["park"] = h.uc == 28
        return h

    # ---------- barriers ----------
    def barriers(self, roads, county: County, cache: arcgis.Cache, verbose=True):
        q = gpd.GeoSeries([box(*roads.total_bounds).buffer(2000)], crs=county.crs).to_crs(4326).total_bounds
        # the saved file is named after the area it covers, so a test-area download is never reused for the county
        b = cache.get("barriers_" + "_".join(f"{v:.3f}" for v in q), lambda: arcgis.query(
            URL["barriers"], county.crs, bbox=q, fields="BARRIER_ID,ROADWAY,TYPE,FED_HEIGHT,FED_LENGTH,FED_YRCON,FED_COUNTY"))
        if verbose:
            print(f"FDOT barrier inventory: {(b.TYPE.str.contains('CONSTRUCTED')).sum()} existing and "
                  f"{(b.TYPE.str.contains('RECOMMENDED')).sum()} recommended walls within 2 km of the screened highways")
        return b


class NoHighways(RuntimeError):
    """The county has no roads that meet the highway screen."""


def synthetic(crs="EPSG:26917", seed=42):
    """A made-up 6 km highway with homes on both sides, one existing and one recommended wall.
    Returns (traffic, speed, lanes, raw parcels, barriers) in Florida's raw form."""
    rng = np.random.default_rng(seed)
    x0, y0 = 580000., 2908000.
    road = LineString([(x0, y0), (x0 + 3000, y0), (x0 + 6000, y0 + 400)])
    traffic = gpd.GeoDataFrame(dict(ROADWAY=["86999000"], AADT=[140000], TruckAADT=[11200], KFCTR=[8.],
                                    BEGIN_POST=[0.], END_POST=[3.75], YEAR_=[2025]), geometry=[road], crs=crs)
    speed = traffic[["ROADWAY", "BEGIN_POST", "END_POST", "geometry"]].assign(SPEED=65.)
    lanes = traffic[["ROADWAY", "BEGIN_POST", "END_POST", "geometry"]].assign(LANE_CNT=8)
    pts, units, uc = [], [], []
    for a, b, side, sp in [(300, 1100, 1, 22), (1500, 2300, 1, 22), (300, 1500, -1, 22), (2500, 2800, -1, 90), (3900, 5200, 1, 25), (4300, 4360, -1, 30)]:
        for row in range(4):
            for s in np.arange(a, b, sp):
                c, d = road.interpolate(s), road.interpolate(s + 1)
                off = 55 + 35 * row
                nx, ny = -(d.y - c.y), d.x - c.x
                pts.append(Point(c.x + side * off * nx + rng.normal(0, 2), c.y + side * off * ny + rng.normal(0, 2)).buffer(8, cap_style=3))
                units.append(1)
                uc.append("001")
    parcels = gpd.GeoDataFrame(dict(PARCEL_ID=[str(i) for i in range(len(pts))], DOR_UC=uc, NO_RES_UNT=units), geometry=pts, crs=crs)
    bar = gpd.GeoDataFrame(dict(TYPE=["CONSTRUCTED BARRIERS", "RECOMMENDED BARRIERS"], FED_HEIGHT=[20, 0]),
                           geometry=[LineString([(x0 + 200, y0 + 35), (x0 + 1200, y0 + 35)]),
                                     LineString([(x0 + 1450, y0 + 35), (x0 + 2350, y0 + 35)])], crs=crs)
    return traffic, speed, lanes, parcels, bar
