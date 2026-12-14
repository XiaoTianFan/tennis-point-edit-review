"""Generate independently projected diagrams for testing line suggestions."""

import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2 as cv
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "skills/tennis-point-edit-review/scripts")]
from coach_geometry import BASE, CV_KEYS, HALF, SERVICE, _homography, landmarks, project
from coach_lines import crossings

from tools.coach_benchmark import camera

cv.setNumThreads(1)
WORLD = landmarks()
CORNERS = ["nearL", "farL", "nearR", "farR"]


def scene(seed, size=(1280, 720)):
    rng = np.random.default_rng(seed)
    w, h = size
    for _ in range(100):
        eye = [rng.uniform(-5, 5), rng.uniform(-34, -22), rng.uniform(2.5, 9)]
        matrix = camera(eye, w, h)
        truth = {k: project(matrix, WORLD[k])[0] for k in CV_KEYS}
        if all(8 <= truth[k][0] < w - 8 and 8 <= truth[k][1] < h - 8 for k in CORNERS):
            break
    else:
        raise ValueError("No visible court")
    truth = {k: p for k, p in truth.items() if 5 <= p[0] < w - 5 and 5 <= p[1] < h - 5}
    outside = int(rng.uniform(58, 182))
    floor = int(rng.uniform(59, 157))
    white = int(rng.uniform(206, 255))
    bg = np.full((h, w), outside, np.uint8)

    def shape(x, y, width, depth, ink):
        pts = np.array(
            [[x + i * width / 2, y + j * depth / 2, 0] for i, j in [(-1, -1), (1, -1), (1, 1), (-1, 1)]]
        )
        pixels = np.rint(project(matrix, pts) * 256).astype(np.int32)
        cv.fillConvexPoly(bg, pixels, ink, lineType=cv.LINE_AA, shift=8)

    shape(0, 0, 10.97, 23.77, floor)
    for x in [-5.485, -HALF, HALF, 5.485]:
        shape(x, 0, 0.05, 2 * BASE, white)
    for side in [-1, 1]:
        shape(0, side * BASE, 10.97, rng.uniform(0.05, 0.10), white)
        shape(0, side * SERVICE, 2 * HALF, 0.05, white)
    shape(0, 0, 0.05, 2 * SERVICE, white)
    for x in np.linspace(-6.4, 6.4, 129):
        low, high = project(matrix, [[x, 0, 0], [x, 0, 0.914 + 0.156 * (x / 6.4) ** 2]])
        cv.line(bg, np.rint(low).astype(int), np.rint(high).astype(int), floor // 2, 1, cv.LINE_AA)
    band = project(matrix, [[x, 0, 0.914 + 0.156 * (x / 6.4) ** 2] for x in np.linspace(-6.4, 6.4, 81)])
    cv.polylines(bg, [np.rint(band).astype(np.int32)], False, white, max(2, round(w / 340)), cv.LINE_AA)
    blocked = None
    if seed % 2:
        blocked = rng.choice(["farL", "farR", "nearSR", "nearSL", "farT"])
        x, y = np.rint(truth[blocked]).astype(int)
        cv.rectangle(bg, (x - w // 40, y - h // 12), (x + w // 40, y + h // 30), floor // 2, -1)
    bg = cv.GaussianBlur(bg, (5, 5), rng.uniform(0.3, 1.1))
    noise = rng.uniform(0, 9)
    img = np.clip(bg + rng.normal(0, noise, (h, w)), 0, 255).astype(np.uint8)
    return truth, img, blocked, eye


def trial(truth, img, blocked, seed, jitter):
    scale = np.hypot(*img.shape) / np.hypot(1920, 1080)
    rng = np.random.default_rng(seed)
    noise = rng.uniform(-abs(jitter), abs(jitter), (4 if jitter > 0 else 1, 2)) * scale
    guess = np.array([truth[k] for k in CORNERS]) + noise
    if np.any(guess < 0) or np.any(guess > img.shape[::-1]):
        return []
    try:
        h = _homography(np.array([WORLD[k][:2] for k in CORNERS]), guess)
    except ValueError:
        return []
    found = crossings(img, h)
    rows = []
    for k in sorted(set(truth) | found.keys()):
        initial = after = None
        if k in truth:
            initial = np.linalg.norm(project(h, WORLD[k][:2])[0] - truth[k]) / scale
            if k in found:
                after = np.linalg.norm(found[k]["xy"] - truth[k]) / scale
        category = (
            "off" if k not in truth else "covered" if k == blocked else "seed" if k in CORNERS else "new"
        )
        rows.append((category, k, initial, after))
    return rows


def summary(trials):
    n = len(trials)
    result = {
        "attempts": n,
        "valid": sum(bool(t) for t in trials),
        "off": sum(c == "off" for t in trials for c, *_ in t),
    }
    for group in ("new", "seed", "covered"):
        rows = [(i, a) for t in trials for c, k, i, a in t if c == group]
        subset = np.array([(i, a) for i, a in rows if a is not None])
        stats = result[group] = {"possible": len(rows), "found": len(subset)}
        if len(subset):
            stats.update(
                pixelError=np.quantile(subset, [0.5, 0.9], axis=0).round(2).tolist(),
                gross=int(sum(subset[:, 1] > 10)),
                improved=int(sum(subset[:, 1] < subset[:, 0])),
            )
    return result


def compare(seed):
    truth, img, blocked, _ = scene(seed)
    return {
        k: trial(truth, img, blocked, seed + 88000, jitter)
        for k, jitter in [("rough", 10), ("large", 20), ("common", -10)]
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=int, default=10000)
    parser.add_argument("--count", type=int, default=1000)
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    with ProcessPoolExecutor(args.workers) as pool:
        cases = list(pool.map(compare, range(args.start, args.start + args.count), chunksize=5))
    print(json.dumps({k: summary([case[k] for case in cases]) for k in cases[0]}, indent=2))
