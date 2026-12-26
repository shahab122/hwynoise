"""Receptor levels, hotspots, wall design, ranking with uncertainty, and the check against
recommended walls. Each step reads and extends a `Run` (see pipeline.py)."""
from __future__ import annotations

import numpy as np
import pandas as pd
import geopandas as gpd
import shapely
from shapely.geometry import LineString, Point
from sklearn.cluster import DBSCAN

from . import gaps as gaps_mod, noise
from .settings import FT


# ---------- barriers ----------
def split_barriers(barriers_raw, crs, default_ft):
    """Only constructed walls block noise; recommended ones are kept as an independent check."""
    if len(barriers_raw):
        b = barriers_raw.explode(index_parts=False).reset_index(drop=True)
        t = b["TYPE"].astype(str).str.upper()
        built = b[t.str.startswith("CONSTRUCTED")].copy()
        recommended = b[t.str.startswith("RECOMMENDED")].copy()
        hft = pd.to_numeric(built["FED_HEIGHT"], errors="coerce")
        built["h_ft"] = hft.where(hft.between(4, 35), default_ft)
    else:
        built = gpd.GeoDataFrame({"h_ft": []}, geometry=[], crs=crs)
        recommended = built.copy()
    return built, recommended


# ---------- receptors ----------
def receptor_geometry(run):
    """Nearest road point, side of road, existing wall between home and road, and rows of homes in front."""
    homes, roads, built, s = run.homes, run.roads, run.built, run.s
    line = roads.geometry.values[homes.road_i]
    pos = shapely.line_locate_point(line, homes.geometry.values)
    foot = shapely.line_interpolate_point(line, pos)
    L = shapely.length(line)
    pa = shapely.line_interpolate_point(line, np.clip(pos - 5, 0, L))
    pb = shapely.line_interpolate_point(line, np.clip(pos + 5, 0, L))
    homes["fx"], homes["fy"] = shapely.get_x(foot), shapely.get_y(foot)
    cross = (shapely.get_x(pb) - shapely.get_x(pa)) * (homes.y - homes.fy) - (shapely.get_y(pb) - shapely.get_y(pa)) * (homes.x - homes.fx)
    homes["side"] = np.where(cross >= 0, "L", "R")
    ray = shapely.linestrings(np.stack([homes[["x", "y"]].values, homes[["fx", "fy"]].values], axis=1))
    homes["has_barrier"] = False
    if len(built):
        hit = shapely.STRtree(built.geometry.values).query(ray, predicate="intersects")[0]
        homes.loc[np.unique(hit), "has_barrier"] = True
    homes["rows_in_front"] = 0
    if s.row_shielding:
        i, j = shapely.STRtree(homes.geometry.values).query(ray, predicate="dwithin", distance=12)
        front = homes.dist.values[j] < homes.dist.values[i] - 20
        rows = pd.DataFrame(dict(i=i[front], band=(homes.dist.values[j[front]] // 30).astype(int))).groupby("i").band.nunique()
        homes.loc[rows.index, "rows_in_front"] = rows.values
    homes["row_db"] = noise.row_db(homes.rows_in_front)


def levels(run):
    homes, s = run.homes, run.s
    homes["l_open"] = noise.leq(homes.x, homes.y, run.P, noise.NO_WALLS, s)
    homes["leq"] = noise.shielded(homes.l_open, noise.leq(homes.x, homes.y, run.P, run.W0, s), homes.row_db)
    homes["impacted"] = homes.leq >= s.criteria.impact_dba


# ---------- hotspots ----------
def cluster(df, eps):
    """DBSCAN per highway side, weighted by housing units, so one apartment or condo complex can be a
    hotspot on its own; single houses standing alone are left out."""
    lab = pd.Series(-1, index=df.index)
    n = 0
    for _, g in df.groupby(["ROADWAY", "side"]):
        l = DBSCAN(eps=eps, min_samples=2).fit_predict(g[["x", "y"]], sample_weight=g.units)
        lab[g.index] = np.where(l >= 0, l + n, -1)
        n += l.max() + 1
    return lab


def find_hotspots(run, verbose=True):
    homes = run.homes
    cand = homes[homes.impacted & ~homes.has_barrier]
    homes["hotspot"] = -1
    if len(cand):
        homes.loc[cand.index, "hotspot"] = cluster(cand, run.s.cluster_eps_m)
    run.hot = homes[homes.hotspot >= 0]
    left = cand[homes.loc[cand.index, "hotspot"] < 0]
    if verbose:
        print(f"{run.hot.hotspot.nunique()} hotspots with {run.hot.units.sum():,.0f} units; "
              f"{len(left)} single-unit locations left out ({left.units.sum():,.0f} units)")
    run.eps_sensitivity = pd.DataFrame([dict(eps_m=e, hotspots=int(l[l >= 0].nunique()), homes_grouped=int((l >= 0).sum()))
                                        for e in (75, 100, 150, 200, 300) for l in [cluster(cand, e)]]) if len(cand) else None
    if not len(run.hot):
        raise NoHotspots("No hotspots found.")


class NoHotspots(RuntimeError):
    pass


# ---------- walls ----------
def design_barriers(run, hid):
    """Test roadside (or shoulder) walls for one hotspot against the state criteria. Returns (design, wall)."""
    homes, roads, s, cr = run.homes, run.roads, run.s, run.s.criteria
    g = homes[homes.hotspot == hid]
    rw, side = g.ROADWAY.iloc[0], g.side.iloc[0]
    # Trace the road past the hotspot using the road points nearest each home, so multi-segment roads work
    pts = np.unique(g[["fx", "fy"]].round(1).values, axis=0)
    c = pts.mean(0)
    same = roads[roads.ROADWAY == rw].geometry.values
    ln = same[np.argmin([q.distance(Point(c)) for q in same])]
    s0 = ln.project(Point(c))
    a_, b_ = ln.interpolate(max(s0 - 50, 0)), ln.interpolate(min(s0 + 50, ln.length))
    v = np.array([b_.x - a_.x, b_.y - a_.y])
    v = v / np.hypot(*v)
    homeside = (g[["x", "y"]].values - g[["fx", "fy"]].values).mean(0)
    nrm = np.array([-v[1], v[0]])
    nrm = nrm if nrm @ homeside > 0 else -nrm
    sv = (pts - c) @ v
    lo, hi = sv.min(), sv.max()
    if g.units[g.high_rise].sum() > 0.5 * g.units.sum():
        return dict(hotspot=hid, status="mid- or high-rise: walls not assessed (needs floor-by-floor analysis)"), None
    offset, heights, mount = min(max(g.dist.min() - 10, 0), s.barrier_offset_m[1]), list(s.barrier_heights_ft), "roadside"
    if offset < s.barrier_offset_m[0]:
        lanes_here = roads.loc[roads.ROADWAY == rw, "lanes"].median()
        shoulder = lanes_here / 2 * 3.66 + s.shoulder_extra_m          # outer edge of the outside shoulder
        if s.shoulder_walls and g.dist.min() >= shoulder + 5:
            offset, heights, mount = shoulder, [hh for hh in s.barrier_heights_ft if hh <= s.shoulder_max_ft], "shoulder"
        else:
            return dict(hotspot=hid, status=f"no room for a wall (homes {g.dist.min():.0f} m from centerline)"), None

    access = g.road_access.mode().iloc[0] if "road_access" in g else "not recorded"
    gapped = s.wall_gaps and getattr(run, "gaps", None) is not None and access in gaps_mod.STREET_GAPS
    openings = {}

    def wall(ext):
        st = np.arange(lo - ext, hi + ext + 1, 20.)
        st = st if len(st) > 1 else np.array([lo - 10, hi + 10])
        q = shapely.points(c + st[:, None] * v)
        d = np.array([[a.distance(b) for a in same] for b in q])
        k = d.argmin(1)
        f = [same[i].interpolate(same[i].project(b)) for i, b in zip(k, q)]
        xy = np.array([(p.x, p.y) for p in f]) + offset * nrm
        keep = np.r_[True, np.hypot(*np.diff(xy, axis=0).T) > 1]
        w = LineString(xy[keep]) if keep.sum() > 1 else None
        if gapped:
            w, n = gaps_mod.cut_wall(w, run.gaps, s)
            openings[ext] = n
        return w

    back = max(g.dist.median() - offset, 0)                       # typical distance from homes to the wall
    exts = sorted({*s.barrier_extensions_m, *(min(k * back, s.max_extension_m) for k in s.barrier_extension_factors)})
    # Credit only this hotspot's homes and homes that belong to no other hotspot, so no home is counted twice
    pool = homes[(homes.ROADWAY == rw) & (homes.side == side) & ~homes.has_barrier & homes.hotspot.isin([-1, hid])]
    tried = []
    for ext in exts:
        R = pool[pool.within(g.geometry.union_all().buffer(max(250, ext + 100)))]   # every home near the wall can benefit
        w = wall(ext)
        if w is None:
            continue
        for hft in heights:
            il = R.leq - noise.shielded(R.l_open, noise.leq(R.x, R.y, run.P, np.vstack([run.W0, noise.wall_segments([w], [hft])]), s), R.row_db)
            ben = il >= cr.benefit_db
            nb = R.units[ben].sum()
            cost = w.length / FT * hft * cr.cost_per_sqft
            d = dict(hotspot=hid, mount=mount, height_ft=hft, length_ft=w.length / FT, cost=cost, benefited_units=nb,
                     cost_per_benefited=cost / nb if nb else np.inf, max_reduction=il.max(),
                     ok_noise=R.units[ben & R.impacted].sum() >= cr.min_impacted_benefited, ok_goal=il.max() >= cr.design_goal_db)
            d["ok_cost"] = d["cost_per_benefited"] <= cr.max_cost_per_benefited
            d["impacted_protected"] = R.units[ben & R.impacted].sum()
            d["wall_openings"] = openings.get(ext, 0)
            tried.append((d, w))
    if not tried:
        return dict(hotspot=hid, status="no room for a wall"), None
    ok = [t for t in tried if t[0]["ok_noise"] and t[0]["ok_goal"] and t[0]["ok_cost"]]
    if ok:   # cheapest passing wall that still protects nearly as many impacted homes as the best passing wall
        need = s.cover_share * max(t[0]["impacted_protected"] for t in ok)
        best = min((t for t in ok if t[0]["impacted_protected"] >= need), key=lambda t: t[0]["cost"])
        best[0]["designs_passing"] = len(ok)
    else:    # nothing passes: report the closest design (most tests passed, then most protected, then largest reduction)
        best = max(tried, key=lambda t: (t[0]["ok_noise"] + t[0]["ok_goal"] + t[0]["ok_cost"], t[0]["impacted_protected"], t[0]["max_reduction"]))
        best[0]["designs_passing"] = 0
    d = best[0]
    d["status"] = "passes screening" if d["ok_noise"] and d["ok_goal"] and d["ok_cost"] else "fails: " + ", ".join(
        n for n, k in (("noise reduction", "ok_noise"), ("design goal", "ok_goal"), ("cost", "ok_cost")) if not d[k])
    return d, best[1]


def design_all(run):
    hot = run.hot
    ds, walls = [], []
    for hid in sorted(hot.hotspot.unique()):
        d, w = design_barriers(run, hid)
        ds.append(d)
        walls.append(w)
    design = gpd.GeoDataFrame(ds, geometry=walls, crs=run.crs)
    for c in ("mount", "impacted_protected", "designs_passing", "wall_openings", "benefited_units", "cost_per_benefited", "cost", "height_ft", "length_ft", "max_reduction"):
        if c not in design:
            design[c] = np.nan
    if "road_access" not in hot:
        hot = hot.assign(road_access="not recorded")
    acc = hot.groupby(["hotspot", "road_access"]).units.sum().reset_index().sort_values("units").drop_duplicates("hotspot", keep="last")
    sm = hot.groupby("hotspot").agg(ROADWAY=("ROADWAY", "first"), side=("side", "first"), impacted_units=("units", "sum"),
                                    mean_leq=("leq", "mean"), max_leq=("leq", "max"), nearest_m=("dist", "min"),
                                    large_parcels=("large_parcel", "sum")).reset_index()
    for col in ("multi_unit", "high_rise", "mobile_home"):
        sm[f"{col}_share"] = (hot[hot[col]].groupby("hotspot").units.sum().reindex(sm.hotspot).fillna(0).values / sm.impacted_units).round(2)
    sm["impacted_units"] = sm.impacted_units.round().astype(int)
    sm["road_access"] = sm.hotspot.map(acc.set_index("hotspot").road_access).fillna("not recorded")
    run.design = design.merge(sm, on="hotspot")


# ---------- ranking ----------
def rank(run):
    """Monte Carlo ranking: each draw shifts levels (a shared error per highway plus a local error per home)
    and traffic, then reranks by noisy units, overall and within each building group."""
    homes, hot, design, s = run.homes, run.hot, run.design, run.s
    rng = np.random.default_rng(s.seed)
    ids = design.hotspot.values
    zone = homes[~homes.has_barrier & (homes.leq >= s.criteria.impact_dba - 8)].copy()
    hp = hot.reset_index(drop=True)
    zone["z"] = -1
    for (rw, sd), g in zone.groupby(["ROADWAY", "side"]):
        m = hp[(hp.ROADWAY == rw) & (hp.side == sd)]
        if len(m):
            dd, ii = shapely.STRtree(m.geometry.values).query_nearest(g.geometry.values, return_distance=True, all_matches=False)[::-1]
            ok = dd <= s.cluster_eps_m
            zone.loc[g.index[ii[0][ok]], "z"] = m.hotspot.values[ii[1][ok]]
    zone = zone[zone.z >= 0]
    code_rw = pd.factorize(zone.ROADWAY)[0]
    nrw = code_rw.max() + 1
    col = pd.Series(np.arange(len(ids)), index=ids)[zone.z].values
    count = np.zeros((s.n_draws, len(ids)))
    for n in range(s.n_draws):
        shared = rng.normal(0, s.model_sd_db / np.sqrt(2), nrw)[code_rw] + 10 * np.log10(np.clip(rng.normal(1, s.aadt_cv, nrw), .5, 1.5))[code_rw]
        L_ = zone.leq.values + shared + rng.normal(0, s.model_sd_db / np.sqrt(2), len(zone))
        count[n] = np.bincount(col, weights=zone.units.values * (L_ >= s.criteria.impact_dba), minlength=len(ids))
    rk = (-count).argsort(1, kind="stable").argsort(1) + 1
    design["units_p05"], design["units_p95"] = np.percentile(count, [5, 95], axis=0)
    design["top10_share"] = (rk <= 10).mean(0)
    design["rank_p05"], design["rank_p95"] = np.percentile(rk, [5, 95], axis=0)
    design["group"] = np.where(design.multi_unit_share > s.multi_share, "Multi-unit buildings", "Ground-level homes")
    grank = np.zeros_like(rk)
    for gname in design.group.unique():
        cols = np.where(design.group == gname)[0]
        grank[:, cols] = (-count[:, cols]).argsort(1, kind="stable").argsort(1) + 1
    design["group_top10_share"] = (grank <= 10).mean(0)
    run.zone_poly = hot.groupby("hotspot").geometry.apply(lambda g: g.union_all().buffer(80)).reindex(ids)
    rec = run.recommended
    design["fdot_recommended"] = [bool(len(rec)) and rec.intersects(z).any() for z in run.zone_poly]
    design["passes"] = design.status.eq("passes screening")
    design = design.sort_values(["impacted_units", "max_leq"], ascending=False).reset_index(drop=True)
    design.insert(0, "rank", design.index + 1)
    design.insert(1, "group_rank", design.groupby("group").cumcount() + 1)
    run.design = design


def summarize(df, impact_dba=66.0):
    p = df[df.passes]
    return pd.Series({
        f"Hotspots": len(df), f"Noisy housing units (≥ {impact_dba:g} dB(A))": df.impacted_units.sum(),
        "Hotspots passing screening": len(p), "Noisy units in passing hotspots": p.impacted_units.sum(),
        "Noisy units protected by passing walls (≥ 5 dB)": p.impacted_protected.sum(),
        "All units benefited by passing walls": p.benefited_units.sum(),
        "Cost of passing walls ($ million)": round(p.cost.sum() / 1e6, 1),
        "Median cost per benefited unit ($)": round(p.cost_per_benefited.median()) if len(p) else np.nan,
        "Hotspots facing an FDOT-recommended wall (%)": round(100 * df.fdot_recommended.mean()),
        "Stable in group top 10 (≥ 80% of draws)": int((df.group_top10_share >= 0.8).sum()),
        "Noisy units in mobile homes": (df.impacted_units * df.mobile_home_share).sum(),
        "Hotspots not assessed: mid- or high-rise": int(df.status.str.startswith("mid- or high-rise").sum()),
        "Passing walls on the shoulder": int((p["mount"] == "shoulder").sum()),
        "Hotspots on roads without access control": int((df.get("road_access", pd.Series(dtype=str)) == "none").sum())})


def summary_table(design, impact_dba=66.0):
    t = pd.concat({**{g: summarize(q, impact_dba) for g, q in design.groupby("group")}, "All hotspots": summarize(design, impact_dba)}, axis=1)
    return t.apply(lambda col: [("—" if pd.isna(v) else f"{v:,.1f}" if "million" in i else f"{v:,.0f}") for i, v in col.items()])


# ---------- check against recommended walls ----------
def _hits(lines, layer):
    if not len(layer):
        return np.zeros(len(lines), bool)
    return np.isin(np.arange(len(lines)), shapely.STRtree(layer.geometry.values).query(lines, predicate="intersects")[0])


def recommended_check(run, step=20):
    """Every `step` m along each highway side: does a recommended wall, an existing wall or a hotspot face it?
    Returns (check table, missed stretches of 200 m or more)."""
    roads, homes, design, s = run.roads, run.homes, run.design, run.s
    zones = gpd.GeoDataFrame(design[["hotspot", "side", "passes"]], geometry=list(run.zone_poly.reindex(design.hotspot)), crs=run.crs)
    rows = []
    for rw, g in roads.groupby("ROADWAY"):
        for ln in g.geometry:
            for s_ in np.arange(step / 2, ln.length, step):
                a, b, p = ln.interpolate(max(s_ - 5, 0)), ln.interpolate(min(s_ + 5, ln.length)), ln.interpolate(s_)
                v = np.array([b.x - a.x, b.y - a.y])
                v /= np.hypot(*v) or 1
                for sd, n in (("L", (-v[1], v[0])), ("R", (v[1], -v[0]))):   # L/R match the side used for homes
                    rows.append(dict(ROADWAY=rw, side=sd, x=p.x, y=p.y,
                                     near=LineString([p, (p.x + s.wall_probe_m * n[0], p.y + s.wall_probe_m * n[1])]),
                                     far=LineString([p, (p.x + s.receptor_buffer_m * n[0], p.y + s.receptor_buffer_m * n[1])])))
    rs = pd.DataFrame(rows)
    rs["recommended"] = _hits(rs.near.values, run.recommended)
    rs["existing"] = _hits(rs.near.values, run.built)
    rs["hotspot"] = False
    for sd in ("L", "R"):          # a hotspot only counts on its own side of the road
        k = (rs.side == sd).values
        rs.loc[k, "hotspot"] = _hits(rs.far.values[k], zones[zones.side == sd])
    hb = homes[["side", "geometry"]].assign(geometry=homes.geometry.buffer(25))
    rs["homes_nearby"] = False
    for sd in ("L", "R"):
        k = (rs.side == sd).values
        rs.loc[k, "homes_nearby"] = _hits(rs.far.values[k], hb[hb.side == sd])
    fr = rs[~rs.existing]          # roadside without an existing wall
    base, hit_rate = fr.recommended.mean(), fr[fr.hotspot].recommended.mean()
    out = [dict(hotspots="All", roadside_km=len(fr) * step / 1000, base_rate=base, hit_rate=hit_rate,
                enrichment=hit_rate / base if base else np.nan, recall=fr[fr.recommended].hotspot.mean())]
    gz = zones.assign(group=design.set_index("hotspot").group.reindex(zones.hotspot).values)
    for gname in sorted(gz.group.unique()):
        hg = np.zeros(len(rs), bool)
        for sd in ("L", "R"):
            k = (rs.side == sd).values
            hg[k] = _hits(rs.far.values[k], gz[(gz.side == sd) & (gz.group == gname)])
        f2 = rs.assign(hg=hg)[~rs.existing]
        hr = f2[f2.hg].recommended.mean()
        out.append(dict(hotspots=gname, roadside_km=len(fr) * step / 1000, base_rate=base, hit_rate=hr,
                        enrichment=hr / base if base else np.nan, recall=f2[f2.recommended].hg.mean()))
    fh = fr[fr.homes_nearby]
    bh, hh = fh.recommended.mean(), fh[fh.hotspot].recommended.mean()
    out.append(dict(hotspots="All, roadside with homes only", roadside_km=len(fh) * step / 1000, base_rate=bh, hit_rate=hh,
                    enrichment=hh / bh if bh else np.nan, recall=fh[fh.recommended].hotspot.mean()))
    check = pd.DataFrame(out).round(2)

    m = fr[fr.recommended & ~fr.hotspot].copy()
    m["run"] = ((m.index.to_series().diff() != 2) | (m.side != m.side.shift())).cumsum()
    missed = m.groupby("run").agg(ROADWAY=("ROADWAY", "first"), side=("side", "first"), length_m=("x", lambda q: step * len(q)),
                                  x=("x", "mean"), y=("y", "mean"), homes_nearby=("homes_nearby", "mean"))
    missed["homes_nearby"] = np.where(missed.homes_nearby >= 0.5, "yes", "no")
    missed = gpd.GeoDataFrame(missed, geometry=gpd.points_from_xy(missed.x, missed.y), crs=run.crs)
    missed = missed[missed.length_m >= 200].sort_values("length_m", ascending=False)
    missed["lat"], missed["lon"] = missed.to_crs(4326).geometry.y.round(4), missed.to_crs(4326).geometry.x.round(4)
    run.zones = zones
    return check, missed
