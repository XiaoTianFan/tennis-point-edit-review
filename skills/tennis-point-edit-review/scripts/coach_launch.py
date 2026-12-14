"""Build a reviewable route A case from source-bound coaching observations.

This helper never writes a shot, treats a fit as a radar reading or uses a
recorded speed to choose its parameters. It covers the uninterrupted flight
to a first court bounce. Net impacts use the separate first-net workflow.
"""

import math

import numpy as np

from coach_geometry import RADIUS, _vertical, ground, ground_error, landmarks, project
from coach_record import check, digest, keyed, label, number, speed_stamp
from launch_speed import flight
from speed_evidence import estimate_endpoint, parameter


def hit_at_depth(camera, pixel, signed_y):
    """Intersect the calibrated viewing ray with a vertical plane at y."""
    p = np.asarray(camera)
    q = p[:2] - p[2] * np.asarray(pixel)[:, None]
    x, z = np.linalg.solve(q[:, [0, 2]], -q[:, 3] - q[:, 1] * signed_y)
    xyz = [float(x), signed_y, float(z)]
    check(
        math.dist(project(camera, xyz)[0], pixel) < 1e-4 and z > RADIUS,
        "Impact ray outside the camera or below the surface",
    )
    return xyz


def geometry(s, cal, supports, depth):
    """Estimate a central launch position. Keep the end-point assumptions visible."""
    camera = cal["camera"]
    check(
        camera and cal["H"] and cal["status"] == "spatial",
        "Confirm a fixed court and both supports plus strap",
    )
    check(
        s.get("contactPx") and s.get("bounce") and s.get("pixelError"),
        "Mark contact, first bounce and pixel error",
    )
    sigma = max(s["pixelError"], cal["rmsPx"], cal["verticalPx"], 1.0)
    sign = -1 if s["end"] == "near" else 1
    contact = s["contactPx"]
    landing = s["bounce"][1:]
    impact_error = ground_error(cal["H"], landing, sigma)
    check(
        impact_error is not None and impact_error <= 0.65, "Unstable first bounce under pixel perturbations"
    )
    y = sign * depth["m"]
    start = hit_at_depth(camera, contact, y)
    end = ground(cal["H"], landing)
    check(end and end[1] * sign < 0, "Serve must cross to the opposite half")
    control = np.asarray([xyz for k, xyz in landmarks(supports).items() if k.endswith("Top")])
    # Coherent vertical error of the net reference. Never feed flight pixels
    # back into the court calibration to improve a speed estimate.
    cameras = [camera] + [
        _vertical(np.asarray(cal["H"]), control, project(camera, control) + [0.0, v * sigma]) for v in (-1, 1)
    ]
    offsets = sigma * np.vstack((np.zeros(2), np.eye(2), -np.eye(2)))
    heights = [start[2]]
    distances = [math.dist(start[:2], end)]
    for cam in cameras:
        for value in [depth["m"], *depth["range"]]:
            for px in contact + offsets:
                xyz = hit_at_depth(cam, px, sign * value)
                heights.append(xyz[2])
                for delta in offsets:
                    pos = ground(cal["H"], landing + delta)
                    check(pos and pos[1] * sign < 0, "Landing unstable under perturbation")
                    distances.append(math.dist(xyz[:2], pos))
    check(min(distances) > 0 and np.ptp(heights) <= 1.2, "Unstable metric contact geometry")

    def envelope(values):
        return dict(
            value=values[0],
            range=[min(values), max(values)],
            basis="Depth, contact and landing pixels, shared net height shift. See geometry.",
        )

    return dict(
        contact=start,
        bounce=end,
        pixelShift=sigma,
        bounceSensitivity=impact_error,
        depth=depth,
        horizontalDistanceMetres=envelope(distances),
        contactHeightMetres=envelope(heights),
    )


def crossing(geo, seconds, velocity, drag, lift, supports):
    """Check the central 2D launch solution against a clean crossing."""
    x, y, z = geo["contact"]
    left, far = geo["bounce"]
    frac = y / (y - far)
    post = landmarks(supports)["rightTop"][0]
    net_x = x + (left - x) * frac
    check(abs(net_x) <= post, "Crossing outside the supported net")
    target = geo["horizontalDistanceMetres"]["value"] * frac
    t = seconds * frac
    for _ in range(9):
        d, h, u, _ = flight(*velocity, z, t, drag=drag, lift=lift)
        if abs(d - target) < 1e-5:
            margin = h - RADIUS - (0.914 + 0.156 * (net_x / post) ** 2)
            return dict(secondsAfterContact=t, netX=net_x, clearanceM=margin)
        check(u > 0, "Non-forward flight")
        t += (target - d) / u
        check(0 < t < seconds, "Inconsistent net timing")
    raise ValueError("Net crossing did not converge")


def endpoint(s, view, cal, case):
    """A same-ball, first-bounce audit. No fitting through a deflection."""
    check(
        s["status"] == "reviewed"
        and s["phase"] == "serve"
        and s["result"] != "let"
        and s.get("netTouch") == "clear"
        and s.get("miss") != "net",
        "Review a real serve and confirm an uninterrupted flight. A let needs the first net impact.",
    )
    check(
        s.get("clock") == "source" and label(s.get("clockEvidence")) and s.get("timingError"),
        "Review source timing and state the error",
    )
    check(
        isinstance(case, dict)
        and case.get("shotId") == s["id"]
        and case.get("ballIdentityVerified") is True
        and case.get("crossesEarlierCollision") is False
        and all(label(case.get(k)) for k in ("contact", "firstBounce", "continuity")),
        "Supply shot-specific contact, first bounce and same-ball continuity evidence",
    )
    depth = s.get("serveDepth") or case.get("depth")
    check(
        isinstance(depth, dict)
        and label(depth.get("basis"))
        and isinstance(depth.get("range"), list)
        and len(depth["range"]) == 2
        and all(number(x) for x in [depth.get("m"), *depth["range"]])
        and 0 < depth["range"][0] < depth["m"] < depth["range"][1] <= 22,
        "Supply an independent, bounded contact depth from the net",
    )
    check("depth" not in case or depth == case["depth"], "Use one consistent contact depth assumption")
    check(s.get("bounce"), "Mark a first bounce")
    t, stop, dt = s["t"], s["bounce"][0], s["timingError"]
    check(
        view["start"] <= t - dt and stop + dt < view["stop"] and 2 * dt < stop - t,
        "Contact or bounce brackets overlap or cross a camera cut",
    )
    physical = []
    for key in ("dragPerM", "liftPerM"):
        p = case.get(key)
        check(
            isinstance(p, dict)
            and label(p.get("basis"))
            and "value" in p
            and isinstance(p.get("range"), list)
            and len(p["range"]) == 2,
            "State " + key + " value, range and evidence",
        )
        lo, mid, hi = parameter(p, nonnegative=key == "dragPerM")
        check(lo < hi and max(abs(lo), abs(hi)) < 0.1, "Check " + key + " units (per metre) and bounds")
        physical.append(mid)
    geo = geometry(s, cal, view["supports"], depth)

    def bracket(kind, time, note):
        return dict(
            kind=kind, estimateSeconds=time, bracketSeconds=[time - dt, time + dt], verified=True, note=note
        )

    e = dict(
        eventType="serve",
        ballIdentityVerified=True,
        crossesEarlierCollision=False,
        contact=bracket("racket_contact", t, case["contact"]),
        endpoint=bracket("first_bounce", stop, case["firstBounce"]),
        horizontalDistanceMetres=geo["horizontalDistanceMetres"],
        contactHeightMetres=geo["contactHeightMetres"],
        endpointHeightMetres=dict(
            value=RADIUS, range=[RADIUS, RADIUS], basis="Nominal centre at ground touch"
        ),
        dragPerM=case["dragPerM"],
        liftPerM=case["liftPerM"],
    )
    result = estimate_endpoint(e)
    net = crossing(geo, stop - t, result["initialVelocityMS"], *physical, view["supports"])
    check(net["clearanceM"] > 0, "The central model contradicts the reviewed net crossing")
    # This is a stress envelope. Some corners may fail the physical crossing.
    # It cannot be presented as an adopted model range or a confidence bound.
    return dict(
        model=result,
        geometry=geo,
        netCheck=net,
        continuity=case["continuity"],
        clockEvidence=s["clockEvidence"],
        state="candidate-only",
        accepted=False,
    )


def audit(project, data, shot_id, case):
    """Return only the requested diagnostic. Recheck the bound file and project clock."""
    from source_binding import unchanged, verify_original

    check(not data["stale"], "Reconcile the project first")
    record = data["record"]
    s = keyed(record["shots"], "shot").get(shot_id)
    check(
        s and data["derived"][shot_id].get("bounceStatus") in ("mapped", "edge"),
        "Choose a reviewed shot with an independently mapped first bounce",
    )
    view = keyed(record["views"], "view")[s["viewId"]]
    asset = keyed(project["assets"], "asset")[view["assetId"]]
    current = verify_original(asset)
    result = endpoint(s, view, data["maps"][s["viewId"]], case)
    unchanged(current)
    stamp = speed_stamp(s, view, asset, project["fps"], dict(method="endpoint"))
    trial = dict(
        method="endpoint", kph=result["model"]["launchSpeedKphEstimate"],
        range=result["model"]["sensitivityRangeKph"], accepted=False,
        audit="Independent first-bounce check. See launch case " + digest([stamp, case]),
    )
    trial["evidenceKey"] = speed_stamp(s, view, asset, project["fps"], trial, "launchCheck")
    result.update(
        schema="courtside-launch-check/v1",
        shotId=shot_id,
        revision=data["revision"],
        sourceSHA256=current["sha256"],
        inputs=digest([stamp, case]),
        launchCheck=trial,
    )
    return result
