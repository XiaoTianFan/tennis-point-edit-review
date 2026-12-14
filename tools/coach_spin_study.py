"""Optional simulator audit of trajectory cues, never a real video classifier.

Supply an N-il Tennis 3D Synthetic V2 shard and its matching JSON, as for
coach_external.py (CC BY 4.0). Only fitted fixed views go into comparisons.
Thresholds were chosen on val-000000. See docs/coach-evaluation.md.
"""
import argparse
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
import json

import numpy as np

if __package__:
    from .coach_external import load_shard, examples, calibrate, reconstruct
else:
    from coach_external import load_shard, examples, calibrate, reconstruct
from coach_geometry import _arc


def trials(points, arrays):
    ai = vi = 0
    for point in points:
        for attempt in point['attempts']:
            events = attempt['events']
            hits = {e['shot_index']: e for e in events if e['kind'] == 'hit'}
            for view in attempt['views']:
                for row, data in examples(point['index'], ai, vi, view, arrays, events, point['split_code']):
                    if row['stroke'] in ('serve', 'slice', 'flat', 'topspin'):
                        e = hits[row['hit']]
                        row.update(label=e.get('serve_type', row['stroke']), attempt=ai,
                                   launch=3.6 * float(np.linalg.norm(e['velocity_after_m_s'])))
                        yield row, data
                vi += 1
            ai += 1


def evaluate(task):
    row, data = task
    if data is None:
        return row
    controls, size, shots, _ = data
    cal = calibrate(dict(marks=controls, confirmed=True, supports='singles'), *size)
    f = reconstruct(shots['fixed'], cal, 'singles')
    if f['reason']:
        return row
    path = np.asarray(f['path'])
    dt = path[-1, 0] - path[0, 0]
    start = path[0, 1:]
    end = path[-1, 1:3]
    distance = np.linalg.norm(end - start[:2])
    drag, g, bend = f['dragPerM'], f['initialEffectiveGravity'], f['lateralCurvature']
    vh = np.expm1(distance * drag) / drag / dt
    step = _arc(start, end, dt, [0, 1e-5], drag, g, bend)
    v = 3.6 * np.linalg.norm(step[1] - step[0]) / (dt * 1e-5)
    down = 1000 * (g - 9.81) / vh**2
    side = 1000 * abs(bend)
    selective = None
    if row['stroke'] == 'serve':
        velocity = 'flat' if v > 185 else 'kick' if v < 155 else 'slice'
        shape = 'kick' if down >= 3 else 'slice' if side >= 2.7 else 'flat'
        if down >= 5 and side >= 2:
            selective = 'kick'
        elif down < 1.5 and side >= 4:
            selective = 'slice'
        elif down < 1.5 and side < 1.5:
            selective = 'flat'
    else:
        velocity = 'flat' if v > 116 else 'slice' if v < 93 else 'topspin'
        shape = 'slice' if down < -1 else 'topspin' if down >= 6 else 'flat'
        if down < -4:
            selective = 'slice'
        elif down >= 8:
            selective = 'topspin'
    return dict(row, velocity=velocity, shape=shape, selective=selective, error=abs(v - row['launch']))


def compare(all_views):
    fits = [r for r in all_views if 'shape' in r]
    out = dict(eligible=len(all_views), fitted=len(fits),
               hits=len({(r['attempt'], r['hit']) for r in fits}))
    if not fits:
        return out
    out['absoluteLaunchErrorKph'] = np.percentile([r['error'] for r in fits], [50, 90]).tolist()
    points, index = np.unique([r['point'] for r in fits], return_inverse=True)
    out['points'] = len(points)
    draws = np.random.default_rng(984).integers(0, len(points), (4000, len(points)))

    def pool(values):
        return np.bincount(index, weights=values)[draws].sum(axis=1)

    for method in ('velocity', 'shape', 'selective'):
        correct = [r[method] == r['label'] for r in fits]
        issued = [r[method] is not None for r in fits]
        num, denom = pool(correct), pool(issued)
        ok = denom > 0
        groups = defaultdict(list)
        for r in fits:
            if r[method]:
                groups[r['attempt'], r['hit']].append(r[method])
        out[method] = dict(correct=sum(correct), issued=sum(issued),
                           pointBootstrap95=np.percentile(100*num[ok]/denom[ok], [2.5, 97.5]).tolist()
                           if ok.any() else None,
                           paired=sum(len(v) > 1 for v in groups.values()),
                           disagree=sum(len(set(v)) > 1 for v in groups.values()))
    return out


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('shard')
    cli.add_argument('--workers', type=int, default=1)
    args = cli.parse_args()
    with ProcessPoolExecutor(args.workers) as pool:
        rows = list(pool.map(evaluate, trials(*load_shard(args.shard)), chunksize=10))
    print(json.dumps({name: compare([r for r in rows if (r['stroke'] == 'serve') == serve])
                      for serve, name in [(True, 'serve'), (False, 'ground')]}, indent=2))
