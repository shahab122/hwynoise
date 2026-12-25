"""Small geospatial helpers shared by the modules."""
from __future__ import annotations

import pandas as pd
import geopandas as gpd
from shapely.geometry import Point

try:  # keep plain text column names; some pandas setups switch to Arrow text and break GeoPandas
    pd.set_option("future.infer_string", False)
except Exception:
    pass


def plain_cols(df):
    """Column names as ordinary Python text (avoids 'ArrowExtensionArray has no attribute sum')."""
    df.columns = pd.Index([str(c) for c in df.columns], dtype=object)
    return df


def check_proj() -> None:
    """Some shared servers tell PROJ to fetch correction grids online. If that fails, every coordinate
    becomes infinity. Switch the network off and fall back to the PROJ files shipped with pyproj."""
    import pyproj
    import geopandas.array as _ga

    def ok():
        if hasattr(getattr(_ga, "TransformerFromCRS", None), "cache_clear"):
            _ga.TransformerFromCRS.cache_clear()
        p = gpd.GeoSeries([Point(-80.17, 26.30)], crs=4326).to_crs("EPSG:26917").iloc[0]
        return abs(p.x - 582853) < 50 and abs(p.y - 2909167) < 50

    pyproj.network.set_network_enabled(False)
    if not ok():
        from pathlib import Path
        d = Path(pyproj.__file__).parent / "proj_dir" / "share" / "proj"
        if d.exists():
            pyproj.datadir.set_data_dir(str(d))
    if not ok():
        raise RuntimeError(f"Coordinate conversion is broken here: pyproj {pyproj.__version__}, "
                           f"data in {pyproj.datadir.get_data_dir()}")


def utm_crs_for_lon(lon: float) -> str:
    """NAD83 UTM zone (EPSG:269xx) for a longitude in the contiguous US."""
    zone = int((lon + 180) // 6) + 1
    return f"EPSG:{26900 + zone}"
