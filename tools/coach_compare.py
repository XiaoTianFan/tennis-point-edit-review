"""Score frozen event lists, one clip and one class per row, on the same clock.

Each row in the JSON list needs a reference array and passes mapping pass name
to an ordered array of seconds. [] means no detections. Omit unattempted passes.
Never pool all peaks as ground truth. Limit each row to one continuous rally.
"""
import argparse
import json
import math
import statistics
from collections import defaultdict
from pathlib import Path


def clock(values):
    if (not isinstance(values, list) or len(values) > 1000 or
            any(type(t) not in (int, float) or not math.isfinite(t) or t < 0 for t in values)
            or sorted(values) != values):
        raise ValueError('Supply at most 1000 ordered nonnegative finite times per rally')
    return values


def align(reference, detections, tolerance):
    """Maximise ordered one-to-one matches, then minimise total absolute delay."""
    if not math.isfinite(tolerance) or tolerance < 0:
        raise ValueError('Invalid tolerance')
    n, m = len(clock(reference)), len(clock(detections))
    previous = [(0, 0.)] * (m + 1)
    directions = [bytearray(m + 1) for _ in range(n+1)]
    for i, true in enumerate(reference, 1):
        current = [(0, 0.)]
        for j, t in enumerate(detections, 1):
            diff = abs(true - t)
            best, direction = (previous[j], 1) if previous[j] >= current[-1] else (current[-1], 2)
            if diff <= tolerance + 1e-10:
                count, score = previous[j-1]
                if (count+1, score-diff) > best:
                    best, direction = (count+1, score-diff), 3
            current.append(best)
            directions[i][j] = direction
        previous = current
    i, j, pairs = n, m, []
    while i and j:
        step = directions[i][j]
        if step == 3:
            pairs.append((i-1, j-1))
        i -= step != 2
        j -= step != 1
    return pairs[::-1]


def ratio(a, b):
    return round(a / b, 5) if b else None


def score(rows, tolerance):
    counts = defaultdict(list)
    for row in rows:
        for key, proposed in row['passes'].items():
            ref = row['reference']
            pairs = align(ref, proposed, tolerance)
            hit = set(j for i,j in pairs)
            duplicate = sum(j not in hit and any(abs(t-r)<=tolerance+1e-10 for r in ref)
                            for j,t in enumerate(proposed))
            counts[key].append((len(ref), len(proposed), duplicate,
                                [proposed[j]-ref[i] for i,j in pairs]))
    report = {}
    for key, results in counts.items():
        n = sum(r[0] for r in results)
        m = sum(r[1] for r in results)
        extra = sum(r[2] for r in results)
        diffs = [t for r in results for t in r[3]]
        k = len(diffs)
        abs_ms = [abs(t)*1000 for t in diffs]
        report[key] = dict(rallies=len(results), reference=n, proposals=m,
                           matches=k, misses=n-k, unmatched=m-k, duplicatesWithinTolerance=extra,
                           precision=ratio(k,m), recall=ratio(k,n),
                           matchedMedianAbsMs=round(statistics.median(abs_ms),2) if k else None,
                           matchedMaxAbsMs=round(max(abs_ms),2) if k else None)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('--tolerances', nargs='+', type=float, default=[.1,.25,.5])
    args = parser.parse_args()
    rows = json.loads(args.input.read_text())
    print(json.dumps({str(t): score(rows, t) for t in args.tolerances}, indent=2))


if __name__ == '__main__':
    main()
