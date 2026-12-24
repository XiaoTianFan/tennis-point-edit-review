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
        result['reason'] = 'vertical' if 'holdoutPx' in result else 'geometry'
    return result


def _arc(start, end, duration, fractions, drag, g, bend=0.):
    # A damped projectile in the vertical plane. Horizontal quadratic
    # drag gives speed v0/(1+b*f). Use the same damping in z, allow
    # a signed lift proportional to speed squared, and pin both heights.
    f = np.asarray(fractions)
    delta = end - start[:2]
    length = np.linalg.norm(delta)
    k = drag * length
    if abs(k) <= 1e-6:
        progress = f
        curve = .5 * g * f * (1 - f)
    else:
        b = math.expm1(k)
        progress = np.log1p(b * f) / k
        gravity = 9.81/(4*b) * (progress*(2+b) - f*(2+b*f))
        lift = .5*(g-9.81)*(k/b)**2 * progress*(1-progress)
        curve = gravity + lift
    height = start[2] * (1-progress) + RADIUS * progress + duration**2 * curve
    # Allow small lateral curvature in the horizontal plane. The deflection
    # is zero at both measured ends. This coefficient cannot identify spin.
    perp = np.array([-delta[1], delta[0]])
    bow = (.5*bend*length*progress*(1-progress))[:, None]*perp
    return np.column_stack((start[:2] + progress[:, None] * delta + bow, height))


def _jacobian(q, samples, end, duration, camera, sigma, dt):
    """Derivative of the image residuals and priors for a flight.

    Columns are x0, y0, z0, drag, initial effective gravity, clock shift
    and lateral curvature. The endpoint and the observation times are fixed.
    """
    drag, g, shift, bend = q[3:]
    span = duration + shift
    delta = end - q[:2]
    length = np.linalg.norm(delta)
    k = drag * length
    b = math.expm1(k)
    f = samples[:, :1] / span
    p = np.log1p(b*f)/k
    h = p*(1-p)
    # Independent derivatives broadcast over the sample dimension.
    I = np.eye(7)
    dl = -(delta @ I[:2])/length
    dk = drag*dl + length*I[3]
    db = (1+b)*dk
    df = (-f/span)*I[5]
    dp = ((f*db + b*df)/(1+b*f)-p*dk)/k
    dh = (1-2*p)*dp
    bow = .5*bend*length*h
    dbow = .5*(h*(length*I[6]+bend*dl) + bend*length*dh)
    dx = (1-p)*I[0] + delta[0]*dp - delta[1]*dbow + bow*I[1]
    dy = (1-p)*I[1] + delta[1]*dp + delta[0]*dbow - bow*I[0]
    dcurve = (9.81/4)*((2/b+1)*dp - (2/b+2*f)*df - 2*(p-f)/b**2*db)
    dcurve += .5*(k/b)**2*(h*I[4] + (g-9.81)*(dh + 2*h*(dk/k - db/b)))
    xyz = _arc(q[:3], end, span, f[:, 0], drag, g, bend)
    rise = xyz[:, 2:3] - q[2]*(1-p) - RADIUS*p
    dz = (1-p)*I[2] + (RADIUS-q[2])*dp + span**2*dcurve + 2*rise/span*I[5]
    matrix = np.asarray(camera)
    uvw = xyz @ matrix[:, :3].T + matrix[:, 3]
    uv = uvw[:, :2] / uvw[:, 2:]
    jac = matrix[:, :3] @ np.stack((dx, dy, dz), axis=1)
    image = (jac[:, :2] - uv[:, :, None]*jac[:, 2:]) / (sigma*uvw[:, 2:, None])
    prior = I[[1,3,4,5,6]] / np.array([.5,.005,4,dt,.002])[:,None]
    return np.vstack((image.reshape(-1, 7), prior))


def ground_shift(h, pixel, sigma):
    """Local shifts along each court axis for +/- sigma on each image axis.

    The largest Euclidean shift is retained separately. Depth uncertainty
    need not change a left/right label, or vice versa. These are scenarios
    for sensitivity analysis, not a confidence interval.
    """
    centre = ground(h, pixel)
    if centre is None:
        return None, None
    edge = [ground(h, np.array(pixel) + sigma * offset)
            for offset in np.vstack((np.eye(2), -np.eye(2)))]
    if any(p is None for p in edge):
        return None, None
    offsets = np.array(edge) - centre
    return float(np.max(np.linalg.norm(offsets, axis=1))), np.abs(offsets).max(axis=0).tolist()


def ground_error(h, pixel, sigma):
    return ground_shift(h, pixel, sigma)[0]


def _solve(camera, samples, end, duration, sign, depth, sigma, dt, reverse=False, *, fixed_clock=False):
    from scipy.optimize import least_squares

    # A reversed trace runs from the next strike to a known bounce.
    # Horizontal drag changes sign. The ends stay on the same side.
    drag_prior = -.02 if reverse else .02
    # Fit effective acceleration and drag as nuisance parameters with shallow
    # priors. Keep the independent depth cue outside the airborne pixels.
    def residual(q):
        start = q[:3]
        drag, gravity, shift, bend = q[3:]
        xyz = _arc(start, end, duration + shift, samples[:, 0] / (duration + shift), drag, gravity, bend)
        pixels = (project(camera, xyz) - samples[:, 1:]).ravel() / sigma
        return np.r_[pixels, (q[1] - depth)/.5, (drag-drag_prior)/.005,
                     (gravity-9.81)/4, shift/dt, bend/.002]

    def jacobian(q):
        return _jacobian(q, samples, end, duration, camera, sigma, dt)

    initial = np.array([0, depth, 1.2, drag_prior, 9.81, 0, 0])
    low = np.array([-13, depth-1.2, .08, -.04 if reverse else .007, .5, -dt, -.008])
    high = np.array([13, depth+1.2, 4.2, -.007 if reverse else .04, 28, dt, .008])
    # Rebounds and contact-anchored drawings vary timing in separate
    # sensitivity trials. Keep the normal measurement fit unchanged.
    pinned = reverse or fixed_clock
    active = np.arange(7) != 5 if pinned else np.ones(7, dtype=bool)

    def expand(x):
        if not pinned:
            return x
        q = initial.copy()
        q[active] = x
        return q

    fit = least_squares(lambda x: residual(expand(x)), initial[active], max_nfev=60,
                        bounds=(low[active], high[active]),
                        jac=(lambda x: jacobian(expand(x))[:, active]) if pinned else jacobian,
                        loss='soft_l1', f_scale=2, x_scale='jac')
    q = expand(fit.x)
    if (not fit.success or fit.active_mask[:3].any() or
            q[1] * sign >= 0 or end[1] * sign * (-1 if reverse else 1) <= 0):
        raise ValueError('Unstable or wrong direction')
    return q[:3], *q[3:5], duration + q[5], q[6]


def _crossing(start, end, duration, drag, gravity, support, bend):
    delta = end - start[:2]
    length = np.linalg.norm(delta)
    k = drag * length
    # Solve y(p)=0 in normalized horizontal progress. The rationalized
    # root also works for straight flights. Require forward motion.
    ratio = -start[1]/delta[1]
    u = .5*bend*length*delta[0]/delta[1]
    if abs(u) >= 1 or not 0 < ratio < 1:
        raise ValueError('Unstable net crossing')
    fraction = 2*ratio / (1+u + math.sqrt((1+u)**2 - 4*u*ratio))
    when = math.expm1(k*fraction)/math.expm1(k) if k > 1e-6 else fraction
    x, _, z = _arc(start, end, duration, [when], drag, gravity, bend)[0]
    if abs(x) > support:
        raise ValueError('Outside net supports')
    # Approximate sag between strap and chosen supports. Clearance is ball bottom.
    return float(when * duration), float(z - RADIUS - (.914 + .156 * (x / support)**2))


def flight_shape(start, end, duration, drag, g, bend):
    """Signed mid-chord differences in metres, at half the horizontal progress.

    Compare against the *same* drag, times and endpoints with zero lift and
    bend. Positive is above that reference or to the hitter's left facing
    along the chord. No inversion from these differences to ball rotation.
    """
    distance = float(np.linalg.norm(np.asarray(end) - start[:2]))
    k = drag * distance
    scale = k / math.expm1(k) if abs(k) > 1e-6 else 1.
    return (g - 9.81) * (duration * scale)**2 / 8, bend * distance**2 / 8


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
    # Retain raw observations in the record. Points in either impact
    # bracket cannot be evidence for an uninterrupted flight in every trial.
    dt = shot['timingError']
    keep = (samples[:,0] > dt+1e-7) & (samples[:,0] < duration-dt-1e-7)
    samples = samples[keep]
    if not (.15 <= duration <= 2.5 and len(samples)>=8 and samples[0, 0] <= .18 * duration and
            .8 * duration <= samples[-1, 0] < duration and dt < .12 * duration):
        return {'reason': 'span'}
    sigma = max(shot['pixelError'], calibration['rmsPx'], calibration['verticalPx'], 1.)
    end = ground(calibration['H'], bounce[1:])
    if end is None:
        return {'reason': 'bounce'}
    sign = 1 if shot['end'] == 'near' else -1
    support = landmarks(supports)['rightTop'][0]
    feet = shot.get('feet')
    anchor = ground(calibration['H'], feet)
    prior = shot.get('serveDepth')
    if prior:
        # An airborne server has no observable foot on the court plane.
        # This explicit depth scenario never becomes a player position.
        if feet or shot.get('phase') != 'serve' or not shot.get('contactPx'):
            return {'reason': 'depth'}
        depth = -sign*prior['m']
        offsets = [-sign*(m-prior['m']) for m in prior['range']]
    elif anchor is None or abs(anchor[1]) > 22 or anchor[1] * sign >= 0:
        return {'reason': 'depth'}
    else:
        depth, offsets = anchor[1], [-.7,.7]
    if (abs(depth-end[1]) < 1.5 or end[1]*sign <= 0 or
            (not prior and (ground_error(calibration['H'], feet, sigma) or 99) > .85) or
            (ground_error(calibration['H'], bounce[1:], sigma) or 99) > .65):
        return {'reason': 'unstable'}
    try:
        end = np.array(end)
        train = np.arange(len(samples)) % 3 != 1
        geometry = (end, duration, sign, depth, sigma, dt)
        sub, d, g, span, b = _solve(camera, samples[train], *geometry)
        predicted = project(camera, _arc(sub, end, span, samples[~train, 0] / span, d, g, b))
        held = float(np.sqrt(np.mean(np.sum((predicted - samples[~train, 1:])**2, axis=1))))
        start, drag, gravity, span, bend = _solve(camera, samples, *geometry)
        predicted = project(camera, _arc(start, end, span, samples[:, 0] / span, drag, gravity, bend))
        errors = np.linalg.norm(predicted - samples[:, 1:], axis=1)
        rms = float(np.sqrt(np.mean(errors**2)))
        limit = min(2.5 * sigma, calibration['tolerancePx'])
        diagnostics = dict(holdoutPx=held, rmsPx=rms, samplesUsed=len(samples),
                           depthSource='serveDepth' if prior else 'feet')
        if held > limit or rms > limit or errors.max() > 3 * limit:
            return dict(reason='residual', **diagnostics)
        if prior and not prior['range'][0] <= abs(start[1]) <= prior['range'][1]:
            return dict(reason='depth', **diagnostics)
        crossing, margin = _crossing(start, end, span, drag, gravity, support, bend)
        heights, margins = [float(start[2])], [margin]
        contact_x = [float(start[0])]
        shapes = [flight_shape(start, end, span, drag, gravity, bend)]
        # One-at-a-time sensitivity, not a statistical confidence interval.
        for direction, perturbation in zip((-1,1),offsets):
            for shift, offset, clock in [(direction*sigma, 0, 0),
                                         (0, perturbation, 0), (0, 0, direction*dt)]:
                target = ground(calibration['H'], [bounce[1], bounce[2] + shift])
                if target is None:
                    return dict(reason='unstable', **diagnostics)
                varied = samples.copy()
                varied[:, 0] -= clock
                q, d, g, length, b = _solve(camera, varied, np.array(target), duration - clock,
                                          sign, depth+offset, sigma, dt)
                heights.append(float(q[2]))
                contact_x.append(float(q[0]))
                margins.append(_crossing(q, target, length, d, g, support, b)[1])
                shapes.append(flight_shape(q, target, length, d, g, b))
            # Systematic vertical scale error: shift all top observations
            # together. Refit the entire flight under the perturbed projection.
            xyz = np.asarray([p for name, p in landmarks(supports).items() if name.endswith('Top')])
            alt_pixels = project(camera, xyz) + [0., direction * sigma]
            alt = _vertical(np.asarray(calibration['H']), xyz, alt_pixels)
            q, d, g, length, b = _solve(alt, samples, *geometry)
            heights.append(float(q[2]))
            contact_x.append(float(q[0]))
            margins.append(_crossing(q, end, length, d, g, support, b)[1])
            shapes.append(flight_shape(q, end, length, d, g, b))
        ranges = dict(heightRange=[min(heights), max(heights)], marginRange=[min(margins), max(margins)],
                      contactXRange=[min(contact_x),max(contact_x)])
        if min(margins) <= 0 or np.ptp(margins) > .8 or np.ptp(heights) > 1.2:
            return dict(reason='unstable', **diagnostics)
        f = np.linspace(0, 1, 49)
        path = _arc(start, end, span, f, drag, gravity, bend)
        xyz = np.column_stack((shot['t'] + f * span, path))
        shape = {k: [min(values), values[0], max(values)]
                 for k, values in zip(('liftM', 'bowM'), zip(*shapes))}
        return dict(reason=None, method='conditional-arc/v3', path=xyz.tolist(),
                    shape=shape,
                    contact=start.tolist(), crossing=shot['t'] + crossing, clearance=margin,
                    dragPerM=float(drag), lateralCurvature=float(bend), initialEffectiveGravity=float(gravity),
                    **diagnostics, **ranges)
    except ImportError:
        return {'reason': 'scipy'}
    except (ValueError, FloatingPointError, np.linalg.LinAlgError):
        return {'reason': 'unstable'}


def rebound_fit(shot, reply, calibration, supports):
    """A peak must lie between actual samples, before the returner's swing.

    Run the same flight model backwards, from reply to known floor contact.
    The opposite sign of drag accounts for the reversed clock. As in the
    original fit, the effective acceleration and lateral curvature are
    nuisance parameters. Never propagate a path through the bounce.
    """
    if (
        shot.get('result') != 'in'
        or 'secondBounce' in shot
        or not reply
        or reply.get('status') != 'reviewed'
        or reply.get('viewId') != shot.get('viewId')
        or reply.get('form') == 'volley'
        or not reply.get('contactPx')
        or not reply.get('feet')
    ):
        return {'reason': 'reply'}
    if any(
        s.get('clock') != 'source'
        or not s.get('timingError')
        or not s.get('pixelError')
        or not s.get('clockEvidence')
        for s in (shot, reply)
    ):
        return {'reason': 'clock'}
    camera = calibration.get('camera')
    if camera is None:
        return {'reason': 'camera'}
    bounce = shot.get('bounce')
    if not bounce or len(shot.get('afterBounce', [])) < 7:
        return {'reason': 'samples'}
    dt = max(shot['timingError'], reply['timingError'])
    duration = reply['t'] - bounce[0]
    # Increasing time in the reverse solve. Sample times are always stored
    # in the original (forward) clock.
    dots = np.array(shot['afterBounce'][::-1], dtype=float)
    dots[:, 0] = reply['t'] - dots[:, 0]
    if not (
        0.16 <= duration <= 1.6
        and dt < 0.12 * duration
        and dt < dots[0, 0] <= 0.25 * duration
        and 0.75 * duration <= dots[-1, 0] < duration - dt
    ):
        return {'reason': 'span'}
    h = calibration['H']
    sigma = max(
        shot['pixelError'], reply['pixelError'], calibration['rmsPx'], calibration['verticalPx'], 1.0
    )
    anchor = ground(h, reply['feet'])
    end = ground(h, bounce[1:])
    sign = 1 if reply['end'] == 'near' else -1
    if (
        anchor is None
        or end is None
        or abs(anchor[1]) > 22
        or anchor[1] * sign >= 0
        or end[1] * sign >= 0
        or (end[1] - anchor[1]) * sign < 0.75
        or (ground_error(h, reply['feet'], sigma) or 99) > 0.85
        or (ground_error(h, bounce[1:], sigma) or 99) > 0.65
    ):
        return {'reason': 'unstable'}
    end = np.array(end)
    depth = anchor[1]
    limit = min(2.5 * sigma, calibration['tolerancePx'])

    def solve(cam, track, target, y, clock, shift=0.0):
        return _solve(cam, track, target, duration - clock - shift, sign, y, sigma, dt, reverse=True)

    def check(cam, track, target, y, clock, shift=0.0, record=False):
        start, drag, g, span, bend = solve(cam, track, target, y, clock, shift)
        length = np.linalg.norm(start[:2] - target)
        if (start[1] - target[1]) * sign > -0.15 or not 1 < length / span < 60:
            raise ValueError('Stationary or wrong side of bounce')
        scale = drag * length
        # Exclude trajectories with a second, non-physical turning point.
        if g <= 9.81 * (1 - math.exp(2 * scale)):
            raise ValueError('Non-concave')
        f = np.linspace(0, 1, 129)
        curve = _arc(start, target, span, f, drag, g, bend)
        z = curve[:, 2]
        peak = int(z.argmax())
        now = reply['t'] - clock - span * f[peak]
        layout = {}
        if record:
            expected = _arc(start, target, span, track[:, 0] / span, drag, g, bend)
            errors = np.linalg.norm(project(cam, expected) - track[:, 1:], axis=1)
            rms = float(np.sqrt(np.mean(errors**2)))
            if rms > limit or errors.max() > 3 * limit:
                return {'reason': 'residual'}
            # Compare the contact mark withheld from the solve. Allow a
            # small timing discrepancy along the direction of motion.
            contact = project(cam, curve[:2])
            allowance = (
                3 * math.hypot(sigma, rms) + dt * np.linalg.norm(contact[1] - contact[0]) * 128 / span
            )
            if np.linalg.norm(contact[0] - reply['contactPx']) > allowance:
                return {'reason': 'contact'}
            layout = dict(rmsPx=rms, endpointPx=float(np.linalg.norm(contact[0] - reply['contactPx'])))
        # Report only rises that are still clear at impact across trials.
        # They have no observed apex, so issue no height or extrapolated path.
        if peak == 0 and (z[0] - z[1]) * 128 / span > 0.8:
            return dict(stage='rising', **layout)
        if not (
            0 < peak < 128
            and shot['afterBounce'][0][0] + dt < now < shot['afterBounce'][-1][0] - dt
            and z[peak] > z[0] + 0.012
        ):
            return {'reason': 'edge'}
        if record:
            # A depth mistake displaces the estimated hit point along its
            # viewing ray. Limit the implied change in peak for a 1 m reach,
            # scaling by horizontal progress from the known floor contact.
            centre = -np.linalg.solve(np.asarray(cam)[:, :3], np.asarray(cam)[:, 3])
            if abs(centre[1] - start[1]) < 0.25:
                return {'reason': 'depth'}
            reach = abs((centre[2] - start[2]) / (centre[1] - start[1]))
            progress = math.log1p(math.expm1(scale) * f[peak]) / scale
            sensitivity = float(reach * (1 - progress))
            if sensitivity > 0.16:
                return {'reason': 'depth'}
            layout['reachPerM'] = sensitivity
            layout['point'] = curve[peak].tolist()
            steps = np.unique(np.r_[np.arange(0, 129, 4), peak])[::-1]
            stamps = reply['t'] - span * f[steps]
            stamps[0] = bounce[0]
            layout['path'] = np.column_stack((stamps, curve[steps])).tolist()
        return dict(stage='apex', t=now, m=float(z[peak]), **layout)

    try:
        train = np.arange(len(dots)) % 3 != 1
        start, drag, g, span, bend = solve(camera, dots[train], end, depth, 0)
        predicted = project(camera, _arc(start, end, span, dots[~train, 0] / span, drag, g, bend))
        held = float(np.sqrt(np.mean(np.sum((predicted - dots[~train, 1:]) ** 2, axis=1))))
        if held > limit:
            return dict(reason='residual', holdoutPx=held)
        nominal = check(camera, dots, end, depth, 0, record=True)
        if 'reason' in nominal:
            return nominal
        # These are separate sensitivity checks, never a confidence interval.
        trials = [nominal]
        for direction in (-1, 1):
            offset = direction * sigma
            target = ground(h, [bounce[1], bounce[2] + offset])
            if target is None:
                return {'reason': 'unstable'}
            xyz = np.asarray([p for k, p in landmarks(supports).items() if k.endswith('Top')])
            alt = _vertical(np.asarray(h), xyz, project(camera, xyz) + [0, offset])
            for cam, b, y, clock, shift in (
                (camera, np.asarray(target), depth, 0, 0),
                (camera, end, depth + direction * 0.7, 0, 0),
                (camera, end, depth, direction * dt, 0),
                (camera, end, depth, 0, direction * dt),
                (alt, end, depth, 0, 0),
            ):
                varied = dots.copy()
                varied[:, 0] -= clock
                row = check(cam, varied, b, y, clock, shift)
                if row.get('stage') != nominal['stage']:
                    return {'reason': 'unstable'}
                trials.append(row)
        if nominal['stage'] == 'apex':
            heights = [r['m'] for r in trials]
            times = [r['t'] for r in trials]
            if np.ptp(heights) > 0.32 or np.ptp(times) > 0.12:
                return {'reason': 'unstable'}
            nominal.update(heightRange=[min(heights), max(heights)], timeRange=[min(times), max(times)])
        return dict(reason=None, method='conditional-rebound/v1', holdoutPx=held, **nominal)
    except ImportError:
        return {'reason': 'scipy'}
    except (ValueError, FloatingPointError, np.linalg.LinAlgError):
        return {'reason': 'unstable'}
