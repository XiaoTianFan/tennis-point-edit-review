"""Seeded test of conservative chart cells, independent of event detection.

Fixed calibration controls. The camera generates all marks then disappears.
A simulated planted foot, contact pixel and landing pixel are the only
observations available. No fitted flight, line calls, or true reach used.
"""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import partial
import json
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/tennis-point-edit-review/scripts'))
from coach_geometry import BASE, HALF, SERVICE, calibrate, landmarks, project
from coach_zones import regions

if __package__:
    from .coach_benchmark import camera
else:
    from coach_benchmark import camera


def cell(x, y):
    # Mirrors the UI thresholds, also compared to it on generated samples.
    return (
        int(np.searchsorted([-HALF, -HALF / 3, HALF / 3, HALF], x, side='right')),
        int(np.searchsorted([-BASE, -9.14, -SERVICE, -3.2, 0, 3.2, SERVICE, 9.14, BASE], y, side='right')),
    )


def evaluate(bounds, xy, sign):
    if not bounds:
        return {}
    truth = cell(*(xy * sign))
    a, b = (cell(*(q * sign)) for q in np.array(bounds).T)
    fixed = {}
    for i, key in enumerate(('file', 'rank')):
        if a[i] == b[i]:
            fixed[key] = a[i] == truth[i]
    if a == b:
        fixed['cell'] = a == truth
    def halves(c):
        return (max(1, min(3, c[0])), int(np.searchsorted([3, 5, 7], c[1], side='right')))
    if halves(a) == halves(b):
        fixed['broad'] = halves(a) == halves(truth)
    return fixed


def trial(seed, stress=False, examples=False):
    rng = np.random.default_rng(seed)
    sign = 1 if seed % 2 else -1
    low = (seed >> 1) % 2
    noise = (1., 2., 4.)[(seed // 4) % 3]
    cam = camera((rng.uniform(-1.6, 1.6), rng.uniform(-26., -19.),
                  rng.uniform(1.7, 3.) if low else rng.uniform(4., 8.)))
    case = dict(low=low, sign=sign, noise=noise)
    controls = landmarks()
    uv = project(cam, list(controls.values())) + rng.normal(0, noise / 2., (len(controls), 2))
    inside = lambda u: bool(np.all((u > 0) & (u < (1920, 1080))))
    cal = calibrate(dict(confirmed=True, marks={
        k: p.tolist() for k, p in zip(controls, uv) if inside(p)
    }), 1920, 1080)

    foot = np.array([rng.uniform(-6, 6), -sign * rng.uniform(1.5, 15), 0])
    hit = foot + [rng.uniform(-1.55, 1.55), np.clip(rng.normal(.2, .62), -2, 2) * sign, rng.uniform(.2, 2)]
    target = np.array([rng.uniform(-5.3, 5.3), sign * rng.uniform(.3, 13.5), 0])
    if hit[1] * sign >= 0:
        return case
    obs = project(cam, [foot, hit, target]) + rng.normal(0, noise, (3, 2))
    pan = rng.uniform(-12, 12, 2)
    if stress:
        obs[2] += pan
    shot = dict(end='near' if sign == 1 else 'far', pixelError=noise)
    for k, p in zip(('feet', 'contactPx', 'bounce'), obs):
        if inside(p):
            shot[k] = [1., *p.tolist()] if k == 'bounce' else p.tolist()
    boxes = regions(shot, cal, cal, 'doubles')
    for name, q in zip(('feet', 'contact', 'bounce'), (foot, hit, target)):
        # Include cropped and declined cases in the coverage denominator.
        case[name] = evaluate(boxes.get(name), q[:2], sign)
    if examples:
        case.update(boxes=boxes, truth=[q[:2].tolist() for q in (foot, hit, target)])
    return case


def report(rows):
    result = {}
    for name in ('feet', 'contact', 'bounce'):
        counts = Counter()
        for row in rows:
            for what, correct in row.get(name, {}).items():
                counts[what] += 1
                if not correct:
                    counts[what + 'Wrong'] += 1
        result[name] = dict(sorted(counts.items()))
    return {'trials':len(rows), **result}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seed', type=int, required=True)
    parser.add_argument('--count', type=int, default=120)
    parser.add_argument('--workers', type=int, default=2)
    parser.add_argument('--pan', action='store_true')
    args = parser.parse_args()
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        cases = list(pool.map(partial(trial, stress=args.pan),
                              range(args.seed, args.seed + args.count), chunksize=48))
    print(json.dumps(dict(pooled=report(cases),
                          byEye={height:report([c for c in cases if bool(c['low']) == (height == 'low')])
                                 for height in ['low', 'high']},
                          byEnd={name:report([c for c in cases if c['sign'] == sign])
                                 for sign, name in [(1,'near'), (-1,'far')]}), indent=2))
