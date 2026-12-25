"""Validation against TNM levels from published noise studies.

One row per receptor, with columns:

| column | meaning |
|---|---|
| study | noise study name (scores are also reported per study) |
| corridor | group held out together in cross-validation, such as a noise study area (3 or more needed) |
| county | county the receptor is in; only the county being run is used |
| roadway | ID of the study road (the study's traffic goes on this road only), or `nearest` |
| lon, lat | receptor location |
| tnm_leq | TNM level from the study |
| veh_hr | hourly volume the study used, both directions |
| mt_pct, ht_pct | medium and heavy truck percentages the study used |
| speed_mph | speed the study used |
| walls | `existing` if the study level includes existing walls, `none` if it assumes no walls |
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import geopandas as gpd
import shapely

from . import noise

COLUMNS = ["study", "corridor", "county", "roadway", "lon", "lat", "tnm_leq", "veh_hr", "mt_pct", "ht_pct", "speed_mph", "walls"]


def score(d, p, label, impact):
    e = p - d.tnm_leq
    T, H = d.tnm_leq >= impact, p >= impact
    return dict(model=label, n=len(d), bias=e.mean(), RMSE=np.sqrt((e ** 2).mean()), MAE=e.abs().mean(),
                r=np.corrcoef(p, d.tnm_leq)[0, 1], impacted_found=(H & T).sum() / max(T.sum(), 1),
                false_alarm_rate=(H & ~T).sum() / max((~T).sum(), 1))


def validate(run, v, verbose=True):
    """Model the receptors with each study's own traffic; score the physics model and, with 3 or more
    corridors, a constant and a random-forest correction under leave-one-corridor-out cross-validation.
    Returns (receptors with predictions, scores) or (None, None) if no receptors are in this county."""
    from sklearn.dummy import DummyRegressor
    from sklearn.ensemble import RandomForestRegressor
    from sklearn.model_selection import LeaveOneGroupOut, cross_val_predict

    s, roads, homes = run.s, run.roads, run.homes
    impact = s.criteria.impact_dba
    v = v.copy()
    if "county" in v:
        v = v[v.county.astype(str).str.lower() == run.county.name.lower()]
    if not len(v):
        if verbose:
            print(f"No validation receptors for {run.county.name} County.")
        return None, None
    if "truck_pct" in v and "mt_pct" not in v:
        v["mt_pct"], v["ht_pct"] = v.truck_pct * s.medium_truck_share, v.truck_pct * (1 - s.medium_truck_share)
    v["roadway"] = v.get("roadway", pd.Series("", index=v.index)).fillna("").astype(str).str.replace(r"\.0$", "", regex=True)
    v["walls"] = v.get("walls", pd.Series("existing", index=v.index)).fillna("existing")
    v = gpd.GeoDataFrame(v, geometry=gpd.points_from_xy(v.lon, v.lat), crs=4326).to_crs(run.crs).reset_index(drop=True)
    v["x"], v["y"] = v.geometry.x, v.geometry.y
    v = v[v.distance(roads.geometry.union_all()) <= s.rmax_m].reset_index(drop=True)
    for key, g in v.groupby(["roadway", "veh_hr", "mt_pct", "ht_pct", "speed_mph", "walls"]):
        rw, n, mt, ht, sp, wl = key
        r = roads.copy()
        if rw == "nearest":
            rw = str(r.ROADWAY.iloc[r.distance(g.geometry.union_all().centroid).values.argmin()])
            v.loc[g.index, "roadway"] = rw
            if verbose:
                print(f"  {len(g)} receptors: nearest screened highway is {rw}")
        on = (r.ROADWAY.astype(str) == rw) if rw else np.ones(len(r), bool)
        if rw and not on.any():
            if verbose:
                print(f"  roadway {rw} is not among the screened highways: {len(g)} receptors skipped")
            continue
        r.loc[on, "speed_mph"] = sp
        r.loc[on, "n_auto"], r.loc[on, "n_mt"], r.loc[on, "n_ht"] = n * (1 - (mt + ht) / 100), n * mt / 100, n * ht / 100
        Pv = noise.make_pieces(r, s.piece_m)
        lo = noise.leq(g.x, g.y, Pv, noise.NO_WALLS, s)
        v.loc[g.index, "l_open"] = lo
        v.loc[g.index, "l_wall"] = noise.leq(g.x, g.y, Pv, run.W0, s) if wl == "existing" else lo
    if "l_open" not in v:
        return None, None
    v = v[v.l_open.notna()].reset_index(drop=True)
    near = shapely.STRtree(homes.geometry.values).query_nearest(v.geometry.values, all_matches=False)[1]
    v["rows_in_front"] = homes.rows_in_front.values[near]
    v["physics"] = noise.shielded(v.l_open, v.l_wall, homes.row_db.values[near])
    v["dist"] = v.distance(roads.geometry.union_all())
    v["log_dist"] = np.log10(v.dist.clip(lower=10))
    v["has_barrier"] = (v.l_wall < v.l_open - 0.5).astype(int)
    v["truck_pct"] = v.mt_pct + v.ht_pct
    v = v[np.isfinite(v.physics)].reset_index(drop=True)
    pred = {"Physics only": v.physics}
    if v.corridor.nunique() >= 3:
        X = v[["physics", "log_dist", "rows_in_front", "has_barrier", "speed_mph", "truck_pct"]]
        e = v.tnm_leq - v.physics
        cv = LeaveOneGroupOut()
        pred["Physics + average correction"] = v.physics + cross_val_predict(DummyRegressor(), X, e, groups=v.corridor, cv=cv)
        rf = RandomForestRegressor(400, min_samples_leaf=10, random_state=s.seed, n_jobs=-1)
        pred["Physics + random forest"] = v.physics + cross_val_predict(rf, X, e, groups=v.corridor, cv=cv)
    elif verbose:
        print("The ML test needs at least 3 corridors (groups), so only the physics model is scored.")
    out = [score(v, p, name, impact) for name, p in pred.items()]
    if "study" in v:
        for st, d in v.groupby("study"):
            out.append(score(d, v.physics[d.index], f"Physics only: {st}", impact))
    for name, p in pred.items():
        v[f"pred_{name}"] = p
    return v, pd.DataFrame(out).round(2)
