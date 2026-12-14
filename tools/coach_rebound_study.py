"""Post-bounce audit on a user-supplied Tennis 3D Synthetic V2 shard.

Source by N-il https://huggingface.co/datasets/N-il/tennis-3d-synthetic-v2
CC BY 4.0 https://creativecommons.org/licenses/by/4.0/. Derived errors only.
The scene generator supplies event links. It also supplies XYZ for creating
noisy test inputs and scoring, never as arguments to the reconstruction.
"""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path

import numpy as np

if __package__:
    from .coach_external import camera, load_shard, visible
else:
    from coach_external import camera, load_shard, visible
from coach_geometry import calibrate, landmarks, rebound_fit


def examples(p, ai, vi, view, a, events):
    ii, jj = a['view_offset'][vi : vi + 2]
    left, right = a['attempt_offset'][ai : ai + 2]
    frames = a['view_times_s'][ii:jj]
    times = a['attempt_times_s'][left:right]
    fps = float(view['metadata']['fps'])
    size = np.asarray(view['image_size'])
    keys = landmarks('singles')
    side = view['metadata']['pose']['court_end']
    marks = np.array(list(keys.values())) * [side, side, 1]
    for bounce, hit in zip(events, events[1:]):
        if (bounce['kind'], hit['kind']) != ('bounce', 'hit'):
            continue
        t, end = bounce['time_s'], hit['time_s']
        xyz, land = np.array(hit['xyz_m']), np.array(bounce['xyz_m'])
        rising = hit['velocity_before_m_s'][2] >= 0
        row = dict(
            point=p['index'],
            attempt=ai,
            view=vi,
            shot=hit['shot_index'],
            fps=fps,
            near=bool(xyz[1] * side < 0),
            rising=bool(rising),
        )
        mask = (times > t) & (times < end)
        track = a['attempt_xyz_m'][left:right][mask]
        sample = ii + np.flatnonzero((frames >= t) & (frames <= end))
        if (
            len(sample) < 7
            or len(track) < 2
            or not len(frames)
            or frames[0] > t + 1 / fps
            or frames[-1] < end - 1 / fps
        ):
            yield dict(row, status='coverage'), None
            continue
        peak = np.argmax(track[:, 2])
        target = times[mask][peak], track[peak, 2]
        first, mid, last = sample[0], sample[len(sample) // 2], sample[-1]
        rng = np.random.default_rng([p['split_code'], ai, vi, hit['shot_index'], 391])
        refs = camera(a, mid, marks)
        observed = refs + rng.normal(0, 1, refs.shape)
        ok = visible(observed, size)
        if not np.all(ok[-6:][1::2]):
            yield dict(row, status='post'), None
            continue
        foot = [xyz[0] + rng.choice([-1, 1]) * 0.85, xyz[1] + rng.normal(0, 0.7), 0]
        pts = np.array([[*land[:2], 0], foot, xyz])
        noise = rng.normal(0, 1.5, (3, 2))
        pixels = np.vstack((camera(a, first, pts[0]), camera(a, last, pts[1:]))) + noise
        fixed = camera(a, mid, pts) + noise
        if not np.all(visible(np.vstack((pixels, fixed)), size)):
            yield dict(row, status='endpoint'), None
            continue
        # Sub-frame uncertainty at both ends. Take the same observed moments
        # in all three conditions and keep the supplier's detection mistakes.
        dt = 0.4 / fps
        offsets = rng.uniform(-dt, dt, 2)
        tt = a['view_times_s'][sample]
        keep = (tt > t + dt + max(0, offsets[0])) & (tt < end - dt + min(0, offsets[1]))
        indices = sample[a['view_observed'][sample] & keep]
        uv = a['view_observed_uv'][indices].astype(float)
        corrected = camera(a, mid, a['view_xyz_m'][indices]) + (uv - a['view_clean_uv'][indices])
        kept = visible(uv, size) & visible(corrected, size)
        if kept.sum() < 7:
            yield dict(row, status='observations'), None
            continue
        actual = a['view_times_s'][indices[kept]]
        controls = {k: xy.tolist() for k, xy, include in zip(keys, observed, ok) if include}
        row['duration'] = end - t
        options = {}
        for name, dots, ends, shifts in [
            ('fixed', corrected, fixed, [0, 0]),
            ('clock', corrected, fixed, offsets),
            ('moving', uv, pixels, [0, 0]),
        ]:
            common = dict(
                clock='source',
                clockEvidence='Synthetic',
                pixelError=2.0,
                timingError=dt,
                viewId='sample',
                status='reviewed',
            )
            shot = dict(
                common,
                result='in',
                afterBounce=np.column_stack((actual, dots[kept])).tolist(),
                bounce=[t + shifts[0], *ends[0].tolist()],
            )
            reply = dict(
                common,
                t=end + shifts[1],
                contactPx=ends[2].tolist(),
                feet=ends[1].tolist(),
                end='near' if row['near'] else 'far',
            )
            top = actual[dots[kept, 1].argmin()]
            pixel_peak = not (top - actual[0] < 0.05 or actual[-1] - top < 0.05)
            options[name] = shot, reply, bool(pixel_peak), top
        # Shift the stance a further 0.45 m behind the original foot.
        # Separately thin the fixed-view trace to at most eight samples.
        shot, reply, peak_flag, hi = options['fixed']
        support = (
            camera(a, mid, np.array(foot) + [0, -0.45 * side if row['near'] else 0.45 * side, 0])
            + noise[1]
        )
        if visible(support, size)[0]:
            options['reach'] = shot, dict(reply, feet=support[0].tolist()), peak_flag, hi
        indices = np.unique(np.linspace(0, len(actual) - 1, 8).round().astype(int))
        reduced = [shot['afterBounce'][i] for i in indices]
        top = min(reduced, key=lambda d: d[2])[0]
        flag = top - actual[0] >= 0.05 and actual[-1] - top >= 0.05
        options['sparse'] = dict(shot, afterBounce=reduced), reply, bool(flag), top
        yield row, (dict(supports='singles', marks=controls, confirmed=True), size, options, target)


def jobs(points, arrays):
    ai = vi = 0
    for p in points:
        for attempt in p['attempts']:
            for view in attempt['views']:
                yield from examples(p, ai, vi, view, arrays, attempt['events'])
                vi += 1
            ai += 1


def evaluate(task):
    row, args = task
    if args is None:
        return row
    view, size, options, (t, z) = args
    cal = calibrate(view, *size)
    if cal['status'] != 'spatial':
        return dict(row, status='camera')
    for key, (shot, reply, pixel_peak, highest) in options.items():
        result = rebound_fit(shot, reply, cal, 'singles')
        r = row[key] = dict(
            status=result.get('stage') or result['reason'],
            pixelPeak=pixel_peak,
            pixelTimeError=abs(float(highest - t)),
        )
        if r['status'] == 'apex':
            low, high = result['heightRange']
            r.update(
                heightError=abs(float(result['m'] - z)),
                timeError=abs(float(result['t'] - t)),
                captured=bool(low <= z <= high),
            )
    if 'reach' not in row:
        row['reach'] = dict(status='endpoint')
    return row


def sensitivity(rows, draws=2000):
    """Resample entire points, keeping both views and all their returns together."""
    if not rows:
        return None
    rng = np.random.default_rng(407)
    points, group = np.unique([r['point'] for r in rows], return_inverse=True)
    index = np.flatnonzero([r.get('fixed', {}).get('status') == 'apex' and not r['rising'] for r in rows])
    errors = np.array([rows[i]['fixed']['heightError'] for i in index])
    if not len(errors):
        return None
    trials = []
    for _ in range(draws):
        weights = np.bincount(rng.integers(len(points), size=len(points)), minlength=len(points))
        sample = np.repeat(errors, weights[group[index]])
        if len(sample):
            trials.append(np.quantile(sample, [.5,.9]))
    bounds = np.quantile(trials, [.025,.975], axis=0).T.round(5)
    return dict(allPoints=len(points), contributingPoints=len(set(group[index])),
                draws=len(trials), median=bounds[0].tolist(), p90=bounds[1].tolist())


def report(rows):
    def subset(name, items):
        status = Counter(r.get('status') or r[name]['status'] for r in items)
        peaks = [r for r in items if r.get(name, {}).get('status') == 'apex']
        rising = [r for r in items if r.get(name, {}).get('status') == 'rising']
        simple = [r for r in items if r.get(name, {}).get('pixelPeak')]
        height = [r[name]['heightError'] for r in peaks if not r['rising']]
        time = [r[name]['timeError'] for r in peaks if not r['rising']]
        pixel = [r[name]['pixelTimeError'] for r in simple if not r['rising']]

        def event(r):
            return r['attempt'], r['shot']

        def errors(deltas):
            return np.quantile(deltas, [0.5, 0.9, 0.99]).round(5).tolist() if deltas else None

        return dict(
            n=len(items),
            events=len(set(map(event, items))),
            status=status,
            truePeaks=sum(not r['rising'] for r in items),
            peakOK=len(height),
            peakEvents=len(set(map(event, peaks))),
            issuedEvents=len(set(map(event, peaks + rising))),
            risingEvents=len(set(map(event, rising))),
            risingOK=sum(r['rising'] for r in rising),
            height=errors(height),
            time=errors(time),
            captured=sum(r[name]['captured'] for r in peaks if not r['rising']),
            pixelCount=len(simple),
            pixelOK=len(pixel),
            pixelTime=errors(pixel),
        )

    return {
        n: {
            s: subset(n, [r for r in rows if near is None or near == r['near']])
            for s, near in [('all', None), ('far', False), ('near', True)]
        }
        for n in ('fixed', 'moving', 'clock', 'reach', 'sparse')
    }


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('shard', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--workers', type=int, default=3)
    args = parser.parse_args()
    points, arrays = load_shard(args.shard)
    rows = []
    with args.output.open('x') as f, ProcessPoolExecutor(max_workers=args.workers) as pool:
        for row in pool.map(evaluate, jobs(points, arrays), chunksize=6):
            rows.append(row)
            print(json.dumps(row, allow_nan=False), file=f)
    print(json.dumps(dict(report(rows), fixedHeightBootstrap=sensitivity(rows)), indent=2))
