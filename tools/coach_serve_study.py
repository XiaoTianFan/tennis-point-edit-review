"""Depth and clock ablation on Tennis 3D Synthetic V2 (N-il, CC BY 4.0).

Use a published .npz with the matching JSON. No download, images, identity
claims or player priors. See docs/coach-evaluation.md for protocol and limits.
"""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import json
import math

import numpy as np

if __package__:
    from .coach_external import camera, load_shard, visible, calibrate, landmarks, RADIUS
else:
    from coach_external import camera, load_shard, visible, calibrate, landmarks, RADIUS
from coach_launch import endpoint
from coach_record import derive
from launch_speed import reconstruct


def jobs(points, a):
    vi = -1
    for point in points:
        for attempt in point["attempts"]:
            events = attempt["events"]
            hit = events[1]
            assert hit["shot_type"] == "serve"
            for view in attempt["views"]:
                vi += 1
                side = view["metadata"]["pose"]["court_end"]
                fps = float(view["metadata"]["fps"])
                row = dict(point=point["index"], view=vi, fps=fps, near=bool(side * hit["xyz_m"][1] < 0))
                if [q["kind"] for q in events[2:4]] != ["net_crossing", "bounce"]:
                    yield dict(row, status="notClean"), None
                    continue
                cross, land = events[2:4]
                a0, b0 = hit["time_s"], land["time_s"]
                start, finish = np.array(hit["xyz_m"]), np.array(land["xyz_m"])
                begin, end = a["view_offset"][vi : vi + 2]
                times = a["view_times_s"][begin:end]
                if times[0] > a0 - 0.6 / fps or times[-1] < b0 + 0.6 / fps:
                    yield dict(row, status="cut"), None
                    continue
                # Round each event on the same CFR grid. Simulated endpoint
                # pixels remain independent manual readings at the event.
                t, u = (float(times[0] + round((x - times[0]) * fps) / fps) for x in (a0, b0))
                centre = begin + int(np.argmin(abs(times - (a0 + b0) / 2)))
                rng = np.random.default_rng([381, point["split_code"], vi])
                size = view["image_size"]
                marks = landmarks("singles")
                world = np.asarray(list(marks.values())) * [side, side, 1]
                controls = camera(a, centre, world) + rng.normal(0, 1, (len(marks), 2))
                known = {k: xy.tolist() for k, xy, ok in zip(marks, controls, visible(controls, size)) if ok}
                # Bounce is the floor contact. Hit is the airborne centre.
                endpoints = camera(a, centre, [start, [*finish[:2], 0]]) + rng.normal(0, 1.5, (2, 2))
                if not all(visible(endpoints, size)):
                    yield dict(row, status="cropped"), None
                    continue
                # Stabilise by reprojection to midpoint camera. Preserve the
                # simulator's missed observations and detection residuals.
                sel = begin + np.flatnonzero(
                    (times > max(t, a0)) & (times < min(u, b0)) & a["view_observed"][begin:end]
                )
                fixed = (
                    camera(a, centre, a["view_xyz_m"][sel])
                    + a["view_observed_uv"][sel]
                    - a["view_clean_uv"][sel]
                )
                ok = visible(fixed, size) & visible(a["view_observed_uv"][sel], size)
                track = np.column_stack((a["view_times_s"][sel][ok], fixed[ok])).tolist()
                shot = dict(
                    id="s",
                    viewId="v",
                    phase="serve",
                    status="reviewed",
                    result="unknown",
                    netTouch="clear",
                    end="near" if row["near"] else "far",
                    t=t,
                    contactPx=endpoints[0].tolist(),
                    bounce=[u, *endpoints[1].tolist()],
                    timingError=0.55 / fps,
                    pixelError=2.0,
                    track=track,
                    fit=True,
                    clock="source",
                    clockEvidence="Simulated CFR timestamps",
                    serveDepth=dict(m=11.35, range=[10.5, 12.2], basis="Fixed depth stress test"),
                )
                cam = dict(
                    id="v",
                    supports="singles",
                    marks=known,
                    confirmed=True,
                    start=float(times[0]),
                    stop=float(times[-1] + 1 / fps),
                )
                truth = dict(
                    speed=3.6 * float(np.linalg.norm(hit["velocity_after_m_s"])),
                    height=float(start[2]),
                    depth=abs(float(start[1])),
                    margin=cross["clearance_m"] - RADIUS,
                    cross=cross["time_s"],
                    duration=b0 - a0,
                    distance=math.dist(start[:2], finish[:2]),
                )
                yield row, (shot, cam, size, truth)


def evaluate(job):
    row, data = job
    if not data:
        return row
    s, v, size, truth = data
    cal = calibrate(v, *size)
    if cal["camera"] is None:
        return dict(row, status=cal.get("reason", "calibration"))
    f = derive(dict(views=[v], shots=[s]), dict(v=cal))["s"]["flight"]
    row["fit"] = f["reason"] or "ok"
    if f.get("path"):

        def misses(key, x):
            lo, hi = f[key]
            return not (lo <= x <= hi)

        row.update(
            height=f["contact"][2] - truth["height"],
            margin=f["clearance"] - truth["margin"],
            depth=abs(f["contact"][1]) - truth["depth"],
            crossMs=1000 * (f["crossing"] - truth["cross"]),
            outsideHeight=misses("heightRange", truth["height"]),
            outsideNet=misses("marginRange", truth["margin"]),
            hold=f["holdoutPx"],
        )
    case = dict(
        shotId="s",
        ballIdentityVerified=True,
        crossesEarlierCollision=False,
        contact="Generated strike",
        firstBounce="Generated floor impact",
        continuity="Continuous visible simulation",
        dragPerM=dict(value=0.02, range=[0.016, 0.024], basis="Fixed drag scenario"),
        liftPerM=dict(value=0, range=[-0.006, 0.006], basis="Unknown lift stress"),
    )
    try:
        audit = endpoint(s, v, cal, case)
    except ValueError as e:
        return dict(row, status=str(e))
    m = audit["model"]
    lo, hi = m["sensitivityRangeKph"]
    speed = truth["speed"]

    def error(d, t, z):
        return reconstruct(d, t, z, RADIUS)["launchSpeedKphEstimate"] - speed

    d = audit["geometry"]["horizontalDistanceMetres"]["value"]
    z = audit["geometry"]["contact"][2]
    row.update(
        status="ok",
        outsideSpeed=not (lo <= speed <= hi),
        width=hi - lo,
        launch=m["launchSpeedKphEstimate"] - speed,
        exactTime=error(d, truth["duration"], z),
        exactGeometry=error(truth["distance"], truth["duration"], truth["height"]),
        meanControl=m["horizontalMeanFlightKph"] - speed,
        rayZ=z - truth["height"],
    )
    return row


def summary(rows):
    clean = [r for r in rows if r["status"] != "notClean"]
    ok = [r for r in rows if r["status"] == "ok"]
    fits = [r for r in clean if r.get("fit") == "ok"]

    def errors(samples, fields):
        values = {}
        if not samples:
            return values
        for field in fields.split():
            v = np.asarray([r[field] for r in samples])
            q = [float(np.median(v)), *np.quantile(abs(v), [0.5, 0.9])]
            values[field] = [round(x, 4) for x in q]
        return values

    return dict(
        total=len(rows),
        clean=len(clean),
        cleanPoints=len(set(r["point"] for r in clean)),
        status=Counter(r["status"] for r in rows),
        launch=len(ok),
        points=len(set(r["point"] for r in ok)),
        speedErrors=errors(ok, "launch exactTime exactGeometry meanControl width rayZ"),
        outsideSpeed=sum(r["outsideSpeed"] for r in ok),
        fitted=len(fits),
        fitPoints=len(set(r["point"] for r in fits)),
        fitStatus=Counter(r.get("fit", "upstream") for r in clean),
        fitErrors=errors(fits, "height depth margin crossMs hold"),
        outsideHeight=sum(r["outsideHeight"] for r in fits),
        outsideNet=sum(r["outsideNet"] for r in fits),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("shard")
    parser.add_argument("--workers", type=int, default=1)
    arg = parser.parse_args()
    with ProcessPoolExecutor(arg.workers) as pool:
        rows = list(pool.map(evaluate, jobs(*load_shard(arg.shard)), chunksize=5))
    print(
        json.dumps(
            dict(
                all=summary(rows),
                near=summary([r for r in rows if r["near"]]),
                far=summary([r for r in rows if not r["near"]]),
                slow=summary([r for r in rows if r["fps"] < 40]),
                fast=summary([r for r in rows if r["fps"] >= 40]),
            ),
            indent=2,
            allow_nan=False,
        )
    )
