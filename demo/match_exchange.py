"""Make the shared synthetic excerpt from the editor's practice generator, offline."""

import argparse
import hashlib
import json
import sys
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'skills/tennis-point-edit-review/scripts')]
from coach_exchange import compile_match, encode, source_selection
from coach_exchange_clock import Clock
from coach_exchange_series import Identities, draft, export
from coach_record import binding, save
from local_editor import initialize
from local_model import Store, read, write

from demo.coach_demo import FPS, render, synthetic

# Tenmulate bd6e2970bb51f3ace25e4067fc5a4709d06369e7, collaboration/match.
# The kit deliberately uses a stand-in identity. Production always probes media.
EXAMPLE_SHA256 = '1027444363484145516ef6b1f7cae85418b4318828cc02320a778cb31f16af41'
STAND_IN = b'synthetic recording identity\n'


def excerpt(project, record):
    """An unobserved second point and a last point with only a known contact."""
    project['clips'] = [c for c in project['clips'] if c['pointId'] != 'P002']
    project['review']['rows'] = [r for r in project['review']['rows'] if r['pointId'] != 'P002']
    for pid in ('P002', 'P004'):
        project['answers'].pop(pid)
    record['scope'] = 'sample'
    record['shots'] = [s for s in record['shots'] if s['pointId'] in ('P001', 'P003')]
    record['shots'].append(
        dict(
            id='P004-1',
            pointId='P004',
            viewId='source',
            player='A',
            t=14.8,
            end='far',
            phase='serve',
            status='reviewed',
            stroke='serve',
            attempt=1,
            spin='unknown',
            result='unknown',
            confidence='high',
            timingError=0.015,
            clock='source',
            clockEvidence='Scripted original time.',
            evidence='Only the serving contact is available.',
        )
    )
    record['cues'] = []
    record['binding'] = binding(project)
    plan = source_selection(project, record)
    plan['points'].insert(1, dict(pointId='P002', clips=[]))
    return plan


def example():
    project, record = synthetic(count=4)
    plan = excerpt(project, record)
    count = project['assets'][0]['frames']
    identity = dict(sha256=hashlib.sha256(STAND_IN).hexdigest(), size=len(STAND_IN))
    clock = Clock(identity, FPS, 0, Fraction(1, FPS), 0, range(count), Fraction(count, FPS))
    ids = Identities(project, record, 'synthetic-review')
    data, _ = compile_match(project, record, plan, clock, ids, 'sample-match')
    return encode(data)


def with_recording(root, kit):
    """Exercise the actual source, private ledger and two exports using generated video."""
    root.mkdir(mode=0o700, parents=True)
    project, record = synthetic(count=4)
    render(project, record, root)
    finish = [s for s in record['shots'] if s['pointId'] == 'P004']
    answer = project['answers']['P004']
    excerpt(project, record)
    plan = {k: project[k] for k in ('title', 'players', 'clips', 'review', 'outputLanguage')}
    plan['assets'] = [dict(id='source', metadata='proxy.media.json')]
    store = Store(root / 'editor')
    current = initialize(plan, store.directory, root)
    for pid, value in project['answers'].items():
        current = store.apply(current['revision'], dict(type='review', pointId=pid, answer=value))

    def publish(number, previous=None):
        record['binding'] = binding(current)
        save(store, record, number - 1)
        selection = root / f'selection-{number}.json'
        draft(store, selection)
        chosen = read(selection)
        chosen['points'].insert(1, dict(pointId='P002', clips=[]))
        write(selection, chosen)
        return export(store, root / 'series', selection, kit, previous=previous)

    first = publish(1)
    # Script a later review of P004, including its two previously withheld replies.
    current = store.apply(current['revision'], dict(type='review', pointId='P004', answer=answer))
    record['shots'][-1:] = finish
    second = publish(2, first['sha256'])
    return [first, second]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path, help='New JSON file, or new directory with --with-recording')
    parser.add_argument(
        '--with-recording',
        type=Path,
        metavar='KIT',
        help='Render a generated MP4, export two actual revisions and check with this kit',
    )
    args = parser.parse_args()
    if args.with_recording:
        print(json.dumps(with_recording(args.output, args.with_recording), indent=2))
        raise SystemExit(0)
    body = example()
    checksum = hashlib.sha256(body).hexdigest()
    if checksum != EXAMPLE_SHA256:
        raise SystemExit(
            'Generated evidence differs from the pinned example. Check the fit and reader versions.'
        )
    with args.output.open('xb') as stream:
        stream.write(body)
    print(checksum)
