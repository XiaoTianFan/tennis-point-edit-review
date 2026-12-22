"""Optional single-decode adapter for already-selected, local observations.

The caller owns decoding, detectors and review. Inputs are (source seconds,
frame) in presentation order, in the same orientation and resolution as the
reference. No model imports, media writes or automatic contact decisions.
"""
import math


def observations(frames, *, gray, correction, ball, players, player_interval, windows=None):
    """Share each decoded frame between camera, ball and optional pose passes.

    Optional half-open windows are in source seconds. The first frame of
    every interval is sampled afresh. A rejected camera sample breaks the
    chain. None means no observation, never a carried-forward position.
    """
    windows = tuple(windows) if windows is not None else None
    if (not math.isfinite(player_interval) or player_interval < 0
            or windows is not None and any(
                not math.isfinite(a) or not math.isfinite(b) or a >= b or i and a < windows[i-1][1]
                for i, (a, b) in enumerate(windows))):
        raise ValueError("Use ordered disjoint windows and a nonnegative pose interval")
    previous, last, index = -math.inf, -math.inf, 0
    for pts, frame in frames:
        if not math.isfinite(pts) or pts <= previous:
            raise ValueError("Expected strictly increasing source timestamps")
        previous = pts
        if windows is not None:
            while index < len(windows) and pts >= windows[index][1]:
                index += 1
                last = -math.inf
            if index == len(windows):
                return
            if pts < windows[index][0]:
                continue
        mono = gray(frame)
        motion = correction.estimate(mono) if correction is not None else None
        stable = motion is None or motion["referenceToFrame"] is not None
        item = dict(t=pts, correction=motion, ball=None, players=None)
        if not stable:
            last = -math.inf
        else:
            if ball is not None:
                item["ball"] = ball(frame, mono)
            if players is not None and pts-last >= player_interval-1e-8:
                item["players"] = players(frame)
                last = pts
        yield item


def refine_stance(times, prior, samples, *, fixed=(), radius=1.8):
    """Refine a floor-path estimate in metres for ONE player in ONE continuous view.

    Supply source seconds, a rough Nx2 path and sparse (index, xy, confidence)
    observations already associated visually with this player. Leave uncertain
    frames out. Keep reviewed plants at fixed indices exact. Returns estimates,
    never measurements. Don't bridge a camera rejection or a cut with this.
    """
    import numpy as np
    from scipy.sparse import diags
    from scipy.sparse.linalg import spsolve

    t, xy = np.asarray(times, float), np.asarray(prior, float)
    n = t.size
    if (n == 0 or t.shape != (n,) or xy.shape != (n, 2) or not np.isfinite(t).all()
            or not np.isfinite(xy).all() or (np.diff(t) <= 0).any()
            or not math.isfinite(radius) or radius <= 0):
        raise ValueError("Expected increasing timestamps, XY floor positions and positive radius")

    def index(i):
        if not isinstance(i, (int, np.integer)) or not 0 <= i < n:
            raise ValueError("Sample index outside the current view")
        return i

    locked = np.zeros(n, bool)
    for i in fixed:
        locked[index(i)] = True
    target, weight = xy.copy(), np.zeros(n)
    used = set()
    for i, position, confidence in samples:
        p = np.asarray(position, float)
        if (index(i) in used or p.shape != (2,) or not np.isfinite(p).all()
                or not 0 <= confidence <= 1):
            raise ValueError("Use one finite observation and confidence in [0,1] per sample")
        used.add(i)
        if not locked[i] and np.linalg.norm(p - xy[i]) <= radius:
            target[i], weight[i] = p, confidence**2
    ids = np.flatnonzero(weight)
    if not len(ids) or n < 3:
        return xy.copy()

    # Scale sparse samples by their local cadence. An isolated sighting
    # cannot outweigh the entire rough path across a long occlusion.
    steps = np.diff(t) * 30
    if len(ids) > 1:
        gaps = np.diff(t[ids]) * 30
        weight[ids] *= np.minimum(np.minimum(np.r_[gaps[0], gaps], np.r_[gaps, gaps[-1]]), 6)
    support = np.full(n, .025)
    if locked.any():
        plants = np.r_[-np.inf, t[locked], np.inf]
        right = np.searchsorted(plants, t)
        dt = np.minimum(plants[right]-t, t-plants[right-1])
        support += 3.5*np.exp(-(dt*30)**2/6)
    # Variable-step first and second differences. Eliminate fixed rows
    # from the displacement solve to avoid clipping a fitted path at plants.
    d = diags((-1/steps, 1/steps), (0, 1), shape=(n-1, n))
    mid = (steps[:-1]+steps[1:])*.5
    a = diags((-1/mid, 1/mid), (0, 1), shape=(n-2, n-1)) @ d
    smooth = 120*a.T@a + 1.37*d.T@d
    free = diags((~locked).astype(float))
    matrix = free @ (smooth + diags(weight+support)) @ free + diags(locked.astype(float))
    rhs = free @ (weight[:, None]*(target-xy) - smooth@xy)
    return xy + spsolve(matrix.tocsc(), rhs)


def stationary_candidates(rows, tolerance):
    """Suggest recurrent background locations for VISUAL review, never delete tracks.

    One row of registered foot pixels per sampled frame in the same court half.
    Include empty frames. A waiting receiver can also be stationary. Only flag
    clusters often seen alongside a separate candidate, then check the source.
    """
    import numpy as np

    if not math.isfinite(tolerance) or tolerance <= 0:
        raise ValueError("Use a positive stationary tolerance in reference pixels")
    frames = list(rows)
    # Cap memory and work even for longer fixed-camera clips.
    if len(frames) < 12:
        return []
    observations, ids = [], []
    for i in np.linspace(0, len(frames)-1, min(len(frames), 200), dtype=int):
        for sample in frames[i]:
            p = np.asarray(sample, float)
            if p.shape != (2,) or not np.isfinite(p).all():
                raise ValueError("Use registered XY pixels")
            observations.append(p)
            ids.append(i)
    if not ids:
        return []
    n = min(len(frames), 200)
    xy, frame = np.asarray(observations), np.asarray(ids)
    flags = []
    for p in xy:
        if any(np.linalg.norm(location-p) <= 2*tolerance for location in flags):
            continue
        distance2 = ((xy-p)**2).sum(axis=1)
        nearby = distance2 <= tolerance**2
        seen = np.unique(frame[nearby])
        if len(seen) < max(10, .6*n):
            continue
        other = np.unique(frame[distance2 >= (3*tolerance)**2])
        if np.intersect1d(seen, other).size >= .25*n:
            flags.append(np.median(xy[nearby], axis=0))
    return [p.tolist() for p in flags]


def pose_tiles(image, detail, *, size=640):
    """Optional single input for a local square pose detector on wide footage.

    detail is the visually checked far-player (x, y, width, height) region.
    Returns the image and a transform for a detector box centre in input
    pixels. Apply scale * pixels + offset to each detected joint. Tile names
    describe crops, never player identity. Mask overlap and truncated boxes
    during review. Skip this for dynamic-shape detectors if padding costs more.
    """
    import cv2 as cv
    import numpy as np

    if (image.ndim != 3 or image.shape[2] != 3 or image.dtype != np.uint8
            or type(size) is not int or not 128 <= size <= 2048
            or len(detail) != 4 or any(type(v) is not int for v in detail)):
        raise ValueError("Use a three-channel frame, square model size and integer detail rectangle")
    h, w = image.shape[:2]
    x, y, width, height = detail
    if min(x, y) < 0 or min(width, height) < 1 or x+width > w or y+height > h:
        raise ValueError("Choose a visible region in the current frame")
    pad, gap = max(2, size//80), max(3, round(.01875*size))
    full = round(h*size/w)
    room = size - full - pad*2 - gap
    ratio = min(room/height, size/width)
    rw, rh = round(width*ratio), round(height*ratio)
    if min(full, rw, rh) < 1 or ratio <= size/w:
        raise ValueError("No useful padding for a detail view. Use the normal detector")
    canvas = np.full((size, size, 3), 114, np.uint8)
    left, top = (size-rw)//2, pad+rh+gap
    canvas[pad:pad+rh, left:left+rw] = cv.resize(image[y:y+height, x:x+width], (rw, rh))
    canvas[top:top+full] = cv.resize(image, (size, full), interpolation=cv.INTER_AREA)

    def transform(u, v):
        if 0 <= u < size and top <= v < top+full:
            return 'full', np.array([w/size, h/full]), np.array([0., -top*h/full])
        if left <= u < left+rw and pad <= v < pad+rh:
            return 'detail', np.array([width/rw, height/rh]), np.array([x-left*width/rw, y-pad*height/rh])
        return None

    return canvas, transform
