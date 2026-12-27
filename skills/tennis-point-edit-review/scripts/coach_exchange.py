"""Project reviewed singles evidence onto tennis-match-analysis/v1-draft.1.

Only explicit fields cross this boundary. The editable archive, scoring
authority and export history each have their own, independent format.
"""

import json
import math
import re
from collections import Counter, defaultdict
from fractions import Fraction

from coach_record import (
    ENGINE,
    binding,
    check,
    derive,
    digest,
    last_observation,
    validate,
)
from local_model import keyed, review_payload

SCHEMA = 'tennis-match-analysis/v1-draft.1'
PLAN = 'courtside-source-selection/v1'
MAX_BYTES = 32 * 1024 * 1024
ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}')
SHA = re.compile(r'[0-9a-f]{64}')


def source_selection(project, record):
    """Propose source ranges in recording order, independent of montage order."""
    check(
        len(project['assets']) == 1 and 'lineup' not in record,
        'The exchange draft requires singles and a single original recording',
    )
    check(record['binding'] == binding(project), 'Reconcile the changed edit or review first')
    calls = {r['pointId']: r for r in review_payload(project)['rows']}
    clips = {}
    for c in project['clips']:
        pid = c.get('pointId')
        if not pid or c.get('kind') == 'hold' or calls.get(pid, {}).get('countsTowardScore') is False:
            continue
        clips.setdefault((c['inFrame'], c['outFrame'], pid), c['id'])
    groups = defaultdict(list)
    for (_, _, pid), cid in sorted(clips.items()):
        groups[pid].append(cid)
    check(groups, 'No live source points to review')
    return dict(
        schema=PLAN,
        snapshot=digest([ENGINE, record]),
        coverage='excerpt',
        points=[dict(pointId=pid, clips=cids) for pid, cids in groups.items()],
    )


def selection(project, record, plan):
    """Keep explicit untimed gaps. Never infer a missing point from elapsed time."""
    proposed = source_selection(project, record)
    check(
        isinstance(plan, dict) and plan.keys() == proposed.keys() and plan['schema'] == PLAN,
        'Expected a source selection draft',
    )
    check(plan['snapshot'] == proposed['snapshot'], 'Stale selection. Review a fresh draft')
    check(plan['coverage'] in ('excerpt', 'whole-match'), 'Specify excerpt or whole-match')
    rows = plan['points']
    check(isinstance(rows, list) and 1 <= len(rows) <= 2000, 'Select 1 to 2000 point slots')
    groups = {p['pointId']: p['clips'] for p in proposed['points']}
    clips = keyed(project['clips'], 'clip')
    calls = review_payload(project)['rows']
    counted = {r['pointId'] for r in calls if r.get('countsTowardScore') is not False}
    omitted = {r['pointId'] for r in calls if r.get('countsTowardScore') is False}
    seen, chosen = set(), {}
    cursor = 0
    for row in rows:
        check(
            isinstance(row, dict)
            and {'pointId', 'clips'} <= row.keys() <= {'pointId', 'clips', 'partial', 'unknownEnd'}
            and all(type(row.get(k, False)) is bool for k in ('partial', 'unknownEnd')),
            'Expected pointId and source clips with optional partial or unknownEnd flags',
        )
        pid, ids = row['pointId'], row['clips']
        check(
            isinstance(pid, str) and pid.strip() and pid not in seen and isinstance(ids, list),
            'Each source point needs a unique ID and clip list',
        )
        seen.add(pid)
        if not ids:
            # A known call can outlive the source clip. Preserve this point
            # and its reviewed outcome, but never resurrect a replay.
            check(
                pid not in groups and pid not in omitted and (pid in counted or ID.fullmatch(pid)),
                'Give a missing point its own stable local ID',
            )
        else:
            check(
                pid in groups and all(i in groups[pid] for i in ids), 'Use live clips from the selected point'
            )
            chosen[pid] = ids
        ranges = []
        for i in ids:
            c = clips[i]
            check(c['inFrame'] >= cursor, 'Review overlapping, repeated or reordered source intervals')
            cursor = c['outFrame']
            ranges.append((c['inFrame'], cursor))
        yield row, ranges
    if plan['coverage'] == 'whole-match':
        check(
            record['scope'] == 'full' and chosen == groups and counted <= seen,
            'Whole-match requires the full reviewed inventory including every live point',
        )


def floor_mark(xy):
    if xy is not None and abs(xy[0]) <= 30 and abs(xy[1]) <= 50:
        return [round(float(v), 3) for v in xy]
    return None


def flight_samples(clock, derived, bounce, hit, *, detail=False):
    """Use only solver samples, anchored to the reviewed contact and first bounce."""
    flight = derived['flight']
    path = flight.get('path')
    if not path or not bounce or not bounce['xyM'] or flight.get('reason') is not None:
        return None
    samples = []
    # The replay reader will not interpolate across more than 400 ms. Keep
    # additional solver samples on long flights instead of bridging a gap.
    steps = 8 if bounce['tMs'] - hit > 1500 else 4
    if detail:
        # Preserve the fitted curvature at roughly 50 ms spacing, bounded
        # by the solver resolution. Never upsample a sparse observation.
        steps = min(len(path)-1, max(steps, math.ceil((bounce['tMs'] - hit) / 50)))
        if steps < 1:
            return None
    for i in range(steps + 1):
        t, x, y, z = path[round(i * (len(path) - 1) / steps)]
        xy = floor_mark([x, y])
        if not xy or not 0 <= z <= 60:
            return None
        when = hit if i == 0 else bounce['tMs'] if i == steps else clock.event(t, True)
        if samples and when <= samples[-1][0]:
            return None
        samples.append([when, *xy, round(z, 3)])
    if math.dist(samples[-1][1:3], bounce['xyM']) > 0.1 or samples[-1][3] > 0.1:
        return None
    return dict(basis='estimated', samples=samples)


def result(shot):
    value = shot['result']
    if value in ('forced', 'unforced', 'error'):
        return {'net': 'net', 'long': 'out', 'wide': 'out'}.get(shot.get('miss'), 'unknown')
    if shot['stroke'] == 'serve' and value == 'winner':
        return 'in'  # No evidence that the returner failed to touch it.
    return value


def contact(shot, derived, clock, player, ids, point_id, report, *, detail=False, local_id=None):
    verified = shot.get('clock') == 'source' and bool(shot.get('clockEvidence'))
    form = {'halfVolley': 'half-volley', 'smash': 'unknown'}.get(shot.get('form'), shot.get('form', 'unknown'))
    if (
        form in ('unknown', 'drive')
        and shot['stroke'] in ('backhand', 'forehand')
        and shot['spin'] == 'slice'
        and shot.get('spinBasis') != 'tentative'
    ):
        form = 'slice'
    hit = clock.event(shot['t'], verified)
    shot_id = local_id or ids.shot(shot['id'], point_id, player, hit)
    out = dict(
        shotId=shot_id,
        tMs=hit,
        playerId=player,
        stroke=shot['stroke'],
        form=form,
        attempt=shot.get('attempt'),
        result=result(shot),
        confidence=shot['confidence'],
    )
    if verified and shot.get('timingError'):
        out['timingErrorMs'] = math.ceil(Fraction(str(shot['timingError'])) * 1000)
    bounce = None
    if shot.get('bounce'):
        t = clock.event(shot['bounce'][0], verified)
        check(t > hit, 'Bounce and contact collide on the millisecond clock')
        bounce = dict(tMs=t, xyM=floor_mark(derived.get('bounce')))
    track = flight_samples(clock, derived, bounce, hit, detail=detail) if verified else None
    if track:
        report['tracks'] += 1
    elif shot.get('fit'):
        report['unavailableTracks'] += 1
    out.update(
        feetM=floor_mark(derived.get('feet')),
        opponentM=floor_mark(derived.get('opponent')),
        bounce=bounce,
        track=track,
    )
    return out


def complete(shots, server, winner, links, terminal_in):
    """A missing link or a truncated sequence can still be useful for replay."""
    actor, attempt = server, 1
    continuous = True
    for i, s in enumerate(shots):
        continuous &= s['playerId'] == actor and s['attempt'] == attempt
        value = s['result']
        if value == 'let':
            continue
        if value == 'fault' and s['attempt'] == 1:
            attempt = 2
            continue
        if value in ('ace', 'winner', 'out', 'net', 'fault'):
            check(i == len(shots) - 1, 'Resolve contacts after the end of a point')
            won = s['playerId'] if value in ('ace', 'winner') else other(s['playerId'])
            check(winner is None or winner == won, 'Resolve conflicting point and shot outcomes')
            return continuous
        if i == len(shots) - 1:
            # A resolved score alone does not prove that the last recorded
            # in-ball ended play. The return or a later exchange may be absent.
            return continuous and value == 'in' and terminal_in
        if not links[i + 1]:
            continuous = False
        actor, attempt = other(s['playerId']), None
    return False


def other(player):
    return 'B' if player == 'A' else 'A'


def point(row, ranges, evidence, call, ids, clock, derived, report, *, detail=False):
    pid = row['pointId']
    start = clock.boundary(ranges[0][0]) if ranges else None
    end = clock.boundary(ranges[-1][1]) if ranges else None
    if ranges:
        check(0 <= start < end <= clock.recording['durationMs'], 'Empty source interval on the original clock')
    point_id = ids.point(pid, start, end)
    # Unconfirmed proposed results and chart/broadcast calls have no scoring authority.
    resolved = call.get('status') == 'resolved'
    winner = ids.player(call['scoringPlayerId']) if resolved else None
    server = ids.player(call['serverId']) if call.get('reviewConfirmed') and call.get('serverId') else None
    shots, links = [], []
    ends, cameras = set(), set()
    missing = row.get('partial', False)
    terminal_in = False
    prev = None
    for shot in sorted(evidence, key=lambda s: s['t']):
        if shot['status'] == 'excluded':
            continue
        if not any(
            float(a / clock.fps) <= shot['t'] <= last_observation(shot) < float(b / clock.fps)
            for a, b in ranges
        ):
            report['outsideSelection'] += 1
            missing = True
            continue
        if shot['status'] != 'reviewed':
            report['candidates'] += 1
            missing = True
            continue
        report['reviewed'] += 1
        actor = ids.player(shot['player'])
        if shot['stroke'] == 'serve':
            check(server in (None, actor), 'Resolve the serving side before export')
            server = actor
        if shot.get('confidence', 'unknown') == 'unknown' or (
            shot['stroke'] == 'serve' and not shot.get('attempt')
        ):
            if detail:
                if shot.get('confidence', 'unknown') == 'unknown':
                    report['reviewConfidence'] += 1
                if shot['stroke'] == 'serve' and not shot.get('attempt'):
                    report['reviewServeAttempt'] += 1
            report['unrepresentable'] += 1
            missing = True
            continue
        cameras.add(shot['viewId'])
        ends.add(actor if shot['end'] == 'near' else other(actor))
        check(not terminal_in, 'Resolve contacts after the end of a point')
        item = contact(shot, derived[shot['id']], clock, actor, ids, point_id, report, detail=detail)
        terminal_in = item['result'] == 'in' and (
            shot['result'] == 'winner'
            or ('secondBounce' in shot and call.get('deadBallType') == 'two_bounces' and winner == actor)
        )
        check(
            start <= item['tMs'] < end
            and (not shots or (shots[-1].get('bounce') or shots[-1])['tMs'] < item['tMs']),
            'Review overlapping contact or bounce times on the source clock',
        )
        check(not item['bounce'] or item['bounce']['tMs'] < end, 'Bounce reaches the exclusive end')
        links.append(shot.get('replyTo') == prev)
        missing |= bool(shot.get('gap'))
        prev = shot['id']
        shots.append(item)
    check(len(cameras) <= 1 and len(ends) <= 1, 'Choose one camera end per point')
    check(len(shots) <= 512, 'Too many contacts in one point')
    if shots:
        continuous = complete(shots, server, winner, links, terminal_in)
        coverage = 'complete' if continuous and not missing else 'partial'
    else:
        coverage = 'gap'
    report[coverage] += 1
    report['contacts'] += len(shots)
    near = next(iter(ends), None) if not row.get('unknownEnd') else None
    return dict(
        pointId=point_id,
        coverage=coverage,
        startMs=start,
        endMs=end,
        nearId=near,
        serverId=server,
        winnerId=winner,
        shots=shots,
    )


def compile_match(project, record, plan, clock, ids, match_ref, *, stabilize_views=None, cues=None, chart=None):
    check(
        match_ref is None or isinstance(match_ref, str) and ID.fullmatch(match_ref),
        'Use only the opaque match reference provided by the match service',
    )
    maps = validate(record, project)
    selected = list(selection(project, record, plan))
    # Recompute from the reviewed input. A stale cache or a tentative association
    # in a separate review can never certify a position or flight.
    requested = {row['pointId'] for row, ranges in selected if ranges}
    by_point = defaultdict(list)
    for shot in record['shots']:
        by_point[shot['pointId']].append(shot)
    reviewed = [s for s in record['shots'] if s['pointId'] in requested and s['status'] == 'reviewed']
    stabilized = {}
    if stabilize_views:
        from coach_stabilize import stabilize
        reviewed, maps, stabilized = stabilize(project, record, reviewed, maps, clock, stabilize_views)
    derived = derive(dict(record, shots=reviewed), maps)
    calls = {c['pointId']: c for c in review_payload(project)['rows']}
    report = Counter()
    if stabilized:
        report['stabilizedPictures'] = sum(stabilized.values())
    points = []
    cursor = 0
    for row, ranges in selected:
        pid = row['pointId']
        item = point(row, ranges, by_point[pid], calls.get(pid, {}), ids, clock, derived, report,
                     detail=cues is not None)
        if item['startMs'] is not None:
            check(item['startMs'] >= cursor, 'Review overlapping points on the original clock')
            cursor = item['endMs']
        points.append(item)
    check(report['contacts'] or any(p['winnerId'] for p in points), 'Review evidence before exporting')
    if cues is not None:
        from replay_cues import enrich
        # Camera marks are the reviewed, unwarped image observations. The
        # optional stabilized copy belongs only to the court reconstruction.
        pixels = {s['id']: s for s in record['shots'] if s['status'] == 'reviewed'}
        sizes = {a['id']: (a['width'], a['height']) for a in project['assets']}
        enrich(dict(record, shots=reviewed), selected, points, derived, ids, clock, report, cues, maps,
               pixels=pixels, sizes=sizes)
        if chart is not None:
            from match_file import make_chart
            chart.update(make_chart(project, dict(record, shots=reviewed), derived, ids, points,
                                    plan['coverage'], chart['revision'], cues, maps, clock))
    surface = record['surface'] if record['surface'] in ('hard', 'grass', 'clay', 'other') else 'unknown'
    return dict(
        schema=SCHEMA,
        analysisId=ids.analysis,
        revision=1,
        previousSha256=None,
        matchRef=match_ref,
        recording=clock.recording,
        surface=surface,
        players=['A', 'B'],
        coverage=plan['coverage'],
        points=points,
    ), dict(report)


def encode(data, *, max_mib=32):
    """Deterministic UTF-8, one LF. Keep small coordinates and floor events inline."""
    check(max_mib in (16, 32), 'Choose a 16 or 32 MiB limit')

    def pretty(value, depth=0):
        pad = '  ' * depth
        if isinstance(value, list) and value and isinstance(value[0], (list, dict)):
            children = [pretty(item, depth + 1) for item in value]
            left, right = '[', ']'
        elif isinstance(value, dict) and 'xyM' not in value:
            children = [json.dumps(k) + ': ' + pretty(v, depth + 1) for k, v in value.items()]
            left, right = '{', '}'
        else:
            return json.dumps(value, allow_nan=False)
        return left + '\n' + ',\n'.join(pad + '  ' + child for child in children) + '\n' + pad + right

    body = (pretty(data) + '\n').encode('utf-8')
    check(len(body) <= min(MAX_BYTES, max_mib * 1024 * 1024),
          f'Analysis exceeds {max_mib} MiB. Review the selection or use a compatible larger reader')
    return body
