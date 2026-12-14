"""Stratify synthetic flight trials. Never pool real matches into this study."""
import argparse
from itertools import product
import json
from pathlib import Path
from collections import Counter, defaultdict

import numpy as np

if __package__:
    from .coach_benchmark import summary
else:
    from coach_benchmark import summary


FIELDS = ('near','low','fps','noise')
VALUES = ((True, False), (True, False), (24, 30, 60), (.5, 1.5, 3.))
METHODS = ('clean','drift','spin')


def read(path):
    groups = {c:{} for c in METHODS}
    with Path(path).open(encoding='utf-8') as f:
        for line in f:
            row = json.loads(line)
            key = row['seed']
            if row['condition'] == 'serve':
                groups.setdefault('serve',{})
            block = groups[row['condition']]
            if key in block:
                raise ValueError('Duplicate trial')
            block[key] = row
    return groups


def update_drift(groups, rerun):
    """Audit a rerun that corrected only the shifted landing evaluation."""
    if any(rows for k,rows in rerun.items() if k!='drift') or rerun['drift'].keys()!=groups['drift'].keys():
        raise ValueError('Supply one drift rerun with the same seeds')
    for i, r in rerun['drift'].items():
        old = dict(groups['drift'][i])
        if old['status'] == 'fit':
            old['landingError'] = r['landingError']
        if old != r:
            raise ValueError(f'Drift rerun differs beyond the landing comparison at seed {i}')
    groups['drift'] = rerun['drift']


def describe(rows):
    out=summary(rows)
    n=out['outcomes'].get('fit',0)
    out['acceptedPercent']=round(100*n/len(rows), 3) if rows else None
    out['insidePercent']={k:round(100*v/n, 3) if n else None for k,v in out['insideSensitivity'].items()}
    return out


def study(groups, start, count):
    expected = set(range(start,start+count))
    if count<=0 or count%36 or any(set(rows)!=expected for rows in groups.values()):
        raise ValueError('Incomplete seed blocks. Supply 36 balanced cells per condition.')
    cells = set(product(*VALUES))
    result=dict(firstSeed=start,countPerCondition=count,byCondition={})
    for method, trials in groups.items():
        strata=defaultdict(list)
        for r in trials.values():
            strata[tuple(r[k] for k in FIELDS)].append(r)
        if strata.keys()!=cells or any(len(block)!=count//36 for block in strata.values()):
            raise ValueError('Stratum imbalance')
        overall=describe(list(trials.values()))
        cuts=[]
        for j,field in enumerate(FIELDS):
            for v in VALUES[j]:
                sub=[r for c,block in strata.items() if c[j]==v for r in block]
                cuts.append(dict(field=field,value=v,**describe(sub)))
        result['byCondition'][method]=dict(overall=overall,cuts=cuts,cells=[
            dict(**dict(zip(FIELDS,c)),**describe(strata[c])) for c in sorted(cells)])
    # A paired comparison is meaningful only for the same generated flight.
    # The spin condition can change the forward model's rejection sampling.
    seen=Counter()
    deltas=defaultdict(list)
    for k,c in groups['clean'].items():
        d=groups['drift'][k]
        both=(c['status']=='fit',d['status']=='fit')
        seen[{(True,True):'both',(True,False):'cleanOnly',(False,True):'driftOnly',
              (False,False):'neither'}[both]]+=1
        if all(both):
            for key in ('clearanceError','contactError','positionError','landingError'):
                deltas[key].append(abs(d[key])-abs(c[key]))
    result['pairedDrift']=dict(counts=dict(seen),differenceAbsErrorM={
        k:dict(median=round(float(np.median(a)),5),mean=round(float(np.mean(a)),5),
               worse=sum(x>0 for x in a)) for k,a in deltas.items()})
    return result


def paired(reference, challenger, fields=FIELDS):
    """Report paired errors separately from a change in which shots qualify."""
    if reference.keys() != challenger.keys():
        raise ValueError('Different trial conditions')
    out = {}
    for condition, base in reference.items():
        other = challenger[condition]
        if base.keys() != other.keys() or any(a.get(k) != other[i].get(k)
                                              for i, a in base.items() for k in fields):
            raise ValueError('Unpaired trials')
        left = {i for i,r in base.items() if r['status']=='fit'}
        right = {i for i,r in other.items() if r['status']=='fit'}
        both = sorted(left & right)
        if any(base[i].get('trueClearance') != other[i].get('trueClearance') for i in both):
            raise ValueError('Different forward-model truths')
        def subset(rows, ids):
            return describe([rows[i] for i in ids])
        def differences(key):
            change = [abs(other[i][key])-abs(base[i][key]) for i in both]
            return dict(median=round(float(np.median(change)),5),mean=round(float(np.mean(change)),5),
                        better=sum(d < 0 for d in change),worse=sum(d > 0 for d in change))
        out[condition] = dict(
            neither=len(base)-len(left | right),both=len(both),
            onlyPrior=subset(base,left-right),onlyNew=subset(other,right-left),
            pairedPrior=subset(base,both),pairedNew=subset(other,both),
            differenceAbsError={k:differences(k) for k in
                ('clearanceError','contactError','positionError','crossingErrorMs','flightMeanErrorKph')
                if both and all(k in base[i] and k in other[i] for i in both)})
    return out


def external(path):
    groups = {'fixed': {}, 'moving': {}}
    with path.open(encoding='utf-8') as handle:
        for line in handle:
            r = json.loads(line)
            group = groups[r['condition']]
            key = tuple(r[k] for k in ('point', 'view', 'hit'))
            if key in group:
                raise ValueError('Duplicate flight view')
            group[key] = r
    if groups['fixed'].keys() != groups['moving'].keys() or not groups['fixed']:
        raise ValueError('Missing flight views')
    return groups


def paired_external(prior, target):
    """Point-cluster resampling keeps both cameras and all accepted attempts."""
    base, new = external(prior), external(target)
    out = paired(base, new, ('fps','motionPx','near','family','stroke'))
    for cond, result in out.items():
        common = sorted(i for i,r in base[cond].items() if r['status']==new[cond][i]['status']=='fit')
        if not common:
            continue
        clusters = defaultdict(list)
        for j,i in enumerate(common):
            clusters[i[0]].append(j)
        keys = ('clearanceError','contactError','positionError','crossingErrorMs','flightMeanErrorKph')
        matrix = np.abs(np.array([[[block[cond][i][k] for k in keys] for block in (base,new)]
                                  for i in common]))
        rows = list(clusters.values())
        result['pointsWithBoth'] = len(rows)
        rng = np.random.default_rng(20261213)
        deltas = []
        # Conditional on the shared sample. Never extrapolate these to
        # unmeasurable shots, other simulations or real recordings.
        for _ in range(2000):
            ix = np.concatenate([rows[j] for j in rng.integers(len(rows),size=len(rows))])
            v = np.percentile(matrix[ix], [50,90], axis=0)
            deltas.append(v[:,1] - v[:,0])
        bounds = np.percentile(deltas,[2.5,97.5],axis=0)
        result['pairedClusterBootstrapDelta95'] = {
            k:dict(median=bounds[:,0,j].round(5).tolist(),p90=bounds[:,1,j].round(5).tolist())
            for j,k in enumerate(keys)}
    return out


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trials',type=Path)
    parser.add_argument('--drift-rerun',type=Path)
    parser.add_argument('--prior',type=Path,help='Pair against another solver evaluated on the same inputs')
    parser.add_argument('--external',action='store_true',help='Compare two complete coach_external runs of one shard')
    parser.add_argument('--count',type=int,default=72000)
    parser.add_argument('--start',type=int,default=36000)
    args=parser.parse_args()
    if args.external:
        if not args.prior or args.drift_rerun:
            parser.error('--external requires --prior and no drift rerun')
        print(json.dumps(paired_external(args.prior,args.trials),indent=2,allow_nan=False))
        raise SystemExit
    groups=read(args.trials)
    if args.drift_rerun:
        update_drift(groups,read(args.drift_rerun))
    result=study(groups,args.start,args.count)
    if args.prior:
        result['pairedSolver']=paired(read(args.prior),groups)
    print(json.dumps(result,indent=2,allow_nan=False))
