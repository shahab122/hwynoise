"""Export county results to the dashboard's web data (GeoJSON, lon/lat).

    hwynoise export-dashboard RESULTS_DIR DASHBOARD_DIR

RESULTS_DIR holds <county>_county/ folders written by the notebook (noise_hotspots.gpkg,
hotspot_ranking.csv, summary_by_group.csv). Writes SITE_DIR/data/index.json and, per county,
hotspots.geojson, walls.geojson and homes.geojson.
"""
import json
from pathlib import Path
import numpy as np, pandas as pd, geopandas as gpd

HOME_MIN_DB = 60          # homes below this level are left out of the map
KEEP = ["hotspot", "rank", "group", "group_rank", "group_top10_share", "status", "passes", "ROADWAY", "side",
        "impacted_units", "units_p05", "units_p95", "mean_leq", "max_leq", "nearest_m", "multi_unit_share",
        "mobile_home_share", "high_rise_share", "mount", "height_ft", "length_ft", "cost", "benefited_units",
        "impacted_protected", "cost_per_benefited", "max_reduction", "fdot_recommended", "ok_noise", "ok_goal", "ok_cost"]

def status_class(r):
    s = str(r.get("status", ""))
    if r.get("passes") is True or s.startswith("passes"): return "pass"
    if "not assessed" in s or "no room" in s or "mid- or high-rise" in s: return "not assessed"
    return "fail"

def clean(df):
    df = df.copy()
    for c in df.columns:
        if c == "geometry": continue
        if df[c].dtype.kind == "f": df[c] = df[c].round(3)
        if df[c].dtype == bool: df[c] = df[c].astype(bool)
    return df.replace([np.inf, -np.inf], np.nan)

def write(gdf, path, precision=5):
    gdf.to_crs(4326).to_file(path, driver="GeoJSON", COORDINATE_PRECISION=precision)

def summary(sbg):
    s = pd.read_csv(sbg, index_col=0)["All hotspots"]
    num = lambda k: float(str(s.get(k, "nan")).replace(",", "")) if k in s else None
    return {"hotspots": num("Hotspots"), "noisy_units": num("Noisy housing units (≥ 66 dB(A))"),
            "passing": num("Hotspots passing screening"), "protected": num("Noisy units protected by passing walls (≥ 5 dB)"),
            "cost_musd": num("Cost of passing walls ($ million)"), "median_cost_per_unit": num("Median cost per benefited unit ($)")}

def export(results, site, version=None):
    results, out = Path(results), Path(site) / "data"; out.mkdir(parents=True, exist_ok=True)
    index = []
    for d in sorted(results.glob("*_county")):
        g = d / "noise_hotspots.gpkg"
        if not g.exists(): continue
        key = d.name.replace("_county", ""); name = key.replace("_", " ").title()
        (out / key).mkdir(exist_ok=True)
        hs = gpd.read_file(g, layer="hotspots")
        hs = hs[[c for c in KEEP if c in hs.columns] + ["geometry"]]
        hs["class"] = [status_class(r) for r in hs.to_dict("records")]
        hs["geometry"] = hs.geometry.simplify(3)
        write(clean(hs), out / key / "hotspots.geojson")
        w = gpd.read_file(g, layer="candidate_barriers")
        w = w[["hotspot", "mount", "height_ft", "length_ft", "status", "geometry"]].dropna(subset=["geometry"])
        w = w[~w.geometry.is_empty]
        w["passes"] = w.status.astype(str).str.startswith("passes")
        write(clean(w), out / key / "walls.geojson")
        h = gpd.read_file(g, layer="homes", columns=["units", "leq", "impacted", "hotspot", "has_barrier", "mobile_home", "multi_unit"])
        h = h[h.leq >= HOME_MIN_DB].copy(); h["leq"] = h.leq.round(1)
        h["hotspot"] = h.hotspot.fillna(-1).astype(int)
        write(clean(h[["units", "leq", "hotspot", "has_barrier", "geometry"]]), out / key / "homes.geojson")
        b = hs.to_crs(4326).total_bounds
        if len(h): b = np.r_[np.minimum(b[:2], h.to_crs(4326).total_bounds[:2]), np.maximum(b[2:], h.to_crs(4326).total_bounds[2:])]
        index.append({"key": key, "name": name, "bbox": [round(float(v), 5) for v in b],
                      **({"summary": summary(d / "summary_by_group.csv")} if (d / "summary_by_group.csv").exists() else {}),
                      "n_hotspots": int(len(hs)), "n_homes_shown": int(len(h))})
        print(f"{name}: {len(hs)} hotspots, {len(w)} walls, {len(h)} homes ≥ {HOME_MIN_DB} dB")
    from . import __version__
    json.dump({"counties": index, "home_min_db": HOME_MIN_DB, "version": version or __version__}, open(out / "index.json", "w"), indent=1)

