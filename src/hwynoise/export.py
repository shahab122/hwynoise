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
KEEP = ["hotspot", "rank", "group", "group_rank", "group_top10_share", "status", "passes", "ROADWAY", "road_access", "wall_openings", "side",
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
        if df[c].dtype == object or pd.api.types.is_string_dtype(df[c]):   # yes/no columns with gaps come back as text
            v = df[c].dropna().astype(str)
            if len(v) and v.isin(["True", "False"]).all():
                df[c] = df[c].map(lambda x: pd.NA if pd.isna(x) else str(x) == "True").astype("boolean")
    return df.replace([np.inf, -np.inf], np.nan)

def lonlat(gdf):
    """Longitude/latitude for the web map.

    Converts to the layer's own geographic CRS (for NAD83 UTM zones, NAD83 lon/lat), which is
    only the inverse map projection and needs no datum grids, then labels it WGS84. The datum
    difference (about 1 m in Florida) is far below what the dashboard shows. A direct NAD83 to
    WGS84 transformation can silently return infinite coordinates when PROJ picks a grid-based
    method whose grid is missing, which is what happened on some JupyterHub setups.
    """
    g = gdf.to_crs(gdf.crs.geodetic_crs) if gdf.crs is not None and gdf.crs.is_projected else gdf
    g = g.set_crs(4326, allow_override=True)
    b = g.total_bounds
    if len(g) and not (np.isfinite(b).all() and -180 <= b[0] <= b[2] <= 180 and -90 <= b[1] <= b[3] <= 90):
        raise RuntimeError(f"Coordinate conversion to longitude/latitude failed (bounds {b}). "
                           "Check the PROJ installation, e.g. run with PROJ_DATA and PROJ_LIB unset.")
    return g

def write(gdf, path, precision=5):
    lonlat(gdf).to_file(path, driver="GeoJSON", COORDINATE_PRECISION=precision)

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
        b = lonlat(hs).total_bounds
        if len(h):
            hb = lonlat(h).total_bounds
            b = np.r_[np.minimum(b[:2], hb[:2]), np.maximum(b[2:], hb[2:])]
        index.append({"key": key, "name": name, "bbox": [round(float(v), 5) for v in b],
                      **({"summary": summary(d / "summary_by_group.csv")} if (d / "summary_by_group.csv").exists() else {}),
                      "n_hotspots": int(len(hs)), "n_homes_shown": int(len(h))})
        print(f"{name}: {len(hs)} hotspots, {len(w)} walls, {len(h)} homes ≥ {HOME_MIN_DB} dB")
    from . import __version__
    json.dump({"counties": index, "home_min_db": HOME_MIN_DB, "version": version or __version__}, open(out / "index.json", "w"), indent=1)

