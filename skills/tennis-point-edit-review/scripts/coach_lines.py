"""Look for painted intersections near an existing, rough court map."""

import math

import numpy as np
from coach_geometry import BASE, CV_KEYS, HALF, SERVICE, _homography, landmarks, project


def _pixels(gray, xy):
    x, y = np.moveaxis(xy, -1, 0)
    u, v = x.astype(int), y.astype(int)
    u = np.clip(u, 0, gray.shape[1] - 2)
    v = np.clip(v, 0, gray.shape[0] - 2)
    a, b = x - u, y - v
    out = (
        (1 - a) * (1 - b) * gray[v, u]
        + a * (1 - b) * gray[v, u + 1]
        + (1 - a) * b * gray[v + 1, u]
        + a * b * gray[v + 1, u + 1]
    )
    return np.where((a >= 0) & (a <= 1) & (b >= 0) & (b <= 1), out, np.nan)


def _centres(gray, along, normal, radius):
    # A stripe should be brighter than both flanks along its normal.
    pad = max(6, round(radius * 0.65))
    offset = np.arange(-radius - pad, radius + pad + 1)
    profiles = _pixels(gray, along[:, None] + offset[None, :, None] * normal)
    peak = profiles[:, pad:-pad]
    contrasts = [
        peak
        - np.maximum(
            np.roll(profiles, width, axis=1)[:, pad:-pad], np.roll(profiles, -width, axis=1)[:, pad:-pad]
        )
        for width in {2, 4, pad // 2, pad}
    ]
    strength = np.fmax.reduce(contrasts) - np.abs(offset[pad:-pad]) * 0.6
    strength = np.nan_to_num(strength, nan=0)
    # Keep distinct peaks. A bright net tape may pass through the same band.
    peaks = (
        (strength > 14)
        & (strength >= np.roll(strength, 1, axis=1))
        & (strength > np.roll(strength, -1, axis=1))
    )
    idx, col = np.nonzero(peaks)
    k = col + pad
    # Centre at half prominence, for wide baselines and anti-aliased edges.
    threshold = profiles[idx, k] - 0.5 * strength[idx, col]
    edges = []
    for side in [-1, 1]:
        seq = profiles[idx[:, None], k[:, None] + side * np.arange(pad + 1)]
        below = seq <= threshold[:, None]
        j = np.argmax(below, axis=1)
        r = np.arange(len(idx))
        top, bottom = seq[r, j - 1], seq[r, j]
        frac = (top - threshold) / np.maximum(1e-9, top - bottom)
        edges.append(np.where(j, k + side * (j - 1 + frac), np.nan))
    delta = (edges[0] + edges[1]) * 0.5 - (pad + radius)
    valid = np.isfinite(delta)
    same = np.abs(np.diff(delta, prepend=-111)) < 1.6
    valid &= ~((np.diff(idx, prepend=-1) == 0) & same)
    return idx[valid], delta[valid]


def _paint(gray, ends, radius):
    a, b = ends
    length = np.linalg.norm(b - a)
    if length < 45 or length > max(gray.shape) * 4:
        return None
    d = (b - a) / length
    normal = np.array([-d[1], d[0]])
    ts = np.linspace(0.004, 0.996, 241)
    where, delta = _centres(gray, a + (b - a) * ts[:, None], normal, radius)
    if len(where) < 75:
        return None
    t = ts[where]
    # Vote for a line in offset vs distance. Count at most one peak per profile.
    index = np.unique(np.linspace(0, len(t) - 1, 42, dtype=int))
    i, j = np.where(t[index[None, :]] - t[index[:, None]] > 0.35)
    if not len(i):
        return None
    i, j = index[i], index[j]
    slope = (delta[j] - delta[i]) / (t[j] - t[i])
    error = np.abs(delta[None, :] - delta[i, None] - (t[None, :] - t[i, None]) * slope[:, None])
    width = max(1.65, radius * 0.085)
    starts = np.nonzero(np.diff(where, prepend=-1))[0]
    cost = np.minimum.reduceat(error, starts, axis=1)
    take = np.maximum(0, 1 - (cost / width) ** 2).sum(axis=1).argmax()
    residual = error[take]
    for _ in range(3):
        best = np.full(len(ts), np.inf)
        np.minimum.at(best, where, residual)
        mask = (residual == best[where]) & (residual < width)
        if mask.sum() < 94 or np.ptp(t[mask]) < 0.6:
            return None
        drift, x = np.polyfit(t[mask], delta[mask], 1)
        residual = np.abs(delta - drift * t - x)
    n = normal - d * drift / length
    n = n / np.linalg.norm(n)
    # Confirm on new samples in between the fitted profiles. Dense texture
    # gives many possible ridges but little coherent contrast along any one.
    blend = (ts[:-1] + ts[1:]) * 0.5
    centres = a + blend[:, None] * (b - a) + (x + drift * blend)[:, None] * normal
    gap = max(3, radius * 0.52)
    values = _pixels(gray, centres[:, None] + np.array([-gap, 0, gap])[None, :, None] * n)
    values = values[np.isfinite(values).all(axis=1)]
    if len(values) < 75:
        return None
    light = values[:, 1] - np.maximum(values[:, 0], values[:, 2])
    if np.mean(light > 12) < 0.59 or np.median(light) < 17:
        return None
    return n, n @ (a + x * normal), a, d, length * t[mask], len(np.unique(where[mask])) / len(ts)


def _hit(line1, line2, guess, radius, gray, xy):
    if line1 is None or line2 is None:
        return
    lines = (line1, line2)
    matrix = np.array([line[0] for line in lines])
    if abs(np.linalg.det(matrix)) < 0.17:
        return
    point = np.linalg.solve(matrix, [line[1] for line in lines])
    if np.linalg.norm(point - guess) > 1.8 * radius:
        return
    # Evidence on both branches close to the intersection. Avoid extrapolating
    # a detected stripe into a hidden baseline corner.
    for _, _, a, d, s, _ in lines:
        if np.count_nonzero(np.abs(s - (point - a) @ d) < 2.2 * radius) < 2:
            return
    x, y = np.rint(point).astype(int)
    h, w = gray.shape
    if min(x, y, w - 1 - x, h - 1 - y) < 3:
        return
    panel = gray[max(0, y - radius) : y + radius + 1, max(0, x - radius) : x + radius + 1]
    middle = gray[y - 1 : y + 2, x - 1 : x + 2]
    if middle.mean() < np.percentile(panel, 30) + 12:
        return
    # Beyond an endpoint, paint should stop. This helps catch the net tape
    # overlaid across the service boxes and other continuous bright bands.
    u, v = xy
    ends = (
        np.sign(v) if abs(v) == BASE or u == 0 else 0,
        np.sign(u) if abs(v) == SERVICE or abs(u) == 5.485 else 0,
    )
    for (n, *_), sign in zip(lines, ends):
        if not sign:
            continue
        along = point + np.linspace(0.7 * radius, 1.8 * radius, 24)[:, None] * sign * np.array(
            [n[1], -n[0]]
        )
        tests = _pixels(gray, along[:, None] + np.array([-0.34, 0, 0.34])[None, :, None] * n * radius)
        if np.mean(tests[:, 1] > np.maximum(tests[:, 0], tests[:, 2]) + 16) > 0.58:
            return
    return {"xy": np.round(point, 2).tolist(), "support": round(min(line[-1] for line in lines), 2)}


def crossings(gray, h):
    """Inspect one source image. Never generate points from a projection alone.

    support is the smaller fitted fraction of the two lines, not a probability.
    All thresholds are pixel heuristics for suggestions a reviewer must verify.
    """
    radius = round(np.clip(math.hypot(*gray.shape) * 0.011, 7, 40))
    lines = {}
    for x in (-5.485, -HALF, 0, HALF, 5.485):
        y = BASE if x else SERVICE
        lines[0, x] = _paint(gray, project(h, [[x, -y], [x, y]]), radius)
    for y in (-BASE, -SERVICE, SERVICE, BASE):
        x = HALF if abs(y) == SERVICE else 5.485
        lines[1, y] = _paint(gray, project(h, [[-x, y], [x, y]]), radius)
    found = {}
    for key, xyz in landmarks().items():
        if key in CV_KEYS:
            x, y = xyz[:2]
            p = _hit(lines[0, x], lines[1, y], project(h, [x, y])[0], radius, gray, (x, y))
            if p:
                found[key] = p
    # Check each row against the *other* detected rows where they span
    # the court. Keep the pixel intersections, never replace by projections.
    world = landmarks()
    drop = set()
    for y in {-BASE, -SERVICE, SERVICE, BASE}:
        keys = [k for k in found if world[k][1] != y]
        if len(keys) < 4:
            continue
        xy = np.array([world[k][:2] for k in keys])
        if np.ptp(xy[:, 1]) < 12 or np.ptp(xy[:, 0]) < 6:
            continue
        try:
            guide = _homography(xy, np.array([found[k]["xy"] for k in keys]))
            for k, p in found.items():
                if world[k][1] == y:
                    delta = np.linalg.norm(project(guide, world[k][:2])[0] - p["xy"])
                    if delta > (1 if y == -BASE else 0.48) * radius:
                        drop.add(k)
        except ValueError:
            pass
    return {k: p for k, p in found.items() if k not in drop}
