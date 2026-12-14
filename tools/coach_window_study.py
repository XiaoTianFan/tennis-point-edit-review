"""Independent tests for interval-only displays. See docs/coach-evaluation.md.

Test N-il Tennis 3D Synthetic V2 (.npz + matching checksum json) for
clearance and crossing, and seeded synthetic marks for impact height.
"""

import argparse
from concurrent.futures import ProcessPoolExecutor
from itertools import count, repeat
import json

import numpy as np

if __package__:
    from .coach_external import load_shard, jobs, calibrate, landmarks, reconstruct
    from .coach_benchmark import camera
else:
    from coach_external import load_shard, jobs, calibrate, landmarks, reconstruct
    from coach_benchmark import camera
from coach_geometry import project
from coach_zones import net_interval, impact_interval, regions


def net_trial(task, i):
    info, data = task
    out = dict(point=info['point'], near=info.get('near'), serve=info['stroke']=='serve')
    if not data:
        return out
    controls, size, shots, truth = data
    cal = calibrate(dict(marks=controls, confirmed=True, supports='singles'), *size)
    if not cal['camera']:
        return out
    jitter = np.random.default_rng(99000+i).uniform(-1, 1, 2)/info['fps']
    for variant in ('fixed', 'moving', 'clock', 'sparse'):
        s = dict(shots['moving' if variant == 'moving' else 'fixed'])
        if variant == 'clock':
            s.update(t=s['t']+jitter[0], timingError=1/info['fps'],
                     bounce=[s['bounce'][0]+jitter[1], *s['bounce'][1:]])
        if variant == 'sparse':
            s['track'] = s['track'][::2]
        boxes = regions(s, cal, cal, 'singles')
        test = net_interval(s, cal, 'singles', boxes)
        if test:
            lo, hi = test['margin']
            start, stop = test['window']
            inside = bool(lo <= truth['margin'] <= hi)
            between = bool(start <= truth['crossing']-s['t'] <= stop)
            out[variant] = [inside, hi-lo, between, stop-start]
            if variant == 'fixed':
                reason = reconstruct(s, cal, 'singles')['reason']
                if reason in ('span', 'unstable', 'samples'):
                    out['extra'] = out[variant]
    return out


def height_trial(seed, stress=False):
    rng = np.random.default_rng(seed)
    side = 1 if seed % 2 else -1
    low = bool(seed//2 % 2)
    noise = (1, 2, 4, 6)[(seed//4) % 4]
    eye = (rng.uniform(-2, 2), rng.uniform(-35, -18), rng.uniform(1.7, 3) if low else rng.uniform(3., 8))
    cam = camera(eye)
    controls = landmarks()
    marks = project(cam, list(controls.values()))+rng.normal(0, noise/2, (len(controls), 2))
    def visible(q):
        return bool(np.all((q > 0) & (q < (1920, 1080))))
    cal = calibrate(dict(confirmed=True, marks={
        k: q.tolist() for k, q in zip(controls, marks) if visible(q)
    }), 1920, 1080)
    foot = np.array([rng.uniform(-6, 6), -side*rng.uniform(4, 15.), 0])
    ball = foot + [rng.uniform(-1.55, 1.55), rng.normal(.15, .65)*side, rng.uniform(.25, 2.2)]
    if stress:
        ball[1] += side*1.5
    pixels = project(cam, [foot, ball])+rng.normal(0, noise, (2, 2))
    out = dict(low=low, near=side > 0)
    if visible(pixels) and cal['camera']:
        s = dict(end='near' if side > 0 else 'far', contactPx=pixels[1].tolist(),
                 feet=pixels[0].tolist(), pixelError=noise)
        boxes = regions(s, cal, cal, 'doubles')
        result = impact_interval(cal, 'doubles', s, boxes.get('feet'))
        if result:
            lo, hi = result
            out['height'] = [bool(lo <= ball[2] <= hi), hi-lo]
    return out


def summary(rows, key):
    selected = [r[key] for r in rows if key in r]
    out = dict(trials=len(rows), intervals=len(selected))
    if not selected:
        return out
    def widths(i):
        return np.round(np.percentile([v[i] for v in selected], [50, 90]), 4).tolist()
    out.update(covered=sum(v[0] for v in selected), width=widths(1))
    if key != 'height':
        out.update(timed=sum(v[2] for v in selected), seconds=widths(3),
                   points=len({r['point'] for r in rows if key in r}))
    return out


def report(rows, key):
    result = dict(all=summary(rows, key))
    for control in ('near', 'low' if key == 'height' else 'serve'):
        for side in (True, False):
            result[f'{control}={side}'] = summary([r for r in rows if r.get(control) == side], key)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--shard')
    group.add_argument('--seed', type=int)
    parser.add_argument('--count', type=int, default=1600)
    parser.add_argument('--workers', type=int, default=2)
    args = parser.parse_args()
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        if args.shard:
            tasks = jobs(*load_shard(args.shard))
            rows = list(pool.map(net_trial, tasks, count(), chunksize=12))
            result = {k: report(rows, k) for k in ('fixed', 'extra', 'clock', 'sparse', 'moving')}
        else:
            result = {}
            for stress in (False, True):
                trials = range(args.seed, args.seed+args.count)
                rows = list(pool.map(height_trial, trials, repeat(stress), chunksize=48))
                result['reach' if stress else 'ordinary'] = report(rows, 'height')
    print(json.dumps(result, indent=2))
