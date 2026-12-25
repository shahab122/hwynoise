"""Imagery check list: places to inspect on satellite imagery before citing results."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import geopandas as gpd

CHECK_COLUMNS = ["homes_really_there (yes/no/partly)", "wall_not_in_inventory (yes/no)", "stories (1/2/3+/mixed)",
                 "ramp_or_interchange (yes/no)", "homes_face_highway_or_backed_by_other_buildings", "other_notes"]


def check_list(results: Path, out_csv: Path | None = None):
    """About 8 places per county run: the top 3 hotspots in each group, any 'no room for a wall', large hotspots
    where the best wall protects few units, hotspots whose size jumps in the random draws, and the two longest
    missed recommended-wall stretches. Each comes with a satellite link and blank columns to fill in."""
    results = Path(results)
    rows = []
    for gp in sorted(results.glob("*_county/noise_hotspots.gpkg")):
        county = gp.parent.name.replace("_county", "").replace("_", " ").title()
        hz = gpd.read_file(gp, layer="hotspots")
        pt = hz.to_crs(hz.estimate_utm_crs()).geometry.centroid.to_crs(4326)
        hz["lat"], hz["lon"] = pt.y.round(5), pt.x.round(5)
        pick = {}

        def add(df, why):
            for _, r in df.iterrows():
                pick.setdefault(r.hotspot, (r, why))

        for g in hz.group.unique():
            add(hz[hz.group == g].nsmallest(3, "group_rank"), f"top 3 {g.lower()}")
        add(hz[hz.status.str.startswith("no room")], "no room for a wall")
        add(hz[(hz.impacted_units >= 50) & (hz.impacted_protected.fillna(0) < 0.2 * hz.impacted_units)].nlargest(2, "impacted_units"),
            "many noisy units, best wall protects few")
        add(hz[(hz.units_p95 > 5 * hz.impacted_units) & (hz.impacted_units < 50)].nlargest(1, "units_p95"),
            "size jumps in random draws (merges with a neighbor)")
        for hid, (r, why) in pick.items():
            rows.append(dict(county=county, kind="hotspot", id=int(hid), why=why, group=r.group, group_rank=r.group_rank,
                             ROADWAY=r.ROADWAY, side=r.side, impacted_units=r.impacted_units, max_leq=round(r.max_leq, 1),
                             nearest_m=round(r.nearest_m), status=r.status, lat=r.lat, lon=r.lon))
        try:
            ms = gpd.read_file(gp, layer="missed_fdot_stretches").nlargest(2, "length_m")
            for i, r in ms.iterrows():
                rows.append(dict(county=county, kind="missed recommended wall", id=int(i),
                                 why=f"recommended wall, {r.length_m:.0f} m, no hotspot", ROADWAY=r.ROADWAY, side=r.side, lat=r.lat, lon=r.lon))
        except Exception:
            pass
    chk = pd.DataFrame(rows)
    if len(chk):
        chk["satellite_link"] = [f"https://www.google.com/maps/@?api=1&map_action=map&center={a},{b}&zoom=18&basemap=satellite"
                                 for a, b in zip(chk.lat, chk.lon)]
        for c in CHECK_COLUMNS:
            chk[c] = ""
        chk.to_csv(out_csv or results / "imagery_check.csv", index=False)
    return chk
