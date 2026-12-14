"""Conservative court regions for charting. Never a line call or a flight fit.

Keep the two axes separate: a high camera-distance error can hide depth
while all plausible landings are in the same lateral lane. Returned boxes
are sensitivity scenarios in camera coordinates, not confidence intervals.
"""

import math

import numpy as np

from coach_geometry import RADIUS, _vertical, ground, ground_shift, landmarks, project


def _pad(cal, sigma):
    # The editor's mark uncertainty is a local perturbation, not a bound.
    # Include simultaneous shifts on both axes and leave-one-control-out error.
    return max(2 * sigma, 2 * cal['rmsPx'], cal['holdoutPx'], 2.)


def _corners(px, distance):
    return np.asarray(px) + distance * np.asarray([[-1, -1], [1, -1], [1, 1], [-1, 1]])


def _ranges(q):
    return np.stack((np.min(q, axis=0), np.max(q, axis=0)), axis=1).tolist()


def floor_box(cal, pixel, sigma):
    if not pixel or not sigma or cal.get('H') is None:
        return None
    try:
        pts = [ground(cal['H'], p) for p in _corners(pixel, _pad(cal, sigma))]
        if any(q is None for q in pts):
            return None
        return _ranges(pts)
    except (ValueError, np.linalg.LinAlgError):
        return None


def _rays(camera, pixels, depths):
    """Intersect a rectangle of camera rays with several planes of constant y."""
    p = np.asarray(camera)
    rows = p[:2] - p[2] * np.asarray(pixels)[:, :, None]
    a = rows[:, :, [0, 2]]
    det = np.linalg.det(a)
    if np.min(det) <= 0 <= np.max(det):
        raise ValueError('Unbounded ray interval')
    b = -(rows[:, :, 1, None] * depths + rows[:, :, 3, None])
    xz = np.linalg.solve(a, b).transpose(0, 2, 1).reshape(-1, 2)
    xyz = np.column_stack((xz[:, 0], np.tile(depths, len(rows)), xz[:, 1]))
    project(p, xyz)  # all corners must stay in front of this camera
    return xyz


def _impact_cloud(cal, supports, shot, feet, height=False):
    """Where could the *ball* be at contact, regardless of its subsequent flight?

    Use a marked ball centre plus a depth scenario. Set the interval from a
    planted support and a generous reach allowance or the stated serve bounds.
    No assumption of zero height, and no fusion with a measured location.
    """
    cam = cal.get('camera')
    pixel, sigma = shot.get('contactPx'), shot.get('pixelError')
    if cam is None or not pixel or not sigma:
        return None
    end = -1 if shot['end'] == 'near' else 1
    depth = shot.get('serveDepth')
    if depth:
        at = end * depth['m']
        limits = sorted(end * y for y in depth['range'])
    elif feet and shot.get('feet'):
        anchor = ground(cal['H'], shot['feet'])
        if not anchor:
            return None
        at = anchor[1]
        if height:
            # For height only, vary a planted support's depth and the reach
            # scale in quadrature. Never narrow the areas used by the grid.
            radius = math.hypot(1.25, .5 * max(abs(v-at) for v in feet[1]))
            limits = [at-radius, at+radius]
        else:
            limits = [feet[1][0] - 1.5, feet[1][1] + 1.5]
    else:
        return None
    if min(end * y for y in limits) <= 0 or max(map(abs, limits)) > 25:
        return None
    try:
        centre = _rays(cam, [pixel], [at])[0]
        if not RADIUS <= centre[2] <= 4.2:
            return None
        if not depth and abs(centre[0] - anchor[0]) > 2.2:
            return None
        top = np.array([q for k, q in landmarks(supports).items() if k.endswith('Top')])
        pad = top_pad = max(_pad(cal, sigma), 2 * cal['verticalPx'])
        if height:
            pad = 1.5 * max(sigma, cal['rmsPx'], cal['verticalPx'], 1.)
            top_pad = max(1.5, cal['verticalPx'], cal['rmsPx'])
        points = _corners(pixel, pad)
        rays = [_rays(cam, points, limits)]
        for offset in (-top_pad, top_pad):
            other = _vertical(np.asarray(cal['H']), top, project(cam, top) + [0, offset])
            rays.append(_rays(other, points, limits))
        cloud = np.vstack(rays)
        if (not np.all(np.isfinite(cloud)) or np.any(abs(cloud[:, 0]) > 17) or
                np.min(cloud[:, 2]) < -.5 or np.max(cloud[:, 2]) > 5):
            return None
        return _ranges(cloud)
    except (ValueError, np.linalg.LinAlgError, FloatingPointError):
        return None


def impact_box(cal, supports, shot, feet):
    bounds = _impact_cloud(cal, supports, shot, feet)
    return bounds[:2] if bounds else None


def impact_interval(cal, supports, shot, feet):
    """Conditional height of a visible contact. Keep only a short interval."""
    bounds = _impact_cloud(cal, supports, shot, feet, height=True)
    if bounds:
        lo, hi = bounds[2]
        if RADIUS <= lo < hi <= 4.2 and hi-lo <= .85:
            return [lo, hi]
    return None


def regions(shot, hit, bounce, supports):
    """Distinct source marks. Exclude unresolved ends and failed calibration."""
    sigma = shot.get('pixelError')
    end = -1 if shot['end'] == 'near' else 1
    feet = floor_box(hit, shot.get('feet'), sigma)
    out = {}
    if feet and min(end * y for y in feet[1]) > 0:
        out['feet'] = feet
    impact = impact_box(hit, supports, shot, out.get('feet'))
    if impact:
        out['contact'] = impact
    if shot.get('bounce'):
        landing = floor_box(bounce, shot['bounce'][1:], sigma)
        if landing and max(end * y for y in landing[1]) < 0:
            out['bounce'] = landing
    return out


def _window(shot, cal, sigma, bounds):
    """Trial times to inspect near the cord, in the source clock.

    Vary the two depths separately, then the horizontal drag, lateral
    bow and width together. Combine deviations and the event timing scale
    in quadrature. These are scenarios, not extrema of a feasible set.
    """
    target = shot['bounce']
    end = ground(cal['H'], target[1:])
    if not end or 'bounce' not in bounds:
        return None
    _, shift = ground_shift(cal['H'], target[1:], sigma)
    sign = 1 if shot['end'] == 'near' else -1
    y = sign * end[1]
    if shift is None or not shift[1] < y < 20:
        return None
    serve = shot.get('serveDepth')
    if serve and 'contact' in bounds:
        x = serve['m']
        dx = abs(float(np.mean(bounds['contact'][0]))-end[0])
        depth = max(abs(x-v) for v in serve['range'])
    elif 'feet' in bounds and not serve:
        at = ground(cal['H'], shot['feet'])
        _, step = ground_shift(cal['H'], shot['feet'], sigma)
        if not at or step is None:
            return None
        x, dx = -sign * at[1], abs(at[0]-end[0])
        depth = math.hypot(step[1], 1.25)
    else:
        return None
    span, dt = target[0]-shot['t'], shot['timingError']
    if not depth < x <= 20 or not .2 <= span <= 2.5 or dt >= span*.12:
        return None

    def when(a, b, across, drag, bend):
        length = math.hypot(a+b, across)
        p = a/(a+b)
        u = .5*bend*length*across/(a+b)
        if abs(u) >= 1:
            raise ValueError('Reversed horizontal progress')
        fraction = 2*p/(1+u+math.sqrt((1+u)**2-4*u*p))
        return span*math.expm1(length*drag*fraction)/math.expm1(length*drag)

    nominal = when(x, y, dx, .02, 0)
    trial = []
    for side in (-1, 1):
        times = (when(x+side*depth, y, dx, .02, 0), when(x, y-side*shift[1], dx, .02, 0),
                 when(x, y, max(dx-side*2., 0), .02-.009*side, -.005*side))
        trial.append(shot['t']+nominal+side*math.sqrt(dt**2+sum((nominal-t)**2 for t in times)))
    return trial


def _local_trace(track, lo, hi, sigma):
    # No extrapolation. Even a short gap can hide a net deflection.
    left = track[track[:, 0] <= lo][-2:]
    right = track[track[:, 0] >= hi][:2]
    if not len(left) or not len(right):
        return None
    inside = track[(track[:, 0] > lo) & (track[:, 0] < hi)]
    points = np.vstack([left, inside, right])
    times = points[:, 0]
    if len(points) < 5 or len(inside) < 1 or not np.all(np.diff(times) > 0):
        return None
    gap = float(np.max(np.diff(times)[(times[:-1] < hi) & (times[1:] > lo)]))
    if gap > .09:
        return None
    # Fit only the short image track crossing the timing window. Test
    # unused centres using the exact leave-one-out residuals of this fit.
    degree = 3 if len(points) >= 9 else 2
    design = np.vander((times-(lo+hi)/2)/(hi-lo), degree+1)
    inverse = np.linalg.pinv(design)
    coef = inverse @ points[:, 1:]
    leverage = np.sum(design*inverse.T, axis=1)
    if np.any(leverage >= 1-1e-7):
        return None
    residual = np.linalg.norm(design@coef-points[:, 1:], axis=1)
    held = float(np.percentile(residual/(1-leverage), 80))
    rms = float(np.sqrt(np.mean(residual**2)))
    if not (rms <= 2*sigma and max(residual) <= 4*sigma and held <= 3.2*sigma):
        return None
    # A stationary bright mark also gives a good fit. Demand movement
    # relative to the stated marking accuracy on the short track itself.
    if np.linalg.norm(np.ptp(design@coef, axis=0)) < 3.5*sigma:
        return None
    uv = np.vander(np.linspace(-.5, .5, 21), degree+1) @ coef
    return uv, dict(samples=len(points), gap=gap, rmsPx=rms, heldP80Px=held)


def net_interval(shot, cal, supports, bounds):
    """Ball-bottom clearance scenarios. No path, speed or crossing instant.

    Call on a visually reviewed continuous first flight from a fixed
    camera. Fit approval and clock/source checks also apply to this mode.
    """
    camera = cal.get('camera')
    if (camera is None or not shot.get('bounce') or len(shot.get('track', [])) < 5 or
            not shot.get('timingError') or not shot.get('pixelError') or
            shot.get('miss') == 'net' or shot.get('netTouch') in ('possibleCord', 'cord')):
        return None
    try:
        sigma = max(shot['pixelError'], cal['rmsPx'], cal['verticalPx'], 1.)
        window = _window(shot, cal, sigma, bounds)
        if not window:
            return None
        dt, t, end = shot['timingError'], shot['t'], shot['bounce'][0]
        track = np.asarray(shot['track'])
        use = track[(track[:, 0] > t+dt+1e-7) & (track[:, 0] < end-dt-1e-7)]
        result = _local_trace(use, *window, sigma)
        if result is None:
            return None
        uv, audit = result
        marks = landmarks(supports)
        post = marks['rightTop'][0]
        top = np.array([q for k, q in marks.items() if k.endswith('Top')])
        pad = max(1.2*sigma, 1.3*audit['rmsPx'])
        shifted = np.vstack([uv+d for d in _corners([0, 0], pad)])
        vertical = max(1., cal['verticalPx'], cal['rmsPx'])
        gaps = []
        for dv in (0, -vertical, vertical):
            alt = camera if not dv else _vertical(np.asarray(cal['H']), top, project(camera, top)+[0, dv])
            # Only under the trial crossing hypothesis is the ball on y=0.
            rays = _rays(alt, shifted, [0])
            ratio = np.abs(rays[:, 0]/post)
            if np.max(ratio) > 1:
                return None
            free = rays[:, 2]-RADIUS-.914
            gaps.extend([np.min(free-.156*ratio), np.max(free-.156*ratio**2)])
        lo, hi = float(min(gaps)), float(max(gaps))
        if not (0 < lo < hi < 6 and hi-lo <= 1. and np.all(np.isfinite(gaps))):
            return None
        return dict(margin=[lo, hi], window=[a-t for a in window], **audit)
    except (ValueError, ArithmeticError, np.linalg.LinAlgError):
        return None
