"""Seeded, independent flight stress test. No footage, downloads or detector truth.

The forward model includes lift, 3-D quadratic drag, event clock jitter and
landmark/centroid error. The inverse model never sees the generating parameters.
"""
import argparse
import json
import math
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from scipy.integrate import solve_ivp

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/tennis-point-edit-review/scripts'))
from coach_geometry import RADIUS, calibrate, landmarks, project, reconstruct, ground


def camera(eye=(1, -23, 6), width=1920, height=1080):
    # Look at the net, select a field of view that fits the singles court.
    front = np.array([0, -2, 1.]) - eye
    front /= np.linalg.norm(front)
    right = np.cross(front, [0, 0, 1])
    right /= np.linalg.norm(right)
    rot = np.stack([right, np.cross(front, right), front])
    f = width * min(1.15, (-eye[1]-11.885)/12)
    k = np.array([[f, 0, width / 2], [0, f, height / 2], [0, 0, 1]])
    return k @ np.c_[rot, -rot @ eye]


def flight(rng, side, stress=False, serve=False):
    # Integrate continuously to the first downward ground crossing. Spin proxy
    # changes vertical and lateral curvature. Reject non-crossing feeds.
    drag = rng.uniform(.014, .027)
    lift = rng.uniform(-.009, .005)
    lateral = rng.uniform(-.002, .002)
    if stress:
        lift *= 1.8
        lateral *= 3
    def rhs(t, q):
        v = q[3:]
        return np.r_[v, np.linalg.norm(v) * (-drag * v + np.cross([side*lift, 0, lateral], v)) - [0, 0, 9.81]]
    def impact(t, q):
        return q[2] - RADIUS
    impact.terminal = True
    for _ in range(40):
        if serve:
            # Aim from one side of the baseline to the diagonal service box.
            # Resample if the simulated flight actually misses or hits the tape.
            across = rng.choice([-1, 1])
            x = across*rng.uniform(.2, 2.2)
            y, z, speed = rng.uniform(10.8, 12), rng.uniform(2.25, 3.1), rng.uniform(34, 58)
            span = y + rng.uniform(4.5, 6.4)
            vx = (-across*rng.uniform(.1, 4)-x)*speed/span
            vz = -z*speed/span + .5*(9.81-lift*speed**2)*span/speed + rng.uniform(-.85, .85)
            q = [x, -side*y, z, vx, side*speed, vz]
        else:
            q = [rng.uniform(-5, 5), -side*rng.uniform(8, 15), rng.uniform(.45, 1.75),
                 rng.uniform(-7, 7), side*rng.uniform(19, 36), rng.uniform(2, 8)]
        sol = solve_ivp(rhs, (0, 2.6), q, events=impact, dense_output=True, rtol=1e-7, atol=1e-9)
        end = sol.y[:3, -1]
        if not sol.t_events[0].size or not 3 < end[1]*side < 13 or abs(end[0]) > 5:
            continue
        if serve and (end[1]*side > 6.4 or not 0 <= -across*end[0] <= 4.115):
            continue
        # Locate crossing in time by root finding, not linear interpolation.
        from scipy.optimize import brentq
        t = brentq(lambda s: sol.sol(s)[1], 0, sol.t[-1])
        x, _, z = sol.sol(t)[:3]
        margin = z - RADIUS - .914 - .156*(x/6.399)**2
        if abs(x) < 5 and margin > 0:
            return sol, margin, t
    return None, None, None


def trial(task):
    seed, condition = task
    rng = np.random.default_rng(seed)
    side = 1 if seed % 2 == 0 else -1
    low = bool(seed // 2 % 2)
    fps = (24, 30, 60)[seed // 4 % 3]
    noise = (.5, 1.5, 3.)[seed // 12 % 3]
    eye = (rng.uniform(-1.8, 1.8), rng.uniform(-26, -20), rng.uniform(1.5, 3) if low else rng.uniform(4, 8))
    cam = camera(eye)
    result = dict(seed=seed, condition=condition, near=side > 0, low=low, fps=fps, noise=noise)
    def observe(p):
        return project(cam, [p])[0] + rng.normal(0, noise, 2)
    marks = {}
    for key, p in landmarks().items():
        x, y = observe(p)
        if 0 <= x <= 1920 and 0 <= y <= 1080:
            marks[key] = [float(x), float(y)]
    cal = calibrate(dict(confirmed=True, marks=marks), 1920, 1080)
    if not cal['camera']:
        return dict(result, status=cal['reason'])
    sol, margin, crossing = flight(rng, side, condition=='spin', condition=='serve')
    if sol is None:
        return dict(result, status='no_feed')
    duration = sol.t[-1]
    contact_error, bounce_error = rng.uniform(-.5, .5, 2) / fps
    times = np.arange(1/fps, duration - 1/fps, 1/fps)
    track = [[t-contact_error, *observe(sol.sol(t)[:3])] for t in times]
    end = sol.y[:3, -1]
    bounce = observe([*end[:2], 0])
    if any(not (0 <= x <= 1920 and 0 <= y <= 1080) for _, x, y in track):
        return dict(result, status='cropped')
    shot = dict(track=track, bounce=[duration+bounce_error-contact_error, *bounce],
                t=0, end='near' if side == 1 else 'far', timingError=.5/fps, pixelError=noise)
    shot['feet'] = observe([sol.y[0,0]+rng.uniform(-1,1), sol.y[1,0]+rng.uniform(-.75,.75), 0]).tolist()
    if not (0 <= shot['feet'][0] <= 1920 and 0 <= shot['feet'][1] <= 1080):
        return dict(result, status='cropped')
    if condition == 'drift':
        # Unreported digital stabilization/pan. No update to calibration.
        displacement = rng.uniform(-1, 1, 2)*12
        for sample in track:
            sample[1:] += displacement*(sample[0]/duration)
        shot['bounce'][1:] += displacement
    if condition == 'spin':
        # Partial occlusion, with the beginning and end still in view.
        del track[len(track)//3:len(track)//2]
    fit = reconstruct(shot, cal, 'doubles')
    if fit['reason']:
        return dict(result, status=fit['reason'])
    start = sol.y[:3, 0]
    path = np.array(fit['path'])
    velocity = np.linalg.norm(sol.sol(np.linspace(0,duration,241))[3:],axis=0)
    speed = (velocity[0]/2 + velocity[1:-1].sum() + velocity[-1]/2)*3.6/240
    estimate = np.linalg.norm(np.diff(path[:,1:],axis=0),axis=1).sum()*3.6/path[-1,0]
    return dict(result, status='fit', clearanceError=fit['clearance']-margin,
                trueClearance=margin, crossingErrorMs=1000*(fit['crossing']+contact_error-crossing),
                flightMeanErrorKph=float(estimate-speed),
                contactError=fit['contact'][2]-start[2],
                positionError=float(np.linalg.norm(fit['contact'][:2]-start[:2])),
                landingError=float(np.linalg.norm(ground(cal['H'], shot['bounce'][1:])-end[:2])),
                coversMargin=bool(fit['marginRange'][0] <= margin <= fit['marginRange'][1]),
                coversHeight=bool(fit['heightRange'][0] <= start[2] <= fit['heightRange'][1]))


def summary(data):
    accepted = [r for r in data if r['status'] == 'fit']
    def stats(field):
        return np.round(np.percentile([abs(r[field]) for r in accepted],[50,90,99]),4).tolist()
    return dict(n=len(data), outcomes=dict(Counter(r['status'] for r in data)),
                medianP90P99AbsM={key: stats(key) for key in
                                    ('clearanceError','contactError','landingError','positionError') if accepted},
                medianP90P99Abs={key: stats(key) for key in ('crossingErrorMs','flightMeanErrorKph')
                                 if accepted and all(key in r for r in accepted)},
                insideSensitivity={key: sum(r[key] for r in accepted) for key in ('coversHeight','coversMargin')})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--conditions', nargs='+', choices=['clean','drift','spin','serve'], default=['clean'])
    parser.add_argument('--count', type=int, default=72)
    parser.add_argument('--start', type=int, default=0)
    parser.add_argument('--workers', type=int, default=2)
    args = parser.parse_args()
    with args.output.open('x') as f, ProcessPoolExecutor(max_workers=args.workers) as pool:
        tasks=((seed,c) for seed in range(args.start,args.start+args.count) for c in args.conditions)
        for row in pool.map(trial, tasks, chunksize=24):
            print(json.dumps(row), file=f, flush=True)
    print(json.dumps(summary([json.loads(line) for line in args.output.read_text().splitlines()]), indent=2))
