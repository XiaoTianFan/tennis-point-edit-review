"""Transfer court *drafts* between two frames in one continuous pan.

Assumes a common viewpoint (rotation and zoom). A good fit on the stands
cannot exclude translation, parallax or a cut. Verify the court independently.
No intermediate frames or global camera path are needed.
"""
import math
from fractions import Fraction

import numpy as np
from coach_geometry import project
from coach_record import check, check_view
from local_model import keyed
from source_binding import unchanged, verify_original


def _cv():
    try:
        import cv2 as cv
    except ImportError as exc:
        raise ValueError('Install opencv-python-headless for court transfer') from exc
    return cv


def describe(gray, marks=None, *, lower_graphics=False):
    """Detect surroundings, excluding the reference control patches."""
    cv = _cv()
    height, width = gray.shape
    mask = np.zeros_like(gray)
    # A score bug or watermark can supply more stable matches than a
    # panning background. Choose the region before matching, on both images.
    top, bottom = (.03,.805) if lower_graphics else (.12,.90)
    mask[round(height*top):round(height*bottom), round(width*.03):round(width*.97)] = 255
    radius = max(14, round(math.hypot(*gray.shape) * .018))
    for u, v in (marks or {}).values():
        cv.circle(mask, (round(u), round(v)), radius, 0, -1)
    points, values = cv.SIFT_create(nfeatures=4600, contrastThreshold=.028).detectAndCompute(gray, mask)
    return np.array([k.pt for k in points]), values


def _pairs(a, b):
    matches = _cv().BFMatcher().knnMatch(a, b, k=2)
    return {m.queryIdx:m.trainIdx for m,n in matches if m.distance < .75*n.distance}


def _sensitivity(src, dst, marks, proposed, size):
    """Worst change after removing each spatial block of training inliers.

    Small residuals on a full score panel or along one wall can conceal
    large extrapolation errors at the opposite baseline. A block split
    perturbs whole patches of related matches. This is a stability check,
    not a confidence bound or a test for occluded points.
    """
    cv = _cv()
    block = np.floor(src/(np.array(size)/[6,4]))
    worst = 0.
    for group in np.unique(block,axis=0):
        keep = (block != group).any(axis=1)
        if keep.sum() < 8:
            return None
        matrix, _ = cv.findHomography(src[keep],dst[keep],0)
        if matrix is None or not np.isfinite(matrix).all():
            return None
        try:
            delta = np.linalg.norm(project(matrix,marks)-proposed,axis=1)
        except ValueError:
            return None
        if not np.isfinite(delta).all():
            return None
        worst = max(worst, float(delta.max()))
    return worst


def proposal(before, after, marks, size):
    """Image correspondence, support checks and a held-out diagnostic."""
    cv = _cv()
    width, height = size
    source, a = before
    target, b = after
    result = dict(status='uncertain', reason='matches', marks={})
    if min(len(source), len(target)) < 40:
        return result
    fwd, back = _pairs(a, b), _pairs(b, a)
    pairs = [(i,j) for i,j in fwd.items() if back.get(j) == i]
    result['pairs'] = len(pairs)
    if len(pairs) < 40:
        return result
    # Take at most one match per four-pixel square. SIFT can describe one
    # keypoint more than once. Hold out spatial cells, not just list indices.
    src, dst = (q[idx,:] for q,idx in zip((source, target), np.array(pairs).T))
    scale = math.hypot(width, height) / 2203
    cells = np.floor(src/max(4, 5*scale)).astype(int)
    keep = np.sort(np.unique(cells, axis=0, return_index=True)[1])
    src, dst = src[keep], dst[keep]
    x, y = np.floor(src / max(12, scale*28)).astype(int).T
    test = (x + 3*y) % 4 == 0
    if test.sum() < 8 or (~test).sum() < 25:
        return result
    tolerance = max(2, 3.5*scale)
    H, valid = cv.findHomography(src[~test], dst[~test], cv.RANSAC, tolerance,
                                confidence=.999, maxIters=3000)
    result['reason'] = 'geometry'
    if H is None or not np.isfinite(H).all():
        return result
    support = valid.ravel().astype(bool)
    result['inliers'] = int(support.sum())
    if support.sum() < 22 or support.mean() < .65:
        return result
    # Refuse mirrors, extreme zoom, horizon crossings and wildly changing
    # local scale. A limited estimated warp is a draft, never a cut detector.
    rect = np.array([[0,0], [width,0], [width,height], [0,height]])
    try:
        corners = project(H, rect)
        errors = np.linalg.norm(project(H, src[test]) - dst[test], axis=1)
    except ValueError:
        return result
    horizontal = (corners[[1,2]]-corners[[0,3]]) / width
    vertical = (corners[[3,2]]-corners[[0,1]]) / height
    if (np.any(np.abs(horizontal[:,1])>.22) or np.any(np.abs(vertical[:,0])>.22)
            or np.any(np.abs(np.r_[horizontal[:,0],vertical[:,1]]-1)>.35)):
        return result
    result['reason'] = 'coverage'
    for p in (src, dst):
        spread = p[~test][support] / [width,height]
        if (np.ptp(spread[:,0]) < .35 or np.ptp(spread[:,1]) < .18 or
                cv.contourArea(cv.convexHull(spread.astype(np.float32))) < .065):
            return result
    # Include every test match in the 75th percentile, even wrong matches.
    q75 = float(np.percentile(errors,75))
    result.update(held=len(errors), heldPx=q75, reason='residual')
    if q75 > tolerance:
        return result
    result['reason'] = 'coverage'
    if len(marks)<4:
        return result
    points = np.asarray(list(marks.values()))
    try:
        proposed = project(H, points)
    except ValueError:
        return result
    visible = ((proposed >= 1) & (proposed < np.array(size)-1)).all(axis=1)
    if visible.sum() < 4:
        return result
    shift = _sensitivity(src[~test][support],dst[~test][support],
                         points[visible],proposed[visible],size)
    result.update(reason='sensitivity',shiftPx=shift)
    if shift is None or shift > 2*tolerance:
        return result
    result.update(status='draft',reason=None,marks={
        k:[round(float(x),2),round(float(y),2)]
        for k,(x,y),show in zip(marks,proposed,visible) if show
    })
    return result


def transfer(project, view, reference, target, *, lower_graphics=False):
    """Reference and target are absolute project frames in a single camera view."""
    from coach_measure import _frames, _gray

    check(type(lower_graphics) is bool, 'Specify whether to exclude lower graphics')
    assets = keyed(project['assets'], 'asset')
    fps = Fraction(str(project['fps']))
    check_view(view, assets, fps)
    a = assets[view['assetId']]
    check(all(type(n) is int and 0 <= n < a['frames'] and
              view['start'] <= float(n/fps)+1e-7 < view['stop'] for n in (reference,target)),
          'Choose two frames inside the same camera view')
    check(reference != target, 'Choose a different target frame')
    frames = {k['frame']:k for k in view.get('keyframes', [])}
    check(reference in frames and frames[reference]['confirmed'], 'Confirm a source frame first')
    check(target not in frames or not frames[target]['marks'], 'Target already has marks')
    marks = frames[reference]['marks']
    fingerprint = verify_original(a)
    origin = Fraction(a['sourceMapping']['originSeconds'])

    def descriptor(n, excluded=None):
        t = float(n/fps)
        hit = None
        for pts, image, display in _frames(a, origin, max(0,t-.35), t):
            hit = (pts, image, display)
        check(hit is not None and hit[0] >= view['start']-1e-7 and abs(t-hit[0]) < .0001,
              'Map by hand when a working frame has no matching source timestamp')
        pts, image, display = hit
        return pts, describe(_gray(a, image, display[0]), excluded, lower_graphics=lower_graphics)

    t0, before = descriptor(reference, marks)
    t1, after = descriptor(target)
    result = proposal(before, after, marks, (a['width'], a['height']))
    unchanged(fingerprint)
    return dict(result, kind='transfer', sourceSha256=fingerprint['sha256'],
                reference=reference, target=target, sourceTimes=[t0,t1],lowerGraphics=lower_graphics)
