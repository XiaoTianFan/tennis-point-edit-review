"""Optional independent synthetic audit, using an existing Tennis 3D Synthetic V2 shard.

Data by N-il, https://huggingface.co/datasets/N-il/tennis-3d-synthetic-v2
CC BY 4.0, https://creativecommons.org/licenses/by/4.0/. No downloads.
Use the matching published JSON sidecar. Only derived errors are written.
The 'fixed' experiment reprojects moving detections to the midpoint camera,
retaining their original availability and pixel errors. The 'moving' stress
test deliberately ignores camera motion. Neither is a detector benchmark.
"""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/tennis-point-edit-review/scripts'))
from coach_geometry import RADIUS, calibrate, ground, landmarks, reconstruct

if __package__:
    from .coach_benchmark import summary
else:
    from coach_benchmark import summary


def load_shard(path):
    path = Path(path)
    index = json.loads(path.with_suffix('.json').read_bytes())
    if (path.stat().st_size != index['size_bytes'] or
            hashlib.sha256(path.read_bytes()).hexdigest() != index['sha256']):
        raise ValueError('Shard does not match its published checksum')
    with np.load(path, allow_pickle=False) as payload:
        arrays = dict(payload)
    meta = json.loads(arrays.pop('meta').tobytes())
    if meta.get('schema_version') != 'tennis3d.dataset_v2/1.0' or len(meta['points']) != index['points']:
        raise ValueError('Unsupported shard format')
    return meta['points'], arrays


def camera(arrays, roi, xyz):
    """Use the publisher's world→camera extrinsics only for generating inputs."""
    r, t, k = (arrays[key][roi] for key in ('camera_R', 'camera_t', 'camera_intrinsics'))
    q = r @ np.atleast_2d(xyz).astype(float).T + t[..., None]
    return (np.swapaxes(q[..., :2, :] / q[..., 2:, :], -1, -2) *
            k[..., None, :2] + k[..., None, 2:])


def visible(p, size):
    return np.all((p >= 0) & (p <= size), axis=-1)


def speed(path):
    return float(3.6 * np.linalg.norm(np.diff(path[:, 1:], axis=0), axis=1).sum() /
                 (path[-1, 0] - path[0, 0]))


def examples(point, ai, vi, view, a, events, split):
    ii, jj = a['view_offset'][vi:vi+2]
    left, right = a['attempt_offset'][ai:ai+2]
    times = a['view_times_s'][ii:jj]
    fps = float(view['metadata']['fps'])
    size = np.asarray(view['image_size'])
    keys = landmarks('singles')
    # Rotate both horizontal axes for the opposite baseline. Preserve height.
    end_sign = view['metadata']['pose']['court_end']
    orientation = np.array([end_sign, end_sign, 1])
    marks = np.array(list(keys.values())) * orientation
    for hit, crossing, bounce in zip(events, events[1:], events[2:]):
        if (hit['kind'], crossing['kind'], bounce['kind']) != ('hit', 'net_crossing', 'bounce'):
            continue
        t, end = hit['time_s'], bounce['time_s']
        start, land = np.array(hit['xyz_m']), np.array(bounce['xyz_m'])
        # Rule 1 singles net support. Dataset clearance references ball centre.
        margin = crossing['clearance_m'] - RADIUS
        line = .914 + .156 * min(1, abs(crossing['xyz_m'][0]) / 5.029)
        if abs(crossing['xyz_m'][2] - line - RADIUS - margin) > .001:
            raise ValueError('Unexpected net definition')
        row = dict(point=point, view=vi, hit=hit['shot_index'], family=view['camera_family'],
                   fps=fps, stroke=hit['shot_type'])
        frames = ii + np.flatnonzero((times >= t) & (times <= end))
        if len(frames) < 8 or times[0] > t + 1/fps or times[-1] < end - 1/fps:
            yield dict(row, status='coverage'), None
            continue
        first, mid, last = frames[0], frames[len(frames)//2], frames[-1]
        rng = np.random.default_rng([split, ai, vi, hit['shot_index']])
        ref = camera(a, mid, marks)
        # One simulated manual calibration shared by the two conditions.
        observed = ref + rng.normal(0, 1, ref.shape)
        ok = visible(observed, size)
        if np.any(ok):
            disp = np.linalg.norm(camera(a, frames, marks[ok]) - ref[ok], axis=2)
            row['motionPx'] = float(np.max(np.median(disp, axis=1)))
        # Feet are a deliberately imperfect depth cue. No height, speed, spin
        # or contact coordinates from the generator enter the flight solver.
        foot = [start[0] + rng.choice([-1, 1])*.85, start[1] + rng.normal(0, .7), 0]
        target = [*land[:2], 0]
        row['near'] = bool(start[1] * end_sign < 0)
        if not np.all(ok[-6:][1::2]):
            yield dict(row, status='post'), None
            continue
        noise = rng.normal(0, 1.5, (2, 2))
        pixels = np.vstack((camera(a, first, foot), camera(a, last, target))) + noise
        fixed = camera(a, mid, [foot, target]) + noise
        if not np.all(visible(np.vstack((pixels, fixed)), size)):
            yield dict(row, status='endpoint'), None
            continue
        selected = frames[a['view_observed'][frames] & (a['view_times_s'][frames] > t) &
                          (a['view_times_s'][frames] < end - .5/fps)]
        uv = a['view_observed_uv'][selected].astype(float)
        corrected = (camera(a, mid, a['view_xyz_m'][selected]) +
                     (uv - a['view_clean_uv'][selected]))
        included = visible(uv, size) & visible(corrected, size)
        if included.sum() < 8:
            yield dict(row, status='observations'), None
            continue
        sample_t = a['view_times_s'][selected][included]
        src_t = a['attempt_times_s'][left:right]
        mask = (src_t > t) & (src_t < end)
        path = np.vstack(([t, *start], np.column_stack((src_t[mask], a['attempt_xyz_m'][left:right][mask])),
                          [end, *land]))
        expected = dict(margin=margin, crossing=crossing['time_s'], start=start * orientation,
                        land=land * orientation, speed=speed(path))
        controls = {k: xy.tolist() for k, xy, found in zip(keys, observed, ok) if found}
        shots = {}
        for name, dots, endpoints in [('fixed', corrected, fixed), ('moving', uv, pixels)]:
            shots[name] = dict(track=np.column_stack((sample_t, dots[included])).tolist(),
                               feet=endpoints[0].tolist(), bounce=[end, *endpoints[1].tolist()],
                               timingError=.4/fps, pixelError=2., t=t,
                               end='near' if row['near'] else 'far')
        yield row, (controls, size, shots, expected)


def evaluate(task):
    row, data = task
    if data is None:
        return [dict(row, condition=name) for name in ('fixed', 'moving')]
    controls, size, shots, expected = data
    cal = calibrate(dict(marks=controls, confirmed=True, supports='singles'), *size)
    rows = []
    for condition, shot in shots.items():
        fit = reconstruct(shot, cal, 'singles')
        result = dict(row, condition=condition, status=fit['reason'] or 'fit')
        if not fit['reason']:
            start = expected['start']
            result.update(clearanceError=fit['clearance'] - expected['margin'],
                          crossingErrorMs=1000 * (fit['crossing'] - expected['crossing']),
                          flightMeanErrorKph=speed(np.array(fit['path'])) - expected['speed'],
                          contactError=fit['contact'][2] - start[2],
                          positionError=float(np.linalg.norm(fit['contact'][:2]-start[:2])),
                          landingError=float(np.linalg.norm(ground(cal['H'], shot['bounce'][1:]) -
                                                            expected['land'][:2])),
                          coversMargin=bool(fit['marginRange'][0] <= expected['margin'] <= fit['marginRange'][1]),
                          coversHeight=bool(fit['heightRange'][0] <= start[2] <= fit['heightRange'][1]))
        rows.append(result)
    return rows


def jobs(points, arrays):
    ai = vi = 0
    for p in points:
        for attempt in p['attempts']:
            for view in attempt['views']:
                yield from examples(p['index'], ai, vi, view, arrays, attempt['events'], p['split_code'])
                vi += 1
            ai += 1


def report(rows):
    result = {}
    for mode in ('fixed', 'moving'):
        group = [r for r in rows if r['condition'] == mode]
        fitted = [r for r in group if r['status'] == 'fit']
        result[mode] = dict(
            all=summary(group), fittedPoints=len({r['point'] for r in fitted}),
            fittedFlights=len({(r['view']//2, r['hit']) for r in fitted}),
            fittedViews=dict(Counter(r['family'] for r in fitted)),
            byMotionPx={f'{lo}-{hi}': summary([r for r in group if lo <= r.get('motionPx', -1) < hi])
                        for lo, hi in ((0, 2), (2, 5), (5, 10), (10, float('inf')))},
            byShot={typ: summary([r for r in group if (r['stroke'] == 'serve') == (typ == 'serve')])
                    for typ in ('serve', 'other')})
    paired = [pair for pair in zip(rows[::2], rows[1::2]) if all(r['status'] == 'fit' for r in pair)]
    result['bothAccepted'] = {mode: summary([pair[i] for pair in paired])
                              for i, mode in enumerate(('fixed', 'moving'))}
    return result


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('shard', type=Path)
    cli.add_argument('output', type=Path)
    cli.add_argument('--workers', type=int, default=1)
    cli.add_argument('--points', type=int)
    args = cli.parse_args()
    points, arrays = load_shard(args.shard)
    rows = []
    with args.output.open('x') as out, ProcessPoolExecutor(max_workers=args.workers) as pool:
        for group in pool.map(evaluate, jobs(points[:args.points], arrays), chunksize=12):
            for row in group:
                rows.append(row)
                print(json.dumps(row), file=out, flush=True)
    print(json.dumps(report(rows), indent=2))
