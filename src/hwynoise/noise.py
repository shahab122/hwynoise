"""Noise model: FHWA TNM reference emission levels, line pieces, ground, walls and rows of homes.

Each highway is split into short pieces, and each receptor's hourly Leq is the energy sum over all
pieces within `rmax`:

- Vehicle noise: FHWA TNM emission curves (average pavement, constant flow) for cars, medium and
  heavy trucks.
- Distance and ground: spherical spreading from each piece plus a simple soft-ground term.
- Walls: Kurze-Anderson diffraction at 550 Hz for every path that crosses a wall, capped at 20 dB.
  Shielded paths lose the soft-ground benefit, and a wall never raises the level.
- Rows of homes: 3 dB for the first row in front, then 1.5 dB per row, up to 10 dB. Where a wall and
  rows both stand in the way, only the larger reduction counts.

Not included: terrain, elevated roads and ramps, upper floors, reflections, local streets, and
separate near and far lanes.
"""
from __future__ import annotations

import numpy as np
import shapely
from shapely.geometry import LineString

from .settings import FT, Settings

# (A, B, C) coefficients with speed in mph, level at 50 ft, and source height in metres
REMEL = dict(n_auto=(41.740807, 1.148546, 50.128316, 0.0),
             n_mt=(33.918713, 20.591046, 68.002978, 0.7),
             n_ht=(35.879850, 21.019665, 74.298135, 2.44))
D0, HR, LAMBDA = 15.0, 1.5, 343 / 550   # reference distance (m), receiver height (m), wavelength at 550 Hz
NO_WALLS = np.empty((0, 5))


def emission(kind, mph):
    """TNM reference emission level (dB(A) at 15 m) for one vehicle class at `mph`."""
    a, b, c, _ = REMEL[kind]
    return 10 * np.log10(10 ** (c / 10) + mph ** (a / 10) * 10 ** (b / 10))


def make_pieces(roads, piece_m=15.0):
    """Split roads (with speed_mph, n_auto, n_mt, n_ht per hour) into pieces: x, y and one energy
    term per vehicle class."""
    rows = []
    for s in roads.itertuples():
        L = s.geometry.length
        n = max(1, round(L / piece_m))
        dx = L / n
        p = shapely.line_interpolate_point(s.geometry, (np.arange(n) + .5) * dx)
        e = [10 ** (emission(k, s.speed_mph) / 10) * getattr(s, k) / (s.speed_mph * 1609.34) * D0 ** 2 * dx for k in REMEL]
        rows.append(np.column_stack([shapely.get_x(p), shapely.get_y(p), *[np.full(n, v) for v in e]]))
    return np.vstack(rows)


def wall_segments(geoms, heights_ft):
    """Split walls into straight pieces: x1, y1, x2, y2, height (m)."""
    out = []
    for ln, hh in zip(geoms, heights_ft):
        for part in shapely.get_parts(ln):          # a wall with openings is several pieces
            c = np.asarray(part.simplify(1).coords)[:, :2]
            if len(c) > 1:
                out.append(np.column_stack([c[:-1], c[1:], np.full(len(c) - 1, hh * FT)]))
    return np.vstack(out) if out else NO_WALLS.copy()


def wall_attenuation(path_diff, blocks):
    n = 2 * np.maximum(path_diff, 0) / LAMBDA
    u = np.sqrt(2 * np.pi * n)
    u = np.where(u < 1e-6, 1e-6, u)
    return np.where(blocks, np.minimum(5 + 20 * np.log10(u / np.tanh(u)), 20), 0.0)


def leq(x, y, P, W, settings: Settings | None = None, batch=400, *, ground_alpha=None, rmax=None, rmin=None):
    """Hourly Leq at points x, y from road pieces P with walls W."""
    s = settings or Settings()
    alpha = s.ground_alpha if ground_alpha is None else ground_alpha
    RMAX = s.rmax_m if rmax is None else rmax
    RMIN = s.min_receptor_dist_m if rmin is None else rmin
    x, y = np.asarray(x, float), np.asarray(y, float)
    res = np.full(len(x), -np.inf)
    hs = [REMEL[k][3] for k in REMEL]
    order = np.lexsort((y, x // 400))
    for st in range(0, len(x), batch):
        I = order[st:st + batch]
        X, Y = x[I], y[I]

        def near(a, b, m):
            return (a > X.min() - m) & (a < X.max() + m) & (b > Y.min() - m) & (b < Y.max() + m)

        p = P[near(P[:, 0], P[:, 1], RMAX)]
        if not len(p):
            continue
        dx, dy = p[:, 0] - X[:, None], p[:, 1] - Y[:, None]
        r = np.hypot(dx, dy)
        on = r <= RMAX
        r = np.maximum(r, RMIN)
        if len(W):
            m = RMAX
            w = W[(np.maximum(W[:, 0], W[:, 2]) > X.min() - m) & (np.minimum(W[:, 0], W[:, 2]) < X.max() + m) &
                  (np.maximum(W[:, 1], W[:, 3]) > Y.min() - m) & (np.minimum(W[:, 1], W[:, 3]) < Y.max() + m)]
        else:
            w = W
        att = [np.zeros_like(r) for _ in hs]
        hit_any = np.zeros_like(on)
        for x1, y1, x2, y2, hw in w:
            ex, ey = x2 - x1, y2 - y1
            den = dx * ey - dy * ex
            den = np.where(np.abs(den) < 1e-9, np.nan, den)
            qx, qy = x1 - X[:, None], y1 - Y[:, None]
            t, u = (qx * ey - qy * ex) / den, (qx * dy - qy * dx) / den
            i, j = np.nonzero((t > 0) & (t < 1) & (u >= 0) & (u <= 1) & on)
            if not len(i):
                continue
            a = t[i, j] * r[i, j]
            b = r[i, j] - a                     # a: home to wall, b: wall to road
            hit_any[i, j] = True
            for c, hsrc in enumerate(hs):
                line = HR + (hsrc - HR) * a / r[i, j]
                delta = np.hypot(a, hw - HR) + np.hypot(b, hw - hsrc) - np.hypot(r[i, j], hsrc - HR)
                att[c][i, j] = np.maximum(att[c][i, j], wall_attenuation(delta, hw > line))
        ground = np.minimum((D0 / r) ** alpha, 1)
        E = np.zeros(len(X))
        for c in range(len(hs)):
            walled = np.minimum(10 ** (-att[c] / 10), ground)
            E += np.where(on, p[:, 2 + c] / r ** 2 * np.where(hit_any & (att[c] > 0), walled, ground), 0).sum(1)
        with np.errstate(divide="ignore"):
            res[I] = 10 * np.log10(E)
    return res


def shielded(open_level, walled_level, row_db):
    """Level behind both walls and rows of houses: only the larger of the two reductions counts."""
    return open_level - np.maximum(open_level - walled_level, row_db)


def row_db(rows_in_front):
    """Reduction from rows of homes in front: 3 dB for the first, 1.5 dB per further row, at most 10 dB."""
    r = np.asarray(rows_in_front)
    return np.where(r > 0, np.minimum(3 + 1.5 * (r - 1), 10), 0)


def self_check():
    """A long straight road over hard ground must match the textbook line-source formula.
    Returns (model, formula) in dB(A)."""
    import geopandas as gpd
    r = gpd.GeoDataFrame(dict(speed_mph=[60.], n_auto=[5000.], n_mt=[0.], n_ht=[0.]),
                         geometry=[LineString([(-20000, 0), (20000, 0)])])
    m = leq([0], [60], make_pieces(r), NO_WALLS, ground_alpha=0, rmax=20000)[0]
    f = emission("n_auto", 60) + 10 * np.log10(np.pi * D0 * 5000 / (60 * 1609.34)) + 10 * np.log10(D0 / 60)
    return m, f
