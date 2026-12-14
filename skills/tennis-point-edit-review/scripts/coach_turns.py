"""Optional local review cues from an existing run of image-space observations.

The two hypotheses are a velocity change consistent with floor contact and a
reversal consistent with a hit. Neither one certifies an event. No image input,
interpolated ball coordinates, inference weights, audio or player poses required.
"""
import math
import numpy as np


def _transition(t, xy):
    # Two straight segments share the candidate time and position. Compare the
    # fit with a smooth quadratic that can already explain an ordinary apex.
    def supported(u):
        return (u < 0).sum() >= 2 and (u > 0).sum() >= 2 and max(np.diff(u)) <= .11

    if not supported(t):
        return None
    hinge = np.c_[np.ones(len(t)), t, np.maximum(0., t)]
    smooth = np.c_[np.ones(len(t)), t, t*t]
    keep = np.ones(len(t), dtype=bool)

    def fit(base):
        coef = np.linalg.lstsq(base[keep], xy[keep], rcond=None)[0]
        return coef, np.linalg.norm(base @ coef - xy, axis=1)

    q, err = fit(hinge)
    bound = max(10., 4*np.median(err))
    if err.max() > bound:
        keep = err < bound
        if not supported(t[keep]):
            return None
        q, err = fit(hinge)
    _, baseline = fit(smooth)
    residual = np.median(err)
    ratio = (np.median(baseline)+1)/(residual+1)
    a, b = q[1], q[1]+q[2]
    v1, v2, delta = (np.linalg.norm(z) for z in (a,b,q[2]))
    # Velocities are pixels/s at an equivalent image width of 1920 pixels.
    # These conservative review heuristics are not calibrated probabilities.
    strength = .08*delta/(residual+1)
    if (ratio < 1.04 or residual > 25 or strength < 7 or not 200 <= delta <= 8800
            or max(v1,v2) > 4600 or min(v1,v2) < max(55,.18*max(v1,v2))):
        return None
    cosine = a @ b/(v1*v2)
    if cosine > .94 and delta < .45*max(v1,v2):
        return None
    dx, dy = abs(b[0]-a[0]), a[1]-b[1]
    if (a[1] > -150 and (b[1] < 200 or b[1] < .3*a[1]) and dy > .70*delta
            and (a[0]*b[0] >= 0 or dx < .34*dy) and dx < .65*max(abs(a[0]),dy)):
        kind = 'bounce'
    elif cosine < -.12 and (dx > 120 or dy < 0):
        kind = 'hit'
    else:
        return None
    return kind, float(strength*min(ratio,1.8))


def turns(samples, width, height):
    """[seconds, u, v] in one fixed view. Keep missing samples as [t, null, null]."""
    if not (isinstance(samples, list) and 2 <= len(samples) <= 10000 and
            all(isinstance(p, (list,tuple)) and len(p) == 3 for p in samples)):
        raise ValueError('Provide 2 to 10,000 timed observations in one view')

    def number(v):
        return type(v) in (int, float) and math.isfinite(v)

    for t,x,y in samples:
        if not (number(t) and t >= 0 and ((x is None and y is None) or
                (number(x) and number(y) and 0 <= x <= width and 0 <= y <= height))):
            raise ValueError('Expected observation [seconds,x,y] or [seconds,null,null]')
    times = np.array([p[0] for p in samples], dtype=float)
    if min(np.diff(times)) <= 0 or times[-1]-times[0] > 60:
        raise ValueError('Use increasing sample times and a window of at most 60 seconds')
    cadence = float(np.median(np.diff(times)))
    if not 1/241 <= cadence <= .06:
        raise ValueError('Use dense camera timestamps and leave missing centres blank')
    radius = max(4, round(.12/cadence))
    points = np.asarray([p[1:] for p in samples], dtype=float) * (1920/width)
    real = np.isfinite(points[:,0])
    candidates = []
    for i in range(2, len(samples)-2):
        lo, hi = max(0,i-radius), min(len(samples),i+radius+1)
        support = np.flatnonzero(real[lo:hi])+lo
        if len(support) < max(6,radius+1):
            continue
        change = _transition(times[support]-times[i], points[support])
        if change is None:
            continue
        kind, rank = change
        candidates.append(dict(t=samples[i][0], index=i, kind=kind, status='candidate',
                               rank=rank, observed=bool(real[i]),
                               window=[samples[k][0] for k in (support[0],support[-1])]))
    # Prefer the strongest explanation in each short neighbourhood. This can
    # suppress a half volley. Always recheck rapid exchanges in the video.
    chosen = []
    for c in sorted(candidates, key=lambda a: -a['rank']):
        if all(abs(p['t']-c['t']) > .20+1e-7 for p in chosen):
            chosen.append(c)
    return sorted(chosen, key=lambda a: a['t'])
