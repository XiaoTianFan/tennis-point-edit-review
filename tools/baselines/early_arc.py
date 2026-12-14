"""Fixed-view diagnostics for coaching. Coordinates in metres from net centre.
+x camera right, +y away from the camera, +z up. No officiating or radar use.
"""
import math

import numpy as np

HALF, BASE, SERVICE, RADIUS = 4.115, 11.885, 6.4, .0335
# Index order from cv_observations.COURT, expressed about net centre here.
CV_KEYS = ('farDL', 'farDR', 'nearDL', 'nearDR', 'farL', 'nearL', 'farR',
           'nearR', 'farSL', 'farSR', 'nearSL', 'nearSR', 'farT', 'nearT')


def landmarks(supports='doubles'):
    if supports not in ('singles', 'doubles'):
        raise ValueError('Specify singles sticks or doubles posts')
    post = 5.029 if supports == 'singles' else 6.399
    points = {}
    for end, sign in [('near', -1), ('far', 1)]:
        for key, x in [('DL', -5.485), ('L', -HALF), ('C', 0), ('R', HALF), ('DR', 5.485)]:
            points[end + key] = [x, sign * BASE, 0]
        for key, x in [('SL', -HALF), ('T', 0), ('SR', HALF)]:
            points[end + key] = [x, sign * SERVICE, 0]
    for key, x in [('left', -post), ('strap', 0), ('right', post)]:
        points[key + 'Foot'] = [x, 0, 0]
        points[key + 'Top'] = [x, 0, .914 if x == 0 else 1.07]
    return points


def project(matrix, points):
    pts = np.atleast_2d(points)
    q = np.column_stack((pts, np.ones(len(pts)))) @ np.asarray(matrix).T
    if not np.isfinite(q).all() or np.any(q[:, 2] <= 1e-7):
        raise ValueError('Outside camera half-space')
    return q[:, :2] / q[:, 2:3]


def ground(h, pixel):
    """Only use for a floor mark, foot or ball/floor contact, never a flying ball."""
    if h is None or pixel is None:
        return None
    p = np.linalg.solve(h, [*pixel, 1])
    if p[2] <= 1e-7 or not np.isfinite(p).all():
        return None
    x, y = p[:2] / p[2]
    return [float(x), float(y)] if abs(x) <= 17 and abs(y) <= 28 else None


def _homography(xy, uv):
    # Condition the linear system in both coordinate spaces (Hartley normalization).
    def normalize(p):
        scale = np.sqrt(2) / max(1e-10, np.linalg.norm(p - p.mean(0), axis=1).mean())
        m = np.eye(3)
        m[:2, :2] *= scale
        m[:2, 2] = -p.mean(0) * scale
        return project(m, p), m
    x, a = normalize(xy)
    u, b = normalize(uv)
    m = np.c_[x, np.ones(len(x))]
    zero = np.zeros_like(m)
    system = np.vstack([np.c_[m, zero, -u[:, :1] * m], np.c_[zero, m, -u[:, 1:] * m]])
    _, s, v = np.linalg.svd(system)
    if s[7] < s[0] * 1e-5:
        raise ValueError('Spread controls over more than one line')
    h = np.linalg.inv(b) @ v[-1].reshape(3, 3) @ a
    if abs(h[2, 2]) < 1e-8:
        raise ValueError('Invalid court plane')
    h /= h[2, 2]
    corners = project(h, [[-HALF, -BASE], [HALF, -BASE], [-HALF, BASE], [HALF, BASE]])
    if (not np.isfinite(h).all() or np.linalg.cond(h) > 1e8 or
            corners[0, 0] >= corners[1, 0] or corners[2, 0] >= corners[3, 0] or
            corners[0, 1] <= corners[2, 1] or corners[1, 1] <= corners[3, 1]):
        raise ValueError('Check near/far and image left/right')
    return h


def _vertical(h, xyz, uv):
    # Ground fixes three columns. Height constraints solve the fourth, using
    # known elevations above the exact post feet and centre of the strap.
    base = np.c_[xyz[:, :2], np.ones(len(xyz))] @ h.T
    rows = np.tile(np.eye(2, 3), (len(uv), 1))
    rows[:, 2] = -uv.ravel()
    target = (uv * base[:, 2:] - base[:, :2]) / xyz[:, 2:]
    vertical, _, rank, _ = np.linalg.lstsq(rows, target.ravel(), rcond=None)
    if rank < 3:
        raise ValueError('Indistinct vertical controls')
    camera = np.column_stack((h[:, :2], vertical, h[:, 2]))
    centre = np.linalg.solve(camera[:, :3], -camera[:, 3])
    if not (-100 < centre[1] < -BASE and .3 < centre[2] < 50):
        raise ValueError('Camera centre inconsistent with a baseline view')
    return camera


def calibrate(view, width, height):
    """Return a diagnostic preview even when unconfirmed. Only accepted
    transforms may derive measurements. Residual gates are workflow heuristics.
    """
    marks = landmarks(view.get('supports', 'doubles'))
    controls = view['marks']
    if not isinstance(controls, dict) or not set(controls) <= marks.keys():
        raise ValueError('Unknown court landmark')
    if any(not isinstance(p, list) or len(p) != 2 or
           any(type(v) not in (float, int) or not 0 <= v <= limit
               for v, limit in zip(p, (width, height))) for p in controls.values()):
        raise ValueError('Marks must be [x,y] in displayed source pixels')
    keys = [k for k in controls if marks[k][2] == 0]
    tops = [k for k in controls if k not in keys]
    result = dict(status='draft', reason='ground', errors={}, H=None, camera=None)
    if len(keys) < 4:
        return result
    xy = np.array([marks[k][:2] for k in keys])
    uv = np.array([controls[k] for k in keys])
    tolerance = max(2., .004 * math.hypot(width, height))
    try:
        h = _homography(xy, uv)
        errors = np.linalg.norm(project(h, xy) - uv, axis=1)
        result.update(preview=h.tolist(), errors=dict(zip(keys, errors.tolist())),
                      tolerancePx=tolerance, rmsPx=float(np.sqrt(np.mean(errors**2))))
        if len(keys) < 6 or np.ptp(xy[:, 1]) < 12 or np.ptp(xy[:, 0]) < 6:
            result['reason'] = 'coverage'
            return result
        # Redundancy matters: four corners alone always have zero training error.
        held = []
        for i in range(len(keys)):
            train = np.arange(len(keys)) != i
            check = _homography(xy[train], uv[train])
            held.append(float(np.linalg.norm(project(check, xy[i])[0] - uv[i])))
        result['holdoutPx'] = max(held)
        if errors.max() > tolerance or max(held) > 3 * tolerance:
            result['reason'] = 'residual'
            return result
        if not view.get('confirmed'):
            result['reason'] = 'review'
        else:
            result.update(status='floor', H=h.tolist(), reason='vertical')
        if len(tops) < 3:
            return result
        xyz = np.array([marks[k] for k in tops])
        pixels = np.array([controls[k] for k in tops])
        camera = _vertical(h, xyz, pixels)
        err = np.linalg.norm(project(camera, xyz) - pixels, axis=1)
        result['errors'].update(dict(zip(tops, err.tolist())))
        result['verticalPx'] = float(err.max())
        if err.max() > tolerance or any(controls[k][1] >= project(h, marks[k][:2])[0, 1] for k in tops):
            result['reason'] = 'vertical'
        elif result['H']:
            result.update(status='spatial', camera=camera.tolist(), reason=None)
    except (ValueError, np.linalg.LinAlgError):
        result['reason'] = 'vertical' if 'preview' in result else 'geometry'
    return result


def _arc(start, end, duration, fractions, drag, g):
    # Horizontal quadratic drag in a vertical plane. Vertical motion uses
    # effective constant downward acceleration, conditional on observed bounce.
    f = np.asarray(fractions)
    delta = end - start[:2]
    k = drag * np.linalg.norm(delta)
    progress = np.log1p(np.expm1(k) * f) / k if k > 1e-8 else f
    height = start[2] * (1 - f) + RADIUS * f + .5 * g * duration**2 * f * (1 - f)
    return np.column_stack((start[:2] + progress[:, None] * delta, height))


def ground_error(h, pixel, sigma):
    """One-at-a-time local sensitivity to pixel shifts in four directions."""
    centre = ground(h, pixel)
    if centre is None:
        return None
    edge = [ground(h, np.array(pixel) + sigma * offset)
            for offset in np.vstack((np.eye(2), -np.eye(2)))]
    if any(p is None for p in edge):
        return None
    return float(np.max(np.linalg.norm(np.array(edge) - centre, axis=1)))


def _solve(camera, samples, end, duration, sign, depth, sigma, dt):
    from scipy.optimize import least_squares
    # Fit effective acceleration and drag as nuisance parameters with shallow
    # priors. Keep the feet observation independent of airborne image points.
    def residual(q):
        start = q[:3]
        drag, gravity, shift = q[3:]
        xyz = _arc(start, end, duration + shift, samples[:, 0] / (duration + shift), drag, gravity)
        pixels = (project(camera, xyz) - samples[:, 1:]).ravel() / sigma
        return np.r_[pixels, (q[1] - depth)/.5, (drag-.02)/.005,
                     (gravity-9.81)/2, shift/dt]

    fit = least_squares(residual, [0, depth, 1.2, .02, 9.81, 0], max_nfev=60,
                        bounds=([-13, depth-1.2, .08, .007, 3, -dt],
                                [13, depth+1.2, 4.2, .04, 20, dt]),
                        loss='soft_l1', f_scale=2, x_scale='jac')
    if (not fit.success or fit.active_mask[:3].any() or
            fit.x[1] * sign >= 0 or end[1] * sign <= 0):
        raise ValueError('Unstable or wrong direction')
    return fit.x[:3], *fit.x[3:5], duration + fit.x[5]


def _crossing(start, end, duration, drag, gravity, support):
    k = drag * np.linalg.norm(end - start[:2])
    fraction = -start[1] / (end[1] - start[1])
    when = np.expm1(k * fraction) / np.expm1(k) if k > 1e-8 else fraction
    x, _, z = _arc(start, end, duration, [when], drag, gravity)[0]
    if abs(x) > support:
        raise ValueError('Outside net supports')
    # Approximate sag between strap and chosen supports. Clearance is ball bottom.
    return float(when * duration), float(z - RADIUS - (.914 + .156 * (x / support)**2))


def reconstruct(shot, calibration, supports):
    """Diagnostic flight only. Never write to serve speed/score fields."""
    track = shot.get('track', [])
    bounce = shot.get('bounce')
    camera = calibration['camera']
    if camera is None:
        return {'reason': 'camera'}
    if not bounce or len(track) < 8 or not shot.get('timingError') or not shot.get('pixelError'):
        return {'reason': 'samples'}
    duration = bounce[0] - shot['t']
    samples = np.array(track, dtype=float)
    samples[:, 0] -= shot['t']
    if not (.15 <= duration <= 2.5 and samples[0, 0] <= .18 * duration and
            .8 * duration <= samples[-1, 0] < duration and shot['timingError'] < .12 * duration):
        return {'reason': 'span'}
    sigma = max(shot['pixelError'], calibration['rmsPx'], calibration['verticalPx'], 1.)
    end = ground(calibration['H'], bounce[1:])
    if end is None:
        return {'reason': 'bounce'}
    sign = 1 if shot['end'] == 'near' else -1
    support = landmarks(supports)['rightTop'][0]
    feet = shot.get('feet')
    anchor = ground(calibration['H'], feet)
    dt = shot['timingError']
    if anchor is None or abs(anchor[1]) > 22 or anchor[1] * sign >= 0:
        return {'reason': 'depth'}
    if (duration - dt <= samples[-1, 0] or
            (ground_error(calibration['H'], feet, sigma) or 99) > .85 or
            (ground_error(calibration['H'], bounce[1:], sigma) or 99) > .65):
        return {'reason': 'unstable'}
    try:
        end = np.array(end)
        train = np.arange(len(track)) % 3 != 1
        geometry = (end, duration, sign, anchor[1], sigma, dt)
        sub, d, g, span = _solve(camera, samples[train], *geometry)
        predicted = project(camera, _arc(sub, end, span, samples[~train, 0] / span, d, g))
        held = float(np.sqrt(np.mean(np.sum((predicted - samples[~train, 1:])**2, axis=1))))
        start, drag, gravity, span = _solve(camera, samples, *geometry)
        predicted = project(camera, _arc(start, end, span, samples[:, 0] / span, drag, gravity))
        errors = np.linalg.norm(predicted - samples[:, 1:], axis=1)
        rms = float(np.sqrt(np.mean(errors**2)))
        limit = min(2.5 * sigma, calibration['tolerancePx'])
        diagnostics = dict(holdoutPx=held, rmsPx=rms)
        if held > limit or rms > limit or errors.max() > 3 * limit:
            return dict(reason='residual', **diagnostics)
        crossing, margin = _crossing(start, end, span, drag, gravity, support)
        heights, margins = [float(start[2])], [margin]
        # One-at-a-time sensitivity, not a statistical confidence interval.
        for direction in (-1, 1):
            for shift, offset, clock in [(direction*sigma, 0, 0),
                                         (0, direction*.7, 0), (0, 0, direction*dt)]:
                target = ground(calibration['H'], [bounce[1], bounce[2] + shift])
                if target is None:
                    return dict(reason='unstable', **diagnostics)
                varied = samples.copy()
                varied[:, 0] -= clock
                q, d, g, length = _solve(camera, varied, np.array(target), duration - clock,
                                          sign, anchor[1]+offset, sigma, dt)
                heights.append(float(q[2]))
                margins.append(_crossing(q, target, length, d, g, support)[1])
            # Systematic vertical scale error: shift all top observations
            # together. Refit the entire flight under the perturbed projection.
            xyz = np.asarray([p for name, p in landmarks(supports).items() if name.endswith('Top')])
            alt_pixels = project(camera, xyz) + [0., direction * sigma]
            alt = _vertical(np.asarray(calibration['H']), xyz, alt_pixels)
            q, d, g, length = _solve(alt, samples, *geometry)
            heights.append(float(q[2]))
            margins.append(_crossing(q, end, length, d, g, support)[1])
        ranges = dict(heightRange=[min(heights), max(heights)], marginRange=[min(margins), max(margins)])
        if min(margins) <= 0 or np.ptp(margins) > .8 or np.ptp(heights) > 1.2:
            return dict(reason='unstable', **diagnostics)
        f = np.linspace(0, 1, 49)
        path = _arc(start, end, span, f, drag, gravity)
        xyz = np.column_stack((shot['t'] + f * span, path))
        return dict(reason=None, method='conditional-arc/v1', path=xyz.tolist(),
                    contact=start.tolist(), crossing=shot['t'] + crossing, clearance=margin,
                    dragPerM=float(drag), effectiveGravity=float(gravity),
                    **diagnostics, **ranges)
    except ImportError:
        return {'reason': 'scipy'}
    except (ValueError, FloatingPointError, np.linalg.LinAlgError):
        return {'reason': 'unstable'}
