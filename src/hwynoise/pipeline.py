"""Run the screening for one county, or for many."""
from __future__ import annotations

import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import geopandas as gpd

from . import analysis, gaps as gaps_mod, homes as homes_mod, noise, outputs, states, validate as val_mod
from .arcgis import Cache
from .geo import check_proj
from .settings import Settings, for_state


@dataclass
class Run:
    """Everything one county run produces. Steps in analysis.py fill it in."""
    county: Any
    s: Settings
    area: str
    roads: gpd.GeoDataFrame = None
    homes: gpd.GeoDataFrame = None
    built: gpd.GeoDataFrame = None
    recommended: gpd.GeoDataFrame = None
    missing_tiles: gpd.GeoDataFrame = None
    P: np.ndarray = None
    W0: np.ndarray = None
    hot: gpd.GeoDataFrame = None
    design: gpd.GeoDataFrame = None
    zone_poly: Any = None
    zones: Any = None
    summary: pd.DataFrame = None
    check: pd.DataFrame = None
    missed: gpd.GeoDataFrame = None
    eps_sensitivity: pd.DataFrame = None
    val: Any = None
    val_scores: Any = None
    out: Path = None
    gaps: gpd.GeoDataFrame = None
    timings: dict = field(default_factory=dict)

    @property
    def crs(self):
        return self.county.crs

    def table(self, n=15):
        """Top hotspots in each group, for display."""
        show = ["group", "group_rank", "group_top10_share", "rank", "hotspot", "ROADWAY", "side", "impacted_units", "units_p05", "units_p95",
                "max_leq", "top10_share", "status", "mount", "height_ft", "length_ft", "impacted_protected", "benefited_units",
                "cost_per_benefited", "fdot_recommended", "multi_unit_share", "mobile_home_share", "high_rise_share"]
        return {g: q[show].head(n).round(2) for g, q in self.design.groupby("group", sort=False)}


def builtin_validation(state):
    """Path of the validation receptors shipped with the package for a state, or None."""
    from importlib.resources import files
    f = files("hwynoise") / "data" / f"{state.lower()}_tnm_receptors.csv"
    return Path(str(f)) if f.is_file() else None


def run_county(county: str, state: str = "FL", area: str = "county", root="hwynoise_data", settings: Settings | None = None,
               test_bbox=None, parcels_saved_only=False, retry_missing_tiles=True, validation_csv=None,
               synthetic=False, save=True, web_map=True, verbose=True) -> Run:
    """Screen one county.

    county: county name (e.g. "Orange"); state: two-letter code (Florida only for now);
    area: "county" for the whole county or "test" for an 8 km square around its busiest highway segment;
    root: folder for downloads (root/cache/<county>) and results (root/results/<county>_<area>);
    validation_csv: TNM receptors to validate against (see hwynoise.validate), or "builtin" for the set
        shipped with the package (Florida: 863 receptors in Broward and Orange);
    synthetic: run on made-up data, without any download (for testing).
    """
    check_proj()
    s = settings or for_state(state)
    ad = states.get(state)
    c = ad.county(county)
    root = Path(root)
    slug = "synthetic" if synthetic else c.slug
    cache = Cache(root / "cache" / slug)
    run = Run(county=c, s=s, area=area)
    run.out = root / "results" / (slug if synthetic else f"{slug}_{area}")
    t0 = time.time()
    if verbose:
        print(f"{c.name} County, {c.state} (code {c.code}), distances in {c.crs}")

    if synthetic:
        from .states.florida import synthetic as synth
        traffic, speed, lanes, raw_parcels, barriers_raw = synth(c.crs, s.seed)
        access = traffic[["ROADWAY", "BEGIN_POST", "END_POST", "geometry"]].assign(ACCESS_CON="1")
        run.roads = ad.roads(c, cache, s, area="county", raw=(traffic, speed, lanes), access=access, verbose=verbose)
        parcels = ad.standard_parcels(raw_parcels)
        run.missing_tiles = gpd.GeoDataFrame(geometry=[], crs=c.crs)
    else:
        run.roads = ad.roads(c, cache, s, area=area, test_bbox=test_bbox, verbose=verbose)
        parcels, run.missing_tiles = ad.parcels(run.roads, c, cache, s, saved_only=parcels_saved_only,
                                                retry_missing=retry_missing_tiles, verbose=verbose)
        barriers_raw = ad.barriers(run.roads, c, cache, verbose=verbose)
    run.homes = homes_mod.build(parcels, run.roads, s, c.crs, verbose)
    if s.wall_gaps and not synthetic and run.roads.road_access.isin(gaps_mod.STREET_GAPS).any():
        try:
            side = gaps_mod.side_roads(run.roads, c.crs, cache, verbose)
            run.gaps = gaps_mod.access_points(run.roads, side, getattr(ad, "raw_parcels", None), s, verbose)
        except Exception as e:
            print("Side streets could not be downloaded, so walls on roads without access control are assumed continuous:", e)
    run.built, run.recommended = analysis.split_barriers(barriers_raw, c.crs, s.default_barrier_ft)
    h = run.homes
    if verbose:
        print(f"{len(h):,} home locations, {h.units.sum():,.0f} housing units; {len(run.built)} existing and {len(run.recommended)} recommended barriers")
        print(f"{h.multi_unit.sum()} locations are multi-unit buildings, with {h.units[h.multi_unit].sum():,.0f} of {h.units.sum():,.0f} units")
    run.timings["data"] = time.time() - t0

    m, f = noise.self_check()
    assert abs(m - f) < 0.1, f"Line-source check failed: model {m:.2f}, formula {f:.2f}"
    run.P = noise.make_pieces(run.roads, s.piece_m)
    run.W0 = noise.wall_segments(run.built.geometry, run.built.h_ft)
    t1 = time.time()
    analysis.receptor_geometry(run)
    analysis.levels(run)
    run.timings["noise"] = time.time() - t1
    if verbose:
        print(f"Noise estimated at {len(h):,} locations in {run.timings['noise']:.0f} s")
    analysis.find_hotspots(run, verbose)
    t2 = time.time()
    analysis.design_all(run)
    run.timings["walls"] = time.time() - t2
    if verbose:
        print(f"Designs tested in {run.timings['walls']:.0f} s")
    analysis.rank(run)
    run.summary = analysis.summary_table(run.design, s.criteria.impact_dba)
    run.check, run.missed = analysis.recommended_check(run)
    if len(run.missing_tiles):
        mt = run.missing_tiles
        mt["to_highway_m"] = [run.roads.distance(t).min().round(0) for t in mt.geometry]
        mt["to_hotspot_m"] = [run.zones.distance(t).min().round(0) if len(run.zones) else np.nan for t in mt.geometry]
        c4 = mt.geometry.centroid.to_crs(4326)
        mt["lat"], mt["lon"] = c4.y.round(4), c4.x.round(4)
    if validation_csv == "builtin":
        validation_csv = builtin_validation(c.state)
    if validation_csv is not None and Path(validation_csv).exists():
        run.val, run.val_scores = val_mod.validate(run, pd.read_csv(validation_csv, dtype={"roadway": str}), verbose)
    if save:
        outputs.save_files(run, run.out)
        outputs.figures(run, run.out)
        if web_map:
            try:
                outputs.web_map(run, run.out)
            except ImportError:
                if verbose:
                    print("folium is not installed, so the interactive map was skipped (pip install hwynoise[map])")
        if verbose:
            print("Saved in", run.out)
    run.timings["total"] = time.time() - t0
    return run


def run_counties(counties, state="FL", root="hwynoise_data", settings: Settings | None = None, area="county",
                 mh_sensitivity=(), validation_csv=None, verbose=False, **kw):
    """Run several counties (or "all" counties of the state), keep going if one fails, and return a
    table of results. With mh_sensitivity=(5, 12), each county is also run at those mobile home park
    densities; those results go to root/results/sensitivity and the baseline runs last."""
    s = settings or for_state(state)
    ad = states.get(state)
    names = list(ad.counties) if counties == "all" else list(counties)
    passes = [(mh, True) for mh in mh_sensitivity if mh != s.mh_units_per_acre] + [(s.mh_units_per_acre, False)]
    rows = []
    for mh, is_sens in passes:
        for name in names:
            t0 = time.time()
            try:
                r = run_county(name, state, area, root, s.with_(mh_units_per_acre=mh), validation_csv=validation_csv,
                               save=not is_sens, web_map=not is_sens, verbose=verbose, **kw)
                summ = r.summary["All hotspots"].to_dict()
                if is_sens:
                    d = Path(root) / "results" / "sensitivity"
                    d.mkdir(parents=True, exist_ok=True)
                    r.summary.to_csv(d / f"summary_by_group_{r.county.slug}_mh{mh:g}.csv")
                    r.design.drop(columns="geometry").to_csv(d / f"hotspot_ranking_{r.county.slug}_mh{mh:g}.csv", index=False)
                    r.check.to_csv(d / f"fdot_check_{r.county.slug}_mh{mh:g}.csv", index=False)
                rows.append(dict(county=name, mh_units_per_acre=mh, status="finished", minutes=round((time.time() - t0) / 60, 1), **summ))
            except Exception as e:
                status = "no screened highways" if "No roads" in str(e) else "no hotspots" if "No hotspots" in str(e) else f"failed: {e}"
                if status.startswith("failed") and verbose:
                    traceback.print_exc()
                rows.append(dict(county=name, mh_units_per_acre=mh, status=status, minutes=round((time.time() - t0) / 60, 1)))
            print(f"{name} @ {mh:g}/acre: {rows[-1]['status']} ({rows[-1]['minutes']} min)")
    t = pd.DataFrame(rows)
    d = Path(root) / "results"
    d.mkdir(parents=True, exist_ok=True)
    t.to_csv(d / "run_log.csv", index=False)
    return t
