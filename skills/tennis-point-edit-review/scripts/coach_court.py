"""Independent end-court proposals and small camera corrections for local review.

The initial search never reads the manual controls. Nothing in this module
confirms a view. Points, masks and camera motion stay in displayed source pixels.
"""
from itertools import combinations

import numpy as np

from coach_geometry import BASE, HALF, SERVICE, CV_KEYS, calibrate, landmarks, project
from coach_lines import _centres, _pixels

ALLEY = 5.485
STRIPES = [((-HALF, y), (HALF, y)) for y in (-BASE, -SERVICE, SERVICE, BASE)]
STRIPES += [((x, -BASE), (x, BASE)) for x in (-HALF, HALF, -ALLEY, ALLEY)]
STRIPES += [((0, -SERVICE), (0, SERVICE))]


def _cv():
    try:
        import cv2
    except ImportError as exc:
        raise ValueError("Automatic court checks require optional opencv-python-headless") from exc
    return cv2


def _lines(gray):
    """Keep distinct long segments that run along a light stripe."""
    cv = _cv()
    height, width = gray.shape
    segments = cv.createLineSegmentDetector().detect(gray)[0]
    if segments is None:
        return [], []
    segments = segments.reshape((-1, 2, 2))
    length = np.linalg.norm(segments[:, 0] - segments[:, 1], axis=1)
    rows, sides = [], []
    for i in np.argsort(-length)[:160]:
        if length[i] < width * .043:
            break
        a, b = segments[i]
        direction = (b - a) / length[i]
        n = np.array([-direction[1], direction[0]])
        horizontal = abs(n[0]) < .21
        if horizontal and length[i] < .064 * width:
            continue
        profiles = _pixels(gray, np.linspace(a, b, 19)[:, None] + np.arange(-9, 10)[:, None] * n)
        peaks = profiles[:, 5:-5]
        strength = peaks - np.maximum(profiles[:, :-10], profiles[:, 10:])
        score = np.nan_to_num(strength).mean(axis=0)
        if score.max() < (3 if horizontal else 11):
            continue
        c = -n @ a - (score.argmax() - 4)
        target = rows if horizontal else sides
        if len(target) >= 13 or any(abs(p[:2] @ n) > .9996 and abs(a @ p[:2] + p[2]) < 6
                                    for p in target):
            continue
        target.append(np.r_[n, c])
    return rows, sides


def _models(gray):
    """Hypothesize a regulation court from two baselines and a pair of sidelines."""
    cv = _cv()
    height, width = gray.shape
    rows, sides = _lines(gray)
    sides = np.array(sides)
    if len(sides) < 2:
        return
    for line, other in combinations(rows, 2):
        # Reject implausible baselines before intersecting with the sidelines.
        mid = [-(row[2] + width / 2 * row[0]) / row[1] for row in (line, other)]
        if abs(mid[0] - mid[1]) < height * .15 or abs(line[:2] @ other[:2]) < .979:
            continue
        near, far = (line, other) if mid[0] > mid[1] else (other, line)
        def hits(row):
            q = np.cross(sides, row)
            return q[:, :2] / np.where(abs(q[:, 2:]) > .05, q[:, 2:], np.nan)
        bottom, top = hits(near), hits(far)
        for i, j in combinations(range(len(sides)), 2):
            if top[i, 0] > top[j, 0]:
                i, j = j, i
            lo, hi = bottom[j, 0] - bottom[i, 0], top[j, 0] - top[i, 0]
            if not (.26 * width < lo < 1.9 * width and .112 * width < hi < 1.07 * lo):
                continue
            quad = np.float32([bottom[i], bottom[j], top[i], top[j]])
            if (not np.isfinite(quad).all() or quad[:, 1].min() < 0 or quad[:, 1].max() >= height
                    or quad[2, 0] < 0 or quad[3, 0] >= width):
                continue
            for half in (HALF, ALLEY):
                xy = np.float32([[-half, -BASE], [half, -BASE], [-half, BASE], [half, BASE]])
                h = cv.getPerspectiveTransform(xy, quad)
                if abs(h[2, 0])*ALLEY + abs(h[2, 1])*BASE < .91:
                    yield h


def _sample(n):
    t = np.linspace(.025, .975, n)[:, None]
    return np.stack([a + (np.array(b) - a) * t for a, b in STRIPES])


def _shortlist(gray):
    # Check for paint along the *other* lines. This also disambiguates the
    # singles and doubles sidelines and the net tape vs the far baseline.
    cv = _cv()
    ridge = cv.morphologyEx(gray, cv.MORPH_TOPHAT, np.ones((13, 13), np.uint8))
    dist = cv.distanceTransform(np.uint8(ridge < 19), cv.DIST_L2, 3)
    points = _sample(37).reshape(-1, 2)
    winners = []
    for h in _models(gray):
        x, y = np.rint(project(h, points)).astype(int).T
        good = (x > 1) & (y > 1) & (x < gray.shape[1]-1) & (y < gray.shape[0]-1)
        value = np.zeros(len(x))
        value[good] = np.exp(-(dist[y[good], x[good]]**2)/18)
        lines = value.reshape(-1, 37).mean(axis=1)
        if min(lines[:6]) < .18 or lines[-1] < .13:
            continue
        winners.append((lines[:6].sum()+.58*lines[6:8].sum()+lines[8], h))
    return sorted(winners, key=lambda it: -it[0])[:6]


def radial(pixels, shape, k, *, inverse=False):
    """Forward (ideal to raw) or undo mild single-coefficient radial distortion."""
    if not np.isfinite(k) or abs(k) > .085:
        raise ValueError("Unsupported radial correction")
    centre = np.array(shape[::-1]) * .5
    delta = np.asarray(pixels, dtype=float) - centre
    r2 = np.sum(delta ** 2, axis=-1, keepdims=True) / max(centre) ** 2
    factor = 1 + k * r2
    if inverse:
        factor = 1.
        for _ in range(12):
            factor = 1 / (1 + k * r2 * factor ** 2)
    return centre + delta * factor


def _refine(gray, h, lens=True):
    """Robust normal-distance fit to stripe centres, including lens curvature.

    Use alternate positions on each line only for the final support test.
    """
    sample = _sample(104)
    world = sample.reshape(-1, 2)
    radius = max(6, round(max(gray.shape)*.009))
    k = 0.
    def predict(mat, coefficient):
        return radial(project(mat, world), gray.shape, coefficient)
    for step in range(7):
        uv = predict(h, k)
        errors = np.full(len(world), np.nan)
        normals = []
        for index, pts in enumerate(uv.reshape(sample.shape)):
            d = pts[-1] - pts[0]
            if np.linalg.norm(d) < 15:
                return
            n = np.array([-d[1], d[0]]) / np.linalg.norm(d)
            normals.extend([n] * len(pts))
            pos, delta = _centres(gray, pts, n, radius if step < 3 else 5)
            order = np.argsort(-abs(delta))
            errors[index*len(pts) + pos[order]] = delta[order]
        if step == 6:
            break
        keep = np.isfinite(errors) & (np.arange(len(errors)) % 2 == 0)
        if keep.sum() < 130:
            return
        # Linearize the eight homography coefficients and one radial term.
        cols = []
        for perturbation in np.eye(9)[:8].reshape((-1, 3, 3)):
            cols.append((predict(h + 1e-6*perturbation, k) - uv) * 1e6)
        if lens:
            cols.append((predict(h, k+1e-6) - uv) * 1e6)
        a = np.einsum('ijk,ij->ik', np.stack(cols, axis=-1), normals)[keep]
        b = errors[keep]
        w = (1 + (b / max(.8, 5 - step)) ** 2) ** -.5
        update, _, rank, _ = np.linalg.lstsq(a*w[:, None], b*w, rcond=None)
        if rank != len(cols):
            return
        h = h + np.r_[update[:8], 0].reshape((3, 3))
        if lens:
            k = float(np.clip(k + update[8], -.083, .083))
    check = np.abs(errors[1::2].reshape(len(STRIPES), -1))
    coverage = (check < 2.2).mean(axis=1)
    # A far baseline behind the net can be faint. Accept sparse evidence
    # there only with strong independent support across the other stripes.
    floor = .14 if min(coverage[[0, 1, 2, 4, 5, 8]]) >= .7 else .34
    if (min(coverage[[0, 1, 2, 4, 5]]) < .34 or coverage[3] < floor
            or coverage[-1] < .27 or np.mean(coverage[:6]) < .58):
        return
    residual = np.nan_to_num(check, nan=3.).clip(max=3.)
    return dict(fit=h, k=k, cost=float(residual.mean()), support=coverage,
                stripeMedianPx=float(np.median(residual)))


def _choice(gray):
    choices = []
    for _, h in _shortlist(gray):
        try:
            plain = _refine(gray, h, False)
            curved = _refine(gray, h)
        except (ValueError, np.linalg.LinAlgError):
            continue
        best = plain
        # No lens change for a marginal improvement or an extreme coefficient.
        if curved and abs(curved["k"]) < .08 and (not plain or curved["cost"] < .88*plain["cost"]):
            best = curved
        if best:
            choices.append(best)
    if not choices:
        return "insufficient", None
    choices.sort(key=lambda v: v["cost"])
    first = choices[0]
    for nxt in choices[1:]:
        if nxt["cost"] > first["cost"] + .15:
            break
        xy = np.array(STRIPES[:4]).reshape(-1, 2)
        if np.median(np.linalg.norm(project(first["fit"], xy) - project(nxt["fit"], xy), axis=1)) > 15:
            return "ambiguous", None
    return "review_required", first

def _intersections(gray, h, k, support):
    """Suggest only where both fitted lines have local contrast at this corner."""
    world = landmarks()
    candidates = {}
    for key in CV_KEYS:
        x, y, _ = world[key]
        row = [-BASE, -SERVICE, SERVICE, BASE].index(y)
        side = 4 + [-HALF, HALF, -ALLEY, ALLEY, 0].index(x)
        p = radial(project(h, [x, y]), gray.shape, k)[0]
        if not np.all((p > 4) & (p < np.array(gray.shape[::-1]) - 4)):
            continue
        for line in [row, side]:
            ends = radial(project(h, STRIPES[line]), gray.shape, k)
            vec = max(ends - p, key=np.linalg.norm)
            length = np.linalg.norm(vec)
            d = vec / length
            n = np.array([-d[1], d[0]])
            step = np.clip(length*.10, 10, 35)
            pts = p + np.linspace(4, step, 15)[:, None] * d
            i, delta = _centres(gray, pts, n, 5)
            if len(np.unique(i[abs(delta) < 2.5])) < 6:
                break
        else:
            candidates[key] = dict(xy=p.round(2).tolist(), support=round(float(min(support[side], support[row])), 2))
    return candidates


def automatic(gray, view):
    """Return diagnostics only. A manual disagreement blocks all suggestions."""
    cv = _cv()
    height, width = gray.shape
    if gray.dtype != np.uint8 or min(width, height) < 150:
        return dict(status="insufficient", candidates={})
    scale = min(1, 1280/max(gray.shape))
    reduced = cv.resize(gray, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA) if scale < 1 else gray
    status, fit = _choice(reduced)
    if not fit:
        return dict(status=status, candidates={})
    s = np.array([width, height])/np.array(reduced.shape[::-1])
    h, k = np.diag([*s, 1]) @ fit["fit"], fit["k"]
    candidates = _intersections(reduced, fit["fit"], k, fit["support"])
    for item in candidates.values():
        item["xy"] = (item["xy"] * s).round(2).tolist()
    result = dict(status=status, candidates=candidates, lensK=k, preview=h.tolist(),
                  stripeMedianPx=round(fit["stripeMedianPx"]/scale, 3), comparison="manual_needed")
    manual = calibrate(dict(view, confirmed=False), width, height)
    world = landmarks(view.get("supports", "doubles"))
    err = {}
    for key, xy in view["marks"].items():
        if world[key][2]:
            continue
        predicted = radial(project(h, world[key][:2]), gray.shape, k)[0]
        err[key] = round(float(np.linalg.norm(predicted - xy)), 3)
        # Never move or replace the independent manual control.
        candidates.pop(key, None)
    result["differencePx"] = err
    tolerance = max(3, np.hypot(width, height)*.005)
    if max(err.values(), default=0.) > tolerance or manual["reason"] in ("geometry", "residual"):
        return dict(result, status="conflict", candidates={}, comparison="disagree")
    if manual["reason"] == "review":
        result.update(comparison="agree", manualHoldoutPx=manual["holdoutPx"])
    return result


def reviewed_camera(gray, view):
    """Re-run the independent fit and bind it to a confirmed manual reference.

    Inputs and outputs use the same display size. Undo lens distortion on
    image measurements before using H or camera, and reapply for overlays.
    """
    from coach_geometry import _vertical
    if view.get("confirmed") is not True or "keyframes" in view:
        raise ValueError("Use an independently reviewed, single reference frame")
    report = automatic(gray, view)
    if report.get("comparison") != "agree":
        raise ValueError("Keep manual mapping. Check the view, paint and reference frame")
    result = dict(H=report["preview"], camera=None, lensK=report["lensK"])
    world = landmarks(view.get("supports", "doubles"))
    tops = [key for key in view["marks"] if world[key][2]]
    if len(tops) == 3:
        xyz = np.array([world[key] for key in tops])
        pixels = np.array([view["marks"][key] for key in tops])
        try:
            camera = _vertical(np.array(result["H"]), xyz, radial(pixels, gray.shape, result["lensK"], inverse=True))
            diff = np.linalg.norm(radial(project(camera, xyz), gray.shape, result["lensK"]) - pixels, axis=1)
            if (max(diff) <= max(2., .004 * np.hypot(*gray.shape))
                    and np.all(pixels[:, 1] < radial(project(result["H"], xyz[:, :2]), gray.shape, result["lensK"])[:, 1])):
                result["camera"] = camera.tolist()
        except (ValueError, np.linalg.LinAlgError):
            pass
    return result

def _peak(template, image, expected, search):
    cv = _cv()
    r = len(template) // 2
    x, y = np.rint(expected).astype(int)
    a, b = max(0, x-r-search), max(0, y-r-search)
    if x+r+search < 0 or y+r+search < 0:
        return
    roi = image[b:y+r+search+1, a:x+r+search+1]
    if min(roi.shape) <= len(template)+2:
        return
    score = cv.matchTemplate(roi, template, cv.TM_CCOEFF_NORMED)
    _, peak, _, (u, v) = cv.minMaxLoc(score)
    if peak < .68 or u*v == 0 or u+1 == score.shape[1] or v+1 == score.shape[0]:
        return
    def shift(left, right):
        return (right-left) / max(1e-6, 2*(2*peak - left - right))
    dx = shift(score[v, u-1], score[v, u+1])
    dy = shift(score[v-1, u], score[v+1, u])
    score[max(v-4, 0):v+5, max(u-4, 0):u+5] = -1
    if peak - score.max() >= .025:
        return [a+r+u+dx, b+r+v+dy]


class CameraCorrection:
    """Reference-locked similarity for small pans, shake, zoom and roll.

    The previous result narrows the search only. Always match the original
    reference; never chain transforms or carry the last pose through a cut.
    """
    def __init__(self, reference, marks):
        height, width = self.shape = reference.shape
        self.previous = None
        self.patches = []
        radius = int(np.clip(round(np.hypot(*self.shape)*.012), 9, 44))
        for u, v in marks.values():
            x, y = round(u), round(v)
            if not radius <= x < width-radius or not radius <= y < height-radius:
                continue
            patch = reference[y-radius:y+radius+1, x-radius:x+radius+1]
            if patch.std() > 5:
                self.patches.append(((x, y), patch.copy()))

    def _estimate(self, frame, prior):
        cv = _cv()
        height, width = self.shape
        search = max(8, round(height * (.024 if prior is not None else .13)))
        src, dst = [], []
        for xy, patch in self.patches:
            expected = xy if prior is None else prior @ [*xy, 1]
            pt = _peak(patch, frame, expected, search)
            if pt is not None:
                src.append(xy)
                dst.append(pt)
        if len(src) < max(6, len(self.patches)*.4):
            return
        tol = max(1.6, np.hypot(*self.shape) * .00165)
        src, dst = np.float32(src), np.float32(dst)
        a, mask = cv.estimateAffinePartial2D(src, dst, ransacReprojThreshold=tol)
        if a is None or not np.isfinite(a).all():
            return
        inside = mask.ravel().astype(bool)
        if inside.sum() < max(6, .65*len(src)):
            return
        x, y = np.ptp(src[inside], axis=0)
        if x < width*.23 or y < height*.10 or not .94 <= a[0, 0] <= 1.06 or abs(a[0, 1]) > .065:
            return
        residual = np.linalg.norm(src[inside] @ a[:, :2].T + a[:, 2] - dst[inside], axis=1)
        if np.max(residual) > 1.3*tol or np.median(residual) > .65*tol:
            return
        self.previous = a
        return dict(status="review_required", referenceToFrame=a.tolist(), inliers=int(inside.sum()),
                    medianPx=round(float(np.median(residual)), 3))

    def estimate(self, frame):
        if frame.shape != self.shape:
            raise ValueError("Camera dimensions changed")
        if self.previous is not None:
            result = self._estimate(frame, self.previous)
            if result:
                return result
            self.previous = None
        return self._estimate(frame, None) or dict(status="uncertain", referenceToFrame=None)


def to_reference(pixels, correction, shape, k=0.):
    """Original observations → registered → lens corrected, with no raster resampling."""
    a = correction.get("referenceToFrame")
    if a is None:
        raise ValueError("No reliable camera correction for this frame")
    transform = np.asarray(a, dtype=float)
    moved = (np.asarray(pixels) - transform[:, 2]) @ np.linalg.inv(transform[:, :2]).T
    return radial(moved, shape, k, inverse=True)
