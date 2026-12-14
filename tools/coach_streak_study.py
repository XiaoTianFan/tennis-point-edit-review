"""Timing of a click near annotated positions, with no ball identification.

Use local copies of the games or trials described in docs/coach-evaluation.md.
No data acquisition, frame export or training. Counts are correlated sites.
"""
import argparse
from collections import defaultdict
from fractions import Fraction
import json
import math
from pathlib import Path

import av
import cv2 as cv
import numpy as np

from coach_ball_study import examples
from coach_streak import project_changes, RADIUS, PENALTY, THRESHOLDS

SIZE = 1280, 720


def baseline(frames):
    peak = np.zeros(SIZE[::-1], np.int16)
    index = np.zeros_like(peak, dtype=np.uint8)
    prev = None
    for i, frame in enumerate(frames):
        gray = cv.cvtColor(frame, cv.COLOR_RGB2GRAY).astype(np.int16)
        if prev is not None:
            change = gray - prev
            index[change > peak] = i
            np.maximum(peak, change, out=peak)
        prev = gray
    return index, peak


def click(event, point, threshold, median=False):
    index, peak = event
    x, y = point
    r = RADIUS
    area = np.s_[y-r:y+r+1, x-r:x+r+1]
    yy, xx = np.ogrid[-r:r+1, -r:r+1]
    d = xx ** 2 + yy ** 2
    sig = peak[area]
    merit = np.where((d <= r*r) & (sig >= threshold), sig / (1 + PENALTY*d), -1)
    if merit.max() >= 0:
        if median:
            votes = np.bincount(index[area].ravel(), weights=merit.clip(min=0).ravel())
            return int(np.searchsorted(np.cumsum(votes), votes.sum()*.5))
        return int(index[area].flat[np.argmax(merit)])


def sweep(rows, group, j, scale, first, frames):
    random = np.random.default_rng(11959+j)
    motion = project_changes(frames, [{'t': k*1001/60000} for k in range(len(frames))])
    modes = [('before', baseline(frames), 10), ('peak', motion, THRESHOLDS[0]),
             ('motion', motion, THRESHOLDS[0]),
             ('faint', motion, THRESHOLDS[1])]
    for t, xy, _ in group:
        a = xy*scale-.5
        th = random.random() * math.tau
        jitter = 3*np.sqrt(random.random())*np.array([math.cos(th), math.sin(th)])
        for kind, b in [('centre', a), ('jitter', a+jitter), ('side', a-[30, 0]), ('side', a+[30, 0])]:
            loc = b.round().astype(int)
            if np.any(loc < 6) or np.any(loc >= np.array(SIZE) - 6):
                if kind != 'side':
                    raise ValueError('Centre too close to edge')
                continue
            for key, event, threshold in modes:
                pick = click(event, loc, threshold, key in ('motion', 'faint'))
                rows[(kind, key)].append(None if pick is None else abs(first+pick-t))


def evaluate(video, labels, rows, margin=10):
    # Only these two trial clips use different stems in the matching
    # annotation files. First, middle and final image IDs were checked.
    trials = {'20260411_SW_ZY_R01': '20260411_SW_ZY_rally',
              '20260317_HL_ZY_R01': '20260317_HL_ZY_serve'}
    if video.stem in trials:
        (w, h), _, groups = examples(labels, trials[video.stem], with_seeds=True, category=3)
    else:
        (w, h), _, groups = examples(labels, video.stem, with_seeds=True)
    pending = defaultdict(list)
    windows = [[] for _ in groups]
    for j, group in enumerate(groups):
        for t in range(max(0, group[0][0]-margin), group[-1][0]+margin+1):
            pending[t].append(j)
    if not pending:
        raise ValueError('No moving runs of single marks')
    last = max(pending)
    with av.open(str(video)) as source:
        stream = source.streams.video[0]
        stream.thread_count = 3
        if ((stream.width, stream.height) != (w, h) or stream.average_rate != Fraction(60000, 1001)
                or w * 9 != h * 16 or not stream.frames):
            raise ValueError('Expected matching 16:9 video at 59.94 fps')
        for t, frame in enumerate(source.decode(stream)):
            if t > last:
                break
            if t not in pending:
                continue
            if round(frame.pts * stream.time_base * stream.average_rate) != t:
                raise ValueError('Check display index')
            rgb = frame.to_ndarray(format='rgb24', width=SIZE[0], height=SIZE[1])
            for j in pending[t]:
                group = groups[j]
                frames = windows[j]
                frames.append(rgb)
                if t == min(group[-1][0]+margin, stream.frames-1):
                    sweep(rows, group, j, SIZE[0]/w, t+1-len(frames), frames)
                    frames.clear()
    if any(windows) or len(rows[('centre', 'before')]) != sum(map(len, groups)):
        raise ValueError('Incomplete video')
    return len(groups)


def summary(rows):
    out = {}
    for (kind, key), errors in rows.items():
        ok = [v for v in errors if v is not None]
        rec = out.setdefault(kind, {})[key] = dict(n=len(errors), available=len(ok))
        if kind != 'side':
            rec.update(exact=ok.count(0), within1=sum(v <= 1 for v in ok),
                       p90=float(np.percentile(ok, 90)) if ok else None)
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--game', nargs=2, metavar=('VIDEO', 'COCO'), type=Path, required=True, action='append')
    p.add_argument('--long', action='store_true', help='Stress test with up to 179 frames per interval')
    args = p.parse_args()
    cv.setNumThreads(1)
    results, pooled = [], defaultdict(list)
    for video, labels in args.game:
        rows = defaultdict(list)
        count = evaluate(video, labels, rows, margin=80 if args.long else 10)
        results.append(dict(groups=count, **summary(rows)))
        for key, errors in rows.items():
            pooled[key].extend(errors)
    print(json.dumps(dict(games=results, pooled=summary(pooled)), indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
