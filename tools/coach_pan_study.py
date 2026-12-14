"""Synthetic image registration checks. No footage or downloaded models."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import sys

import cv2 as cv
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'skills/tennis-point-edit-review/scripts')]
from coach_geometry import project
from coach_pan import describe, proposal
from tools.coach_line_study import scene


def texture(truth, frame, rng):
    # Simulate advertising, wall seams, a floodlit stand and texture outside
    # the court. The reference controls themselves are not tracking anchors.
    h,w = frame.shape
    out = frame.copy()
    court = cv.convexHull(np.rint(list(truth.values())).astype(np.int32))
    for _ in range(700):
        x, y = int(rng.uniform(0,w)), int(rng.uniform(0,h))
        if cv.pointPolygonTest(court, (x,y), True) >= -3:
            continue
        cv.rectangle(out, (x,y), (x+rng.integers(2,20),y+rng.integers(3,16)),
                     int(rng.uniform(20,231)), -1, cv.LINE_AA)
    return cv.GaussianBlur(out, (3,3),.74)


def draw_board(image, offset):
    # Score strip and a logo. The score can change during a camera move.
    overlay = image.copy()
    cv.rectangle(overlay, (40,440), (316,525), 30, -1)
    for i, player in enumerate(['North', 'South']):
        cv.putText(overlay, player, (63,472+i*36), cv.FONT_HERSHEY_DUPLEX, .7, 217, 1, cv.LINE_AA)
        score = 15 + offset * 15 if i else 30
        cv.putText(overlay, '6  4  '+str(score), (172,472+i*36), 0, .7, 245, 2, cv.LINE_AA)
    cv.putText(overlay, 'COURT', (757,493), 2, 1.25, 190, 3, cv.LINE_AA)
    return cv.addWeighted(overlay, .92, image, .08, 0)


def trial(case):
    group, seed, compare = case
    cv.setNumThreads(1)
    w,h = 960,540
    rng = np.random.default_rng(seed+9362)
    truth, clean, blocked, _ = scene(seed, (w,h))
    p = {k:a.tolist() for k,a in truth.items() if k != blocked}
    old = texture(truth,clean,rng)
    if group == 'cut':
        q,image,_,_ = scene(seed+98121,(w,h))
        other = texture(q,image,rng)
    elif group == 'new background':
        other = texture(truth,clean,rng)
    else:
        other = old
    z = rng.uniform(.87,1.15)
    m = np.eye(3)
    m[:2] = cv.getRotationMatrix2D((w/2,h/2),rng.uniform(-4,4),z)
    m[:2,2] += [w*rng.uniform(-.20,.20), h*rng.uniform(-.07,.07)]
    m[2,:2] = rng.uniform(-.000037,.000037,2)
    img = cv.warpPerspective(other,m,(w,h),borderValue=90)
    if group == 'occlusion':
        x = rng.integers(0,w//3)
        cv.rectangle(img,(x,h//5),(x+2*w//3,9*h//10),40,-1)
    img = np.clip(img.astype(float)*rng.uniform(.85,1.1)+rng.normal(0,4,(h,w)),0,255).astype(np.uint8)
    rows = []
    for board in ([False, True] if compare else [False]):
        ref = draw_board(old,0) if board else old
        new = draw_board(img,seed%2) if board else img
        _, buf = cv.imencode('.jpg',new,[cv.IMWRITE_JPEG_QUALITY,77])
        target = cv.imdecode(buf,cv.IMREAD_GRAYSCALE)
        for mask in ([False,True] if compare else [False]):
            out = proposal(describe(ref,p,lower_graphics=mask),
                           describe(target,lower_graphics=mask),p,(w,h))
            row = evaluate(group,seed,p,m,out,w,h)
            if compare:
                row.update(board=board,mask=mask)
            rows.append(row)
    return rows


def evaluate(group,seed,p,m,out,w,h):
    missing = out['reason']
    result = dict(case=group,seed=seed,status=missing or 'draft',controls=[],total=0)
    if group in ('pan','occlusion'):
        for key, px in p.items():
            x,y = project(m,px)[0]
            if 1 <= x < w-1 and 1 <= y < h-1:
                result['total'] += 1
                if key in out['marks']:
                    result['controls'].append(float(np.linalg.norm(np.array(out['marks'][key])-[x,y])))
    return result


def run(n=80,workers=3,start=26000,compare=False):
    groups = ('pan','cut','new background','occlusion')
    cases = [(group,start+10000*i+j,compare) for i,group in enumerate(groups)
             for j in range(n*(3 if group=='pan' else 1))]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return [row for batch in pool.map(trial,cases,chunksize=3) for row in batch]


def report(rows):
    for group in dict.fromkeys(r['case'] for r in rows):
        g = [r for r in rows if r['case']==group]
        errors = [e for r in g for e in r['controls']]
        print(group,len(g),dict(Counter(r['status'] for r in g)))
        if errors:
            n = sum(r['total'] for r in g)
            print(len(errors),'/',n,np.round(np.percentile(errors,[50,95,100]),3),
                  'over five',sum(e>5 for e in errors))


if __name__ == '__main__':
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('--n',type=int,default=80)
    args.add_argument('--start',type=int,default=26000)
    args.add_argument('--workers',type=int,default=3)
    args.add_argument('--out',type=Path)
    args.add_argument('--compare',action='store_true')
    a = args.parse_args()
    rows = run(a.n,a.workers,a.start,a.compare)
    for board,mask in dict.fromkeys((r.get('board'),r.get('mask')) for r in rows):
        if a.compare:
            print('scoreboard',board,'exclude graphics',mask)
        report([r for r in rows if r.get('board')==board and r.get('mask')==mask])
    if a.out:
        with a.out.open('x') as f:
            json.dump(rows,f,allow_nan=False)
