"""Conditional drawing for local playback. Never returned to the match or charting pipeline.

Some courts have enough image evidence for a plausible arc but too much
depth uncertainty for a measured position. Test *the rendering* against the
source, its hidden observations and alternate camera/depth/timing scenarios.
No shot class, landing category or winner supplies a path.
"""

import math

import numpy as np

from coach_geometry import (
    RADIUS,
    _arc,
    _crossing,
    _solve,
    _vertical,
    ground,
    ground_shift,
    landmarks,
    project,
)


def stance(mark, end, cal, sigma):
    """A broad, same-half floor estimate for rendering. Never infer eye position from the ball."""
    if not mark:
        return None
    error, _ = ground_shift(cal["H"], mark, sigma)
    floor = ground(cal["H"], mark)
    if not floor or error is None or error > 1.5 or abs(floor[0]) > 10 or not error < end * floor[1] <= 20:
        return None
    return dict(xyM=[round(float(v), 3) for v in floor], shiftM=math.ceil(1000 * error) / 1000)


def estimate(s, derived, view, cal, clock):
    """Require independently marked depth, launch pixel, flight and landing."""
    if (
        not s.get("fit")
        or s.get("gap")
        or s.get("confidence") not in ("medium", "high")
        or s.get("netTouch") in ("cord", "possibleCord")
        or s.get("miss") == "net"
        or derived["flight"].get("reason") not in ("span", "unstable")
        or not s.get("track")
        or not s.get("timingError")
        or not s.get("contactPx")
        or not s.get("bounce")
        or not {"contact", "bounce"} <= derived.get("regions", {}).keys()
        or derived.get("bounceStatus") == "conflict"
        or derived.get("feetStatus") == "conflict"
    ):
        return None
    duration = s["bounce"][0] - s["t"]
    dt = s["timingError"]
    if not (
        0.2 <= duration <= 2.5
        and dt <= min(0.09, 0.1 * duration)
        and view["start"] <= s["t"] - dt
        and s["bounce"][0] + dt < view["stop"]
    ):
        return None
    obs = np.array(s["track"], dtype=float)
    obs[:, 0] -= s["t"]
    obs = obs[(obs[:, 0] > dt) & (obs[:, 0] < duration - dt)]
    if (
        len(obs) < 12
        or obs[0, 0] > 0.3 * duration
        or obs[-1, 0] < 0.7 * duration
        or np.diff(np.r_[0, obs[:, 0], duration]).max() > min(0.4, 0.33 * duration)
    ):
        return None
    # Bound sensitivity in metres as well as pixels. The experimental
    # branch cannot reuse a prior fit rejected for a contradictory mark.
    camera, h = np.asarray(cal["camera"]), np.asarray(cal["H"])
    sigma = max(s["pixelError"], cal["rmsPx"], cal["verticalPx"], 1.0)
    target = s["bounce"][1:]
    landing = ground(h, target)
    if landing is None:
        return None
    end = np.asarray(landing)
    sign = 1 if s["end"] == "near" else -1
    prior = s.get("serveDepth")
    feet = None if prior else ground(h, s.get("feet"))
    if not prior and not feet:
        return None
    depth = -sign * prior["m"] if prior else feet[1]
    if prior:
        depth_error = max(abs(y - prior["m"]) for y in prior["range"])
    else:
        shift, _ = ground_shift(h, s["feet"], sigma)
        if shift is None:
            return None
        depth_error = max(0.7, shift)
    landing_error, _ = ground_shift(h, target, sigma)
    if (
        not 1 < -sign * depth <= 20
        or not depth_error < abs(depth)
        or depth_error > 2.8
        or landing_error is None
        or not landing_error < sign * end[1] <= 20
        or landing_error > 2.1
    ):
        return None
    controls = landmarks(view["supports"])
    support = controls["rightTop"][0]
    top = np.asarray([xyz for k, xyz in controls.items() if k.endswith("Top")])
    # Choose the constraints before looking at fit errors. Two separate
    # checks on the contact and short net trace let us use the marked
    # strike as one observation on a fixed clock. Keep every third flying
    # observation out of training, and never retry a failed test.
    height = derived.get("impactInterval")
    net = derived.get("netInterval")
    anchored = bool(height and net and not prior)
    values = []
    limit = min(2 * sigma, cal["tolerancePx"])

    def fit(cam, samples, dest, plane, shift=0.0, holdout=None):
        changed = samples.copy()
        changed[:, 0] -= shift
        span = duration - shift
        if anchored:
            changed = np.vstack(([0.0, *s["contactPx"]], changed))
        start, drag, gravity, _, bend = _solve(
            cam, changed, dest, span, sign, plane, sigma, dt, fixed_clock=anchored
        )
        if not 0.1 < start[2] < 4.2 or (feet and abs(start[0] - feet[0]) > 2.2):
            raise ValueError("Unreachable contact")
        crossing, margin = _crossing(start, dest, span, drag, gravity, support, bend)
        if not 0.0 < margin < 9:
            raise ValueError("Net conflict")
        values.append([start[0], start[2], margin])
        if holdout is None:
            return
        if anchored and not (
            height[0] <= start[2] <= height[1]
            and net["margin"][0] <= margin <= net["margin"][1]
            and net["window"][0] <= crossing <= net["window"][1]
        ):
            raise ValueError("Contact or net observations disagree")
        actual = _arc(start, dest, span, holdout[:, 0] / span, drag, gravity, bend)
        error = np.linalg.norm(project(cam, actual) - holdout[:, 1:], axis=1)
        rms = float(np.sqrt(np.mean(error**2)))
        contact = math.dist(project(cam, [start])[0], s["contactPx"])
        if rms > limit or error.max() > 3 * limit or contact > 3 * sigma:
            raise ValueError("Image check failed")
        return start, drag, gravity, bend, rms

    train = np.arange(len(obs)) % 3 != 1
    *_, held = fit(camera, obs[train], end, depth, holdout=obs[~train])
    start, drag, gravity, bend, rms = fit(camera, obs, end, depth, holdout=obs)
    if prior and not prior["range"][0] <= abs(start[1]) <= prior["range"][1]:
        return None
    for direction in (-1, 1):
        alt = _vertical(h, top, project(camera, top) + [0.0, direction * sigma])
        varied = ground(h, [target[0], target[1] + direction * sigma])
        if not varied:
            return None
        fit(camera, obs, np.asarray(varied), depth)
        fit(camera, obs, end, depth + direction * depth_error)
        fit(camera, obs, end, depth, direction * dt)
        fit(alt, obs, end, depth)
    x_range, height_range, net_range = np.ptp(values, axis=0)
    if x_range > 1.6 or height_range > 1.2 or net_range > 0.8:
        return None
    f = np.linspace(0, 1, math.ceil(duration / 0.05) + 1)
    xyz = _arc(start, end, duration, f, drag, gravity, bend)
    if (
        not np.all(np.isfinite(xyz))
        or np.any(np.abs(xyz[:, :2]) > 22)
        or xyz[:, 2].min() < RADIUS - 1e-6
        or xyz[:, 2].max() > 12
        or np.any(np.diff(xyz[:, 1]) * sign <= 0)
        or np.max(np.linalg.norm(np.diff(xyz, axis=0), axis=1)) > 76 * duration / (len(f) - 1)
    ):
        return None
    samples = [
        [clock.event(s["t"] + float(u) * duration, True), *(round(float(v), 3) for v in p)]
        for u, p in zip(f, xyz)
    ]
    samples[-1][0] = clock.event(s["bounce"][0], True)
    return dict(
        samples=samples,
        observations=len(obs),
        heldPx=round(held, 3),
        rmsPx=round(rms, 3),
        depthShiftM=math.ceil(1000 * depth_error) / 1000,
        landingShiftM=math.ceil(1000 * landing_error) / 1000,
    )


def local_projection(s, derived, shot, view, cal, clock):
    if (
        cal.get("status") != "spatial"
        or not s.get("pixelError")
        or not s.get("clockEvidence")
        or s.get("clock") != "source"
        or s["status"] != "reviewed"
    ):
        return None
    sigma = max(s["pixelError"], cal["rmsPx"], 1.0)
    sign = -1 if s["end"] == "near" else 1
    try:
        feet = None if shot["feetM"] else stance(s.get("feet"), sign, cal, sigma)
        other = None if shot["opponentM"] else stance(s.get("opponent"), -sign, cal, sigma)
    except (ValueError, FloatingPointError, np.linalg.LinAlgError):
        return None
    try:
        arc = None if shot["track"] else estimate(s, derived, view, cal, clock)
    except (ImportError, ValueError, FloatingPointError, OverflowError, np.linalg.LinAlgError):
        arc = None
    if not (arc or feet or other):
        return None
    return dict(feet=feet, opponent=other, arc=arc)
