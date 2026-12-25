"""Download features from ArcGIS REST services, with a simple on-disk cache."""
from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pandas as pd
import geopandas as gpd
import requests

from .geo import plain_cols


def query(url, crs, where="1=1", bbox=None, fields="*", tries=5, page_size=None, timeout=90):
    """Download every matching feature, page by page, as a GeoDataFrame in `crs`. bbox is lon/lat."""
    p = dict(where=where, outFields=fields, outSR=4326, f="geojson", returnGeometry="true", geometryPrecision=6)
    if page_size:
        p["resultRecordCount"] = page_size          # smaller replies are less likely to time out
    if bbox is not None:
        p.update(geometry=",".join(f"{v:.6f}" for v in bbox), geometryType="esriGeometryEnvelope",
                 inSR=4326, spatialRel="esriSpatialRelIntersects")
    feats, offset = [], 0
    while True:
        for k in range(tries):
            try:
                r = requests.get(url + "/query", params={**p, "resultOffset": offset}, timeout=timeout)
                r.raise_for_status()
                j = r.json()
                if "error" in j:
                    raise RuntimeError(j["error"])
                break
            except Exception as e:
                if k == tries - 1:
                    raise RuntimeError(f"Download failed for {url}: {e}") from e
                time.sleep(2 * 2 ** k)
        page = j.get("features", [])
        feats += page
        offset += len(page)
        more = j.get("exceededTransferLimit") or j.get("properties", {}).get("exceededTransferLimit")
        if not page or not more:
            break
    feats = [f for f in feats if f.get("geometry")]
    if not feats:
        return gpd.GeoDataFrame(geometry=[], crs=crs)
    return gpd.GeoDataFrame.from_features(feats, crs=4326).to_crs(crs)


class Cache:
    """Pickled downloads in one folder per county."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)

    def get(self, name, fn):
        f = self.folder / f"{name}.pkl"
        if f.exists():
            g = pd.read_pickle(f)
            if len(g) == 0 or np.isfinite(g.total_bounds).all():
                return plain_cols(g)
            print(f"Cached '{name}' has invalid coordinates, so it is being downloaded again")
        g = fn()
        assert len(g) == 0 or np.isfinite(g.total_bounds).all(), f"'{name}' has invalid coordinates"
        g = plain_cols(g)
        g.to_pickle(f)
        return g
