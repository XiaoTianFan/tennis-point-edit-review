"""Optional local render inputs. Never add these fields to a shared match attachment."""

import json
import math
from fractions import Fraction

from coach_record import check, digest

SCHEMA = 'tenmulate-replay-cues/v1'
LIMIT = 8 * 1024 * 1024


def extra_flight(shot, following, derived, reply, clock, report):
    """Extend a fit up to, never through, the reply. Reject discontinuous joins."""
    track = shot['track']
    if not track or not following or not following['track'] or shot['result'] != 'in':
        return
    rise = derived.get('rise', {})
    path = rise.get('path')
    if (
        not path
        or rise.get('reason') is not None
        or rise.get('stage') != 'apex'
        or not reply
        or reply.get('clock') != 'source'
        or not reply.get('clockEvidence')
    ):
        return
    first = track['samples'][-1]
    end = following['track']['samples'][0]
    # A valid rising fit may still conflict with the *independent* outgoing
    # contact. Never stretch the fitted points into a synthetic return.
    if (
        first[0] != clock.event(path[0][0], True)
        or end[0] != clock.event(path[-1][0], True)
        or math.dist(path[0][1:], first[1:]) > 0.1
        or math.dist(path[-1][1:], end[1:]) > 0.12
    ):
        report['rejectedJoins'] += 1
        return
    added = []
    for t, x, y, z in path[1:-1]:
        when = clock.event(t, True)
        if when >= end[0]:
            continue
        last = added[-1] if added else first
        if when <= last[0]:
            continue
        if (
            abs(x) > 30
            or abs(y) > 50
            or not 0 <= z <= 60
            or when - last[0] > 400
            or math.dist((x, y, z), last[1:]) > 0.04 + 0.08 * (when - last[0])
        ):
            report['rejectedJoins'] += 1
            return
        added.append([when, round(float(x), 3), round(float(y), 3), round(float(z), 3)])
    if not added or end[0] - added[-1][0] > 80 or len(track['samples']) + len(added) > 2048:
        report['rejectedJoins'] += 1
        return
    track['samples'].extend(added)
    report['fittedRebounds'] += 1


def shot_cue(s, shot, until, derived, ids, clock, report):
    verified = s.get('clock') == 'source' and bool(s.get('clockEvidence'))
    move = s.get('responseMove', {})
    response = None
    if verified and 't' in move:
        when = clock.event(move['t'], True)
        if shot['tMs'] < when < until:
            response = dict(
                tMs=when,
                action=move['action'],
                state=move['state'],
                toward=move.get('toward'),
                direction=move.get('direction'),
            )
            if 'timingError' in move:
                response['timingErrorMs'] = math.ceil(Fraction(str(move['timingError'])) * 1000)
            report['responseCues'] += 1
    steps = []
    if verified:
        for mark in derived.get('footwork', []):
            if mark['status'] != 'mapped':
                continue
            t = clock.event(mark['t'], True)
            x, y = mark['xy']
            if shot['tMs'] < t < until and abs(x) <= 30 and abs(y) <= 50:
                steps.append(
                    dict(
                        tMs=t,
                        playerId=ids.player(mark['player']),
                        kind=mark['kind'],
                        xyM=[round(float(x), 3), round(float(y), 3)],
                    )
                )
        report['supportMarks'] += len(steps)
    speed = s.get('serveSpeed')
    launch = None
    if s['stroke'] == 'serve' and speed and speed.get('accepted') is True:
        launch = dict(kph=speed['kph'], method=speed['method'], range=speed.get('range'))
        report['acceptedSpeeds'] += 1
    spin = s['spin'] if s.get('spinBasis') != 'tentative' else 'unknown'
    hand = s['stroke']
    if not shot['track']:
        report['timingOnly'] += 1
    if not shot['feetM'] or not shot['opponentM']:
        report['missingStances'] += 1
    if hand in ('forehand', 'backhand') and shot['confidence'] == 'low':
        report['uncertainSides'] += 1
    second = clock.event(s['secondBounce'][0], True) if verified and s.get('secondBounce') else None
    return dict(
        shotId=shot['shotId'],
        phase=s['phase'],
        spin=spin,
        spinBasis=s.get('spinBasis', 'inferred') if spin != 'unknown' else 'unknown',
        sourceClock=verified,
        response=response,
        support=steps,
        launch=launch,
        secondBounceMs=second
        if second and shot['bounce'] and shot['bounce']['tMs'] < second < until
        else None,
    )


def enrich(record, selected, points, derived, ids, clock, report, cues):
    """Use only reviewed shots actually present in this selection. No paths or notes."""
    source = {}
    for s in record['shots']:
        if s['status'] == 'reviewed':
            issued = ids.shots.get(digest(s['id']))
            if issued:
                source[issued['shotId']] = s
    hands = {ids.player(p): record['profiles'].get(p, {}).get('hand', 'unknown') for p in ids.people}
    cues.update(schema=SCHEMA, hands=hands, points=[])
    for (_, ranges), point in zip(selected, points):
        cuts = [[clock.boundary(a), clock.boundary(b)] for a, b in ranges]
        check(all(a < b for a, b in cuts), 'Source cut too short for the replay clock')
        shots = point['shots']
        items = []
        for i, shot in enumerate(shots):
            s = source[shot['shotId']]
            row = derived[s['id']]
            next_shot = shots[i + 1] if i + 1 < len(shots) else None
            reply = source[next_shot['shotId']] if next_shot else None
            stop = next_shot['tMs'] if next_shot else point['endMs']
            window = next(((a, b) for a, b in cuts if a <= shot['tMs'] < b), None)
            check(window, 'Check original source time against clip in/out')
            if (
                reply
                and reply.get('replyTo') == s['id']
                and not reply.get('gap')
                and not s.get('gap')
                and next_shot['tMs'] < window[1]
            ):
                extra_flight(shot, next_shot, row, reply, clock, report)
            item = shot_cue(s, shot, min(stop, window[1]), row, ids, clock, report)
            item['linked'] = bool(
                i
                and s.get('replyTo') == source[shots[i - 1]['shotId']]['id']
                and not s.get('gap')
                and shots[i - 1]['tMs'] >= window[0]
            )
            items.append(item)
        cues['points'].append(dict(pointId=point['pointId'], cuts=cuts, shots=items))


def encode(cues, data, checksum):
    cue_data = dict(cues, sha256=checksum, analysisId=data['analysisId'], revision=data['revision'])
    body = (json.dumps(cue_data, allow_nan=False, separators=(',', ':')) + '\n').encode()
    check(len(body) <= LIMIT, 'Replay cues exceed 8 MiB. Review a shorter selection or omit optional cues.')
    return body
