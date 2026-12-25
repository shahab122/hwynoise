"""Turn residential parcels into home locations (receptors) near the screened highways.

The state adapter supplies parcels with three standard columns: `units` (housing units, at least 1),
`mh` (mobile home, single or in a park) and `park` (mobile home park parcel), plus polygon geometry.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import geopandas as gpd
import shapely

from .settings import Settings

ACRE_M2 = 4047


def combine_shared_outlines(p, crs):
    """Condo units are often separate parcels drawn with the outline of the whole complex:
    combine parcels that share an outline."""
    p = p.copy()
    p["cx"], p["cy"], p["ar"] = p.centroid.x.round(0), p.centroid.y.round(0), p.area.round(-1)
    h = p.groupby(["cx", "cy", "ar"], as_index=False).agg(units=("units", "sum"), n_parcels=("units", "size"),
                                                          mh=("mh", "max"), park=("park", "max"), geometry=("geometry", "first"))
    return gpd.GeoDataFrame(h, geometry="geometry", crs=crs)


def classify(h, s: Settings, verbose=True):
    """Mobile home parks without a unit count, large parcels, likely high-rises, multi-unit buildings."""
    acres = h.area / ACRE_M2
    mhp = h.park & (h.units <= 1)
    h.loc[mhp, "units"] = np.maximum(1, np.round(acres[mhp] * s.mh_units_per_acre))
    h["mobile_home"] = h.mh
    h["large_parcel"] = h.area > ACRE_M2
    h["high_rise"] = ~h.mobile_home & (h.units >= s.high_rise_min_units) & (h.units >= s.high_rise_units_per_acre * acres.clip(lower=1e-6))
    h["multi_unit"] = ~h.mobile_home & (h.units >= 2) & (h.large_parcel | (h.units >= s.multi_unit_min))
    if verbose:
        print(f"{int((h.n_parcels > 1).sum())} outlines shared by several parcels (condo units) combined")
        print(f"Mobile home parks: {int(h.park.sum())} parcels, {h.units[h.park].sum():,.0f} units "
              f"({int(mhp.sum())} parcels with units estimated from area)")
        print(f"Likely mid- or high-rise parcels (at least {s.high_rise_min_units} units and "
              f"{s.high_rise_units_per_acre:g} units per acre): {int(h.high_rise.sum())}")
    return h


def spread(poly, spacing):
    """Points inside a polygon on a grid `spacing` apart (its representative point if none fit)."""
    if not poly.geom_type.endswith("Polygon"):
        return [poly.representative_point()]
    x0, y0, x1, y1 = poly.bounds
    gx, gy = np.meshgrid(np.arange(x0 + spacing / 2, x1, spacing), np.arange(y0 + spacing / 2, y1, spacing))
    pts = shapely.points(np.c_[gx.ravel(), gy.ravel()])
    pts = pts[shapely.contains(poly, pts)]
    return list(pts) if len(pts) else [poly.representative_point()]


def to_points(h, roads, s: Settings, crs, verbose=True):
    """One point per home location. Parcels over 1 acre spread their units over grid points, so homes
    near the road are not placed at a far-away center. Keeps locations within the receptor buffer and
    attaches the nearest road (road_i, ROADWAY, dist)."""
    big = h[h.large_parcel & (h.geom_type != "Point")]
    rows_ = [dict(x=p.x, y=p.y, units=r_.units / n, large_parcel=True, multi_unit=r_.multi_unit,
                  high_rise=r_.high_rise, mobile_home=r_.mobile_home)
             for r_ in big.itertuples() for pts_ in [spread(r_.geometry, s.spread_spacing_m)] for n in [len(pts_)] for p in pts_]
    small = h.drop(big.index)
    small["geometry"] = small.centroid
    pts_all = pd.concat([pd.DataFrame(dict(x=small.geometry.x, y=small.geometry.y, units=small.units, large_parcel=small.large_parcel,
                                           multi_unit=small.multi_unit, high_rise=small.high_rise, mobile_home=small.mobile_home)),
                         pd.DataFrame(rows_)], ignore_index=True)
    pts_all["x"], pts_all["y"] = pts_all.x.round(0), pts_all.y.round(0)
    if verbose:
        print(f"{len(big)} parcels over 1 acre spread over {len(rows_):,} points {s.spread_spacing_m:g} m apart")
    homes = pts_all.groupby(["x", "y"], as_index=False).agg(units=("units", "sum"), large_parcel=("large_parcel", "max"),
                                                            multi_unit=("multi_unit", "max"), high_rise=("high_rise", "max"),
                                                            mobile_home=("mobile_home", "max"))
    homes["multi_unit"] |= homes.units >= s.multi_unit_min
    homes = gpd.GeoDataFrame(homes, geometry=gpd.points_from_xy(homes.x, homes.y), crs=crs)
    cols = ["ROADWAY", "road_access"] if "road_access" in roads else ["ROADWAY"]
    near = gpd.sjoin_nearest(homes, roads[cols + ["geometry"]], distance_col="dist", max_distance=s.receptor_buffer_m)
    homes = near[~near.index.duplicated()].rename(columns={"index_right": "road_i"}).reset_index(drop=True)
    if not len(homes):
        raise RuntimeError("No homes found near these highways.")
    return homes


def build(parcels, roads, s: Settings, crs, verbose=True):
    """Standard parcels (units, mh, park, geometry) to home points near the roads."""
    h = classify(combine_shared_outlines(parcels, crs), s, verbose)
    return to_points(h, roads, s, crs, verbose)
