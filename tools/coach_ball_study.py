"""Test local between-seed ball suggestions on matching 59.94 fps video and COCO boxes.

No automatic download, training, published recordings or exported images.
Use only the four matching game stems described in docs/coach-evaluation.md.
"""

import argparse
import json
import sys
from collections import defaultdict
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
from scipy.interpolate import PchipInterpolator

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/tennis-point-edit-review/scripts"))
import coach_measure as measure


def examples(labels, stem, with_seeds=False, category=None):
    data = json.loads(Path(labels).read_text(encoding="utf-8"))
    boxes = defaultdict(list)
    for item in data["annotations"]:
        if category is not None and item["category_id"] != category:
            continue
        boxes[item["image_id"]].append(item)
    ball, negatives, shape, used = [], {}, set(), set()
    for item in data["images"]:
        filename, sep, suffix = Path(item["file_name"]).stem.rpartition("-")
        if not (sep and filename == stem and suffix.isdigit()):
            raise ValueError("COCO and game stems do not match")
        frame = int(suffix)
        if frame in used:
            raise ValueError("Check repeated frame")
        used.add(frame)
        shape.add((item["width"], item["height"]))
        a = boxes[item["id"]]
        if len(a) != 1:
            continue
        box = np.asarray(a[0]["bbox"], dtype=float)
        xy = box[:2] + 0.5 * box[2:]
        if a[0].get("empty"):
            negatives[frame] = (xy, xy, box[2:], "empty")
        else:
            ball.append((frame, xy, box[2:]))
    if len(shape) != 1:
        raise ValueError("Expected a single resolution")
    w, h = shape.pop()
    groups = []
    for entry in sorted(ball, key=lambda p: p[0]):
        n = entry[0]
        if not groups or n - groups[-1][0][0] > 18 or n - groups[-1][-1][0] > 6:
            groups.append([])
        groups[-1].append(entry)
    requests = {}
    blocks = 0
    moving = []
    for g in groups:
        if len(g) < 5:
            continue
        marks = [g[0], g[len(g) // 2], g[-1]]
        t, z, size = map(np.asarray, zip(*marks))
        if max(np.linalg.norm(np.diff(z, axis=0), axis=-1) / np.diff(t)) > 60 * h / 1080:
            continue
        blocks += 1
        guide = PchipInterpolator(t, z, axis=0)
        kind = "moving" if np.linalg.norm(z[0] - z[-1]) > size.mean() else "other"
        if kind == "moving" and with_seeds:
            moving.append(g)
        for frame, xy, side in g:
            if frame not in t:
                requests[frame] = (guide(frame), xy, side, kind)
    return (
        (w, h),
        dict(
            blocks=blocks,
            frames=len(used),
            boxes=len(data["annotations"]),
            single=len(ball),
            ambiguous=len(used) - len(ball) - len(negatives),
        ),
        moving if with_seeds else {**requests, **negatives},
    )


def evaluate(video, labels):
    (w, h), counts, requests = examples(labels, video.stem)
    if not requests:
        raise ValueError("No scored cases")
    rows = []
    baseline = measure.pale_centre

    def sample(frame, guide, display, neighbours=None, fn=baseline):
        # Compare the functions on identical even-grid source pixels.
        working = (guide + 0.5) / display[1] - 0.5
        p = measure._ball_patch(frame, working, 24, display, neighbours, detector=fn)
        return None if p is None else np.asarray(p["codedPx"])

    with av.open(str(video)) as src:
        v = src.streams.video[0]
        v.thread_count = 3
        if (v.width, v.height) != (w, h) or v.average_rate != Fraction(60000, 1001):
            raise ValueError("Expected the original dimensions and 60000/1001 fps")
        previous = current = None
        last = max(requests)
        for i, after in enumerate(src.decode(v)):
            n = i - 1
            if n in requests:
                if previous is None or round(current.pts * v.time_base * v.average_rate) != n:
                    raise ValueError("Check source timestamps")
                display = measure._display(dict(width=1920, height=1080), current)
                guide, truth, size, kind = requests[n]
                if display[0] != 0:
                    raise ValueError("Use unrotated game")
                options = {
                    "guide": guide,
                    "prior": sample(current, guide, display, fn=measure.centre),
                    "local": sample(current, guide, display),
                    "temporal": sample(current, guide, display, (previous, after)),
                }
                rows.append(
                    dict(
                        kind=kind,
                        within=bool(np.linalg.norm(truth - guide) <= 24),
                        threshold=max(3, 0.35 * np.linalg.norm(size)),
                        size=size,
                        results={
                            k: val - truth if val is not None else None for k, val in options.items()
                        },
                    )
                )
                if n == last:
                    break
            previous, current = current, after
    if len(rows) != len(requests):
        raise ValueError("Not every interval was decoded")
    return counts, rows


def score(rows, method):
    n = len(rows)
    candidates = [(r["results"][method], r) for r in rows if r["results"][method] is not None]
    made = len(candidates)
    err = [float(np.linalg.norm(xy)) for xy, _ in candidates]
    found = sum(int(e <= r["threshold"]) for e, (_, r) in zip(err, candidates))
    box = sum(int(np.all(np.abs(xy) <= r["size"] / 2)) for xy, r in candidates)
    return dict(
        correct=found,
        offered=made,
        inBox=box,
        precision=round(found / made, 4) if made else None,
        recall=round(found / n, 4),
        f1=round(2 * found / (n + made), 4),
        candidateErrorPx=np.round(np.percentile(err, [50, 90]), 2).tolist() if made else None,
    )


def summary(rows):
    out = {}
    for name in ("all", "moving", "empty"):
        sub = [r for r in rows if (r["kind"] != "empty" if name == "all" else r["kind"] == name)]
        if not sub:
            continue
        if name == "empty":
            out[name] = dict(
                total=len(sub),
                **{
                    k: dict(anyCandidate=s["offered"], inBox=s["inBox"], close=s["correct"])
                    for k in ("prior", "local", "temporal")
                    if (s := score(sub, k))
                },
            )
        else:
            out[name] = dict(
                total=len(sub),
                reachable=sum(r["within"] for r in sub),
                **{k: score(sub, k) for k in ("guide", "prior", "local", "temporal")},
            )
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument(
        "--game", action="append", required=True, nargs=2, type=Path, metavar=("VIDEO", "COCO")
    )
    games, pooled = [], []
    for video, labels in p.parse_args().game:
        counts, rows = evaluate(video, labels)
        pooled.extend(rows)
        games.append(dict(counts=counts, scores=summary(rows)))
    print(json.dumps(dict(games=games, pooled=summary(pooled)), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
