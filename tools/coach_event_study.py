"""Write two prediction manifests for the external tennis-bounce-hit-benchmark.

Uses its already tracked coordinates and validity flags only. Ground truth stays
in the external scorer. This tool reads no videos and contains no fixture data.
"""
import argparse
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import sys

SCRIPTS = Path(__file__).resolve().parents[1]/'skills'/'tennis-point-edit-review'/'scripts'
sys.path.insert(0, str(SCRIPTS))
from cv_pipeline import infer_events
from coach_turns import turns


def samples(data):
    fps = data['fps']
    w, h = data['width'], data['height']
    centres = data['kalman_centers']
    valid = data['kalman_is_real']
    if not len(centres) == len(valid):
        raise ValueError('Mismatched track and mask')
    result = []
    for i, (p, seen) in enumerate(zip(centres, valid)):
        point = p if (seen and p and all(math.isfinite(v) for v in p)
                      and 0 <= p[0] <= w and 0 <= p[1] <= h) else [None,None]
        result.append([i/fps,*point])
    return result


def baseline(points, size, fps):
    rows = []
    for i, (_, x, y) in enumerate(points):
        rows.append(dict(id=str(i), pts=i, timeBase=str(1/fps), seconds=str(i/fps),
                         windowId=0, segmentId=0, nativeSize=size, camera={'status':'unknown'},
                         track=None if x is None else dict(x=x, y=y)))
    return [dict(frame=e['pts'], label='BOUNCE') for e in infer_events(rows)]


def revisions():
    return {key:hashlib.sha256((SCRIPTS/key).read_bytes()).hexdigest()
            for key in ['cv_pipeline.py','coach_turns.py']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('study', type=Path, help='Local benchmark checkout')
    parser.add_argument('output', type=Path, help='New predictions directory')
    parser.add_argument('--split', choices=('dev','test'), default='dev')
    a = parser.parse_args()
    study, target = a.study.resolve(), a.output.resolve()
    meta = json.loads((study/'eval'/'manifest.json').read_text(encoding='utf-8'))
    target.mkdir(parents=True, exist_ok=False)
    manifests = {k:dict(clips=[]) for k in ('previous','turns')}
    for i, clip in enumerate(meta['clips']):
        if clip['split'] != a.split:
            continue
        path = (study/'data'/'fixtures'/(clip['clip']+'_event.json')).resolve()
        if path.parent != study/'data'/'fixtures':
            raise ValueError('Unexpected fixture path')
        data = json.loads(path.read_text(encoding='utf-8'))
        seq = samples(data)
        fps, w, h = data['fps'], data['width'], data['height']
        predictions = dict(previous=baseline(seq,[w,h],Fraction(str(fps))),
            turns=[dict(frame=e['index'], label=e['kind'].upper()) for e in turns(seq,w,h)])
        for mode, items in predictions.items():
            name = mode+str(i)+'.json'
            (target/name).write_text(json.dumps(dict(fps=fps,events=items)), encoding='utf-8')
            gt = (study/'eval'/clip['gt']).resolve()
            if gt.parent != study/'data'/'gt':
                raise ValueError('Unexpected evaluation path')
            manifests[mode]['clips'].append(dict(clip,gt=str(gt),pred=name))
    for name, manifest in manifests.items():
        (target/(name+'.json')).write_text(json.dumps(manifest,indent=2), encoding='utf-8')
    (target/'revisions.json').write_text(json.dumps(revisions(),indent=2), encoding='utf-8')


if __name__=='__main__':
    main()
