"""Files written for each county run: GeoPackage, tables, an interactive map and figures."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import geopandas as gpd
from shapely.geometry import Point


def hotspot_polygons(run):
    hz = run.design.merge(run.zone_poly.rename("zone").reset_index(), on="hotspot")
    return gpd.GeoDataFrame(hz.drop(columns="geometry"), geometry=list(hz.zone), crs=run.crs).drop(columns="zone")


def save_files(run, out: Path):
    out.mkdir(parents=True, exist_ok=True)
    gpkg = out / "noise_hotspots.gpkg"
    if gpkg.exists():
        gpkg.unlink()
    run.homes.drop(columns=["fx", "fy"]).to_file(gpkg, layer="homes")
    hotspot_polygons(run).to_file(gpkg, layer="hotspots")
    dw = run.design[run.design.geometry.notna()]
    if len(dw):
        dw.to_file(gpkg, layer="candidate_barriers")
    if len(run.missed):
        run.missed.to_file(gpkg, layer="missed_fdot_stretches")
    if len(run.missing_tiles):
        run.missing_tiles.to_file(gpkg, layer="missing_parcel_tiles")
    if getattr(run, "gaps", None) is not None and len(run.gaps):
        run.gaps.to_file(gpkg, layer="access_points")
    run.design.drop(columns="geometry").to_csv(out / "hotspot_ranking.csv", index=False)
    run.check.to_csv(out / "fdot_check.csv", index=False)
    run.summary.to_csv(out / "summary_by_group.csv")
    if run.val_scores is not None:
        run.val_scores.to_csv(out / "validation_scores.csv", index=False)
        run.val.drop(columns="geometry").to_csv(out / "validation_receptors.csv", index=False)


def figures(run, out: Path, show=False):
    import matplotlib.pyplot as plt
    from matplotlib.ticker import ScalarFormatter, NullFormatter
    homes, design, cr = run.homes, run.design, run.s.criteria
    fig, ax = plt.subplots(1, 2, figsize=(13, 5))
    for flag, color, name in ((False, "#b2182b", "No barrier"), (True, "#1b7837", "Existing barrier")):
        q = homes[homes.has_barrier == flag]
        ax[0].scatter(q.dist, q.leq, s=6, alpha=.4, color=color, label=name)
    ax[0].axhline(cr.impact_dba, color="k", ls="--", lw=1)
    ax[0].set(xlabel="Distance to road centerline (m)", ylabel="Estimated worst-hour Leq, dB(A)", title="Noise at homes")
    ax[0].legend()
    q = design[design.benefited_units > 0]
    for flag, color, name in ((True, "#2166ac", "Passes screening"), (False, "#ef8a62", "Fails")):
        z = q[q.passes == flag]
        ax[1].scatter(z.benefited_units, z.cost_per_benefited / 1000, s=45, color=color, label=name)
    ax[1].axhline(cr.max_cost_per_benefited / 1000, color="k", ls="--", lw=1)
    if len(q):
        ax[1].set_xscale("log")
        ax[1].set_yscale("log")
        for axis in (ax[1].xaxis, ax[1].yaxis):
            axis.set_major_formatter(ScalarFormatter())
            axis.set_minor_formatter(NullFormatter())
        ax[1].set_yticks([10, 20, 50, 64, 100, 200, 500])
        ax[1].set_ylim(q.cost_per_benefited.min() / 1500, max(q.cost_per_benefited.max() / 700, 80))
    ax[1].set(xlabel="Benefited housing units", ylabel="Cost per benefited unit ($ thousand)", title="Candidate barriers")
    ax[1].legend()
    plt.tight_layout()
    plt.savefig(out / "figures.png", dpi=300)
    if run.val is not None:
        f2, a2 = plt.subplots(figsize=(5, 5))
        lim = [45, 85]
        for st, d in run.val.groupby("study"):
            a2.scatter(d.tnm_leq, d.physics, s=6, alpha=.5, label=st)
        a2.plot(lim, lim, "k--", lw=1)
        a2.axhline(cr.impact_dba, c="gray", lw=.5)
        a2.axvline(cr.impact_dba, c="gray", lw=.5)
        a2.set(xlim=lim, ylim=lim, xlabel="TNM level in the noise study, dB(A)", ylabel="This model, dB(A)")
        a2.legend(fontsize=7)
        f2.savefig(out / "validation.png", dpi=200, bbox_inches="tight")
    if show:
        plt.show()
    else:
        plt.close("all")


def web_map(run, out: Path):
    """Interactive Folium map (hotspot_map.html). Needs `pip install hwynoise[map]`."""
    import folium
    roads, built, rec, design = run.roads, run.built, run.recommended, run.design
    g4 = lambda g: g.to_crs(4326)
    ctr = g4(gpd.GeoSeries([Point(run.homes.x.mean(), run.homes.y.mean())], crs=run.crs)).iloc[0]
    m = folium.Map([ctr.y, ctr.x], zoom_start=14 if run.area == "test" else 11, tiles="OpenStreetMap")
    folium.GeoJson(g4(roads[["ROADWAY", "AADT", "geometry"]]), name="Highways", style_function=lambda f: dict(color="#555", weight=3),
                   tooltip=folium.GeoJsonTooltip(["ROADWAY", "AADT"])).add_to(m)
    if len(built):
        folium.GeoJson(g4(built[["h_ft", "geometry"]]), name="Existing barriers", style_function=lambda f: dict(color="#1b7837", weight=5)).add_to(m)
    if len(rec):
        folium.GeoJson(g4(rec[["geometry"]]), name="Recommended walls", style_function=lambda f: dict(color="#762a83", weight=5, dashArray="6")).add_to(m)
    hz = hotspot_polygons(run)
    folium.GeoJson(g4(hz[["group", "group_rank", "impacted_units", "max_leq", "multi_unit_share", "status", "geometry"]].round(2)), name="Hotspots",
                   style_function=lambda f: dict(color="#b2182b" if f["properties"]["status"] == "passes screening" else "#ef8a62", weight=2, fillOpacity=.35),
                   tooltip=folium.GeoJsonTooltip(["group", "group_rank", "impacted_units", "max_leq", "status"])).add_to(m)
    cw = design[design.passes & design.geometry.notna()]
    if len(cw):
        folium.GeoJson(g4(cw[["rank", "height_ft", "geometry"]]), name="Candidate barriers", style_function=lambda f: dict(color="#2166ac", weight=4)).add_to(m)
    if len(run.missing_tiles):
        folium.GeoJson(g4(run.missing_tiles), name="Missing parcel data",
                       style_function=lambda f: dict(color="#666", weight=1, fillColor="#999", fillOpacity=.5)).add_to(m)
    for _, q in run.missed.iterrows():
        folium.CircleMarker([q.lat, q.lon], radius=7, color="#000", fill=True, tooltip=f"Missed recommended wall, {q.length_m:.0f} m").add_to(m)

    def line(color, dash=""):
        return f'<svg width="18" height="8"><line x1="1" y1="4" x2="17" y2="4" stroke="{color}" stroke-width="3" stroke-dasharray="{dash}"/></svg>'

    def patch(color):
        return f'<svg width="18" height="10"><rect x="1" y="1" width="16" height="8" fill="{color}" fill-opacity="0.35" stroke="{color}" stroke-width="1.5"/></svg>'

    ring = '<svg width="18" height="12"><circle cx="9" cy="6" r="4" fill="#000" fill-opacity="0.2" stroke="#000" stroke-width="2"/></svg>'
    rows = [(line("#555"), "Highway"), (line("#1b7837"), "Existing wall"), (line("#762a83", "4,2"), "Recommended wall"),
            (patch("#b2182b"), "Hotspot, passes"), (patch("#ef8a62"), "Hotspot, fails"),
            (line("#2166ac"), "Candidate wall"), (ring, "Missed recommended wall"), (patch("#999"), "Missing parcel data")]
    legend = ('<details open style="position:fixed; bottom:20px; right:10px; z-index:9999; background:rgba(255,255,255,.9); '
              'padding:3px 7px; border:1px solid #aaa; border-radius:3px; font:11px/1.35 Arial,sans-serif; max-width:170px">'
              f'<summary style="cursor:pointer; font-weight:bold">{run.county.name} County{" (test area)" if run.area == "test" else ""}</summary>'
              + "".join(f'<div style="display:flex; align-items:center; gap:4px">{sym}<span>{txt}</span></div>' for sym, txt in rows)
              + f'<div style="color:#666; margin-top:2px">Hotspot: &ge; {run.s.criteria.impact_dba:g} dB(A), no wall</div></details>')
    m.get_root().html.add_child(folium.Element(legend))
    folium.LayerControl().add_to(m)
    m.save(out / "hotspot_map.html")
    return m
