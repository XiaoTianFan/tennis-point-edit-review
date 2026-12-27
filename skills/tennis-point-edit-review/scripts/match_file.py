"""One local match for Tenmulate, statistical reports and opt-in player history.

Keep the service attachment immutable. Project IDs, names, notes, paths,
approval state and every contact outside the reviewed selection stay local.
"""
import json
import math
from datetime import date

from coach_record import ENUMS, check, digest, identifier
from coach_exchange_series import parse, sha

SCHEMA = 'tenmulate-match/v1'
CHART = 'courtside-match/v1'
LIMIT = 64 * 1024 * 1024
CHART_LIMIT = 12 * 1024 * 1024

# Only facts that aren't already recoverable from the two replay documents.
# No arbitrary JSON subtrees, text, render estimates, or unreviewed lessons.
TAGS = 'result form pressure balance arrival spacing side miss netTouch'.split()
METRICS = ('height clearance flightMeanKph rebound cardValue cardKph cardOffset trialKph paceGapKph '
           'contactErrorSeconds toBounceSeconds secondSeconds secondErrorSeconds secondPreSeconds '
           'secondPostSeconds secondPreErrorSeconds secondPostErrorSeconds').split()
PAIRS = ('contact heightRange marginRange contactXRange impactInterval netInterval netWindow '
         'reboundRange trialRange feetShift receiverShift bounceShift secondBounce secondBounceShift').split()
CHOICES = {
    'placement': ('mapped', 'edge', 'unknown', 'unstable', 'noError', 'conflict', 'unmapped'),
    'cardTiming': ('flight', 'launch', 'unknown'), 'cardUnit': ('mph', 'km/h'),
    'reboundMethod': ('estimated', 'documented'), 'reboundStage': ('apex', 'rise', 'rising', 'descent'),
    'secondPosition': ('mapped', 'unknown', 'unstable', 'noError', 'unmapped'),
    'depthSource': ('feet', 'serveDepth', 'depth', 'serve'),
}
EXTRAS = set(TAGS + METRICS + PAIRS) | CHOICES.keys() | {'regions', 'flightStatus'}
POINT_FIELDS = {'broadcast', 'chart', 'method', 'disputed'}


def compact(value):
    return json.dumps(value, allow_nan=False, separators=(',', ':'), ensure_ascii=False).encode()


MOTION = {'responseTime', 'preparation', 'steps'}


def movement(row, marks, cue, shot, stop, ids, clock):
    # A visible split step can have reliable timing but no court coordinate.
    # Keep such marks out of the 3D support list without losing their timing.
    def measured(mark):
        return [mark['elapsed'], mark['bound']] if 'elapsed' in mark else None

    move = row.get('responseMove')
    result = {}
    if move:
        if not cue['response']:
            result['preparation'] = {k: move[k] for k in ('state', 'direction') if k in move}
        elif measured(move):
            result['responseTime'] = measured(move)
    if not cue['sourceClock']:
        return result
    support = {(m['playerId'], m['tMs'], m['kind']) for m in cue['support']}
    steps = []
    # Use the same source mark as replay_cues, including at half-ms ties.
    for m in marks:
        when = clock.event(m['t'], True)
        if not shot['tMs'] < when < stop:
            continue
        player = ids.player(m['player'])
        key = player, when, m['kind']
        status = m['status']
        if status == 'mapped' and key not in support:
            status = 'unmapped'
        step = dict(tMs=when, playerId=player, kind=m['kind'], status=status)
        if status == 'mapped':
            step['shift'] = m['shift']
        if measured(m):
            step['timing'] = measured(m)
        steps.append(step)
    if steps:
        result['steps'] = steps
    return result


def make_chart(project, record, derived, ids, selected, coverage, revision, cues, maps, clock):
    """Re-use the dashboard's scoring and per-shot facts, then select by issued IDs."""
    from coach import facts, point_facts

    rows = facts(dict(stale=False, record=record, derived=derived), project)
    decisions = {ids.points.get(digest(p['pointId'])): p for p in point_facts(record, project, rows)}
    lookup = {ids.shots[key]['shotId']: r for r in rows if (key := digest(r['id'])) in ids.shots}
    source = {r['id']: r for r in rows}
    shots = {s['id']: s for s in record['shots']}

    def entry(row, shot, cue, stop):
        sid = shot['shotId']
        values = {k: row[k] for k in sorted(EXTRAS & row.keys()) if row[k] is not None}
        marks = derived[row['id']].get('footwork', [])
        values.update(movement(row, marks, cue, shot, stop, ids, clock))
        # A wide receiver depth band can still support a first-person
        # preview without qualifying as a measured stance in the report.
        s = shots[row['id']]
        if s.get('opponent') and 'receiver' not in row and derived[s['id']].get('opponentStatus') == 'unstable':
            from coach_record import event_map
            from coach_zones import floor_box
            cal = event_map(maps[s['viewId']], s['t'])
            bounds = floor_box(cal, s['opponent'], s.get('pixelError'))
            if bounds:
                sign = 1 if s['end'] == 'near' else -1
                axes = [sorted(sign*v for v in axis) for axis in bounds]
                if axes[1][0] > 0:
                    values['regions'] = dict(values.get('regions', {}), receiver=axes)
        return dict(shotId=sid, **values)

    points = []
    for point, review in zip(selected, cues['points'], strict=True):
        pid = point['pointId']
        decision = decisions.get(pid, {}) if review['cuts'] else {}
        item = dict(pointId=pid, shots=[])
        for k in sorted(POINT_FIELDS & decision.keys()):
            item[k] = ids.player(decision[k]) if k in ('chart', 'broadcast') else decision[k]
        hits = point['shots']
        if 'opening' in review:
            reply = lookup[hits[0]['shotId']]
            op = review['opening']
            item['opening'] = entry(source[reply['replyTo']], op['shot'], op['cue'], hits[0]['tMs'])
        cut = 0
        for i, shot in enumerate(hits):
            while review['cuts'][cut][1] <= shot['tMs']:
                cut += 1
            stop = review['cuts'][cut][1]
            if i+1 < len(hits):
                stop = min(stop, hits[i+1]['tMs'])
            item['shots'].append(entry(lookup[shot['shotId']], shot, review['shots'][i], stop))
        points.append(item)
    scope = record['scope']
    if scope == 'full' and coverage != 'whole-match':
        scope = 'sample'
    return dict(schema=CHART, revision=revision, date=record.get('date'), scope=scope, points=points)


def events(point, extra, row):
    # An observed opening has a known server and unknown attempt. Keep its
    # local ID without assigning it a first/second-serve statistic.
    if 'opening' in row:
        opening = row['opening']
        yield opening['shot'], extra['opening'], opening['cue']
    yield from zip(point['shots'], extra['shots'], row['shots'], strict=True)


def validate_chart(chart, data, cues, cue_hash):
    check(isinstance(chart, dict) and chart.keys() == {
        'schema', 'sha256', 'cuesSha256', 'revision', 'scope', 'date', 'points'
    } and chart['schema'] == CHART and chart['sha256'] == cues['sha256'] and chart['cuesSha256'] == cue_hash
          and type(chart['revision']) is int and 0 < chart['revision'] <= 2**53-1
          and chart['scope'] in ('full', 'practice', 'sample', 'fragment')
          and (chart['scope'] != 'full' or data['coverage'] == 'whole-match'), 'Invalid match analysis binding')
    day = chart['date']
    check(day is None or isinstance(day, str) and date.fromisoformat(day).isoformat() == day, 'Invalid match date')

    def number(v):
        return type(v) in (float, int) and abs(v) <= 1e8 and math.isfinite(v)

    def pair(v):
        return isinstance(v, list) and len(v) == 2 and all(number(x) for x in v)

    def regions(v):
        return isinstance(v, dict) and v.keys() <= {'feet', 'bounce', 'contact', 'receiver'} and all(
            isinstance(box, list) and len(box) == 2 and all(pair(a) and a[0] <= a[1] for a in box)
            for box in v.values())

    check(isinstance(chart['points'], list) and data['players'] == ['A', 'B'], 'Invalid match players or points')
    check(isinstance(cues.get('hands'), dict) and cues['hands'].keys() == {'A', 'B'}
          and all(v in ('left', 'right', 'unknown') for v in cues['hands'].values()), 'Check player hands')
    for point, extra, row in zip(data['points'], chart['points'], cues['points'], strict=True):
        check(isinstance(row, dict) and isinstance(row.get('cuts'), list) and isinstance(row.get('shots'), list),
              'Invalid match timeline')
        cursor = point['startMs']
        for cut in row['cuts']:
            check(pair(cut) and all(type(t) is int for t in cut) and cursor is not None
                  and cursor <= cut[0] < cut[1], 'Invalid match cut')
            cursor = cut[1]
        check(cursor == point['endMs'] and (row['cuts'][0][0] if row['cuts'] else None) == point['startMs'],
              'Mismatched match cut')
        check(isinstance(extra, dict) and {'pointId', 'shots'} <= extra.keys() <= POINT_FIELDS | {'pointId', 'shots', 'opening'}
              and ('opening' in row) == ('opening' in extra)
              and point['pointId'] == extra['pointId'] == row['pointId'] and isinstance(extra['shots'], list)
              and all(extra[k] in ('A', 'B') for k in ('broadcast', 'chart') if k in extra)
              and ('method' in extra) == ('broadcast' in extra)
              and extra.get('method', 'scoreboard') in ('scoreboard', 'announcement')
              and type(extra.get('disputed', False)) is bool, 'Mismatched match point')
        if 'opening' in row:
            op = row['opening']['shot']
            check(point['shots'] and point['coverage'] == 'partial' and op['playerId'] == point['serverId']
                  and op['playerId'] != point['shots'][0]['playerId'] and op['stroke'] == 'serve'
                  and op['attempt'] is None and op['result'] == 'in' and op['confidence'] in ('medium', 'high')
                  and op['shotId'] == point['pointId'] + '-serve' and row['shots'][0]['phase'] == 'return'
                  and not row['shots'][0]['linked'] and not row['opening']['cue']['linked']
                  and row['cuts'][0][0] <= op['tMs'] < op['bounce']['tMs'] < point['shots'][0]['tMs'] < row['cuts'][0][1],
                  'Invalid opening serve')
        items = list(events(point, extra, row))
        cut = 0
        for i, (shot, fact, cue) in enumerate(items):
            t = shot['tMs']
            while cut < len(row['cuts']) and row['cuts'][cut][1] <= t:
                cut += 1
            check(cut < len(row['cuts']) and row['cuts'][cut][0] <= t, 'Shot outside match cuts')
            begin, stop = row['cuts'][cut]
            if i+1 < len(items):
                stop = min(stop, items[i+1][0]['tMs'])
            check(isinstance(cue, dict) and type(cue['linked']) is bool and type(cue['sourceClock']) is bool
                  and cue['phase'] in ENUMS['phase'] and (cue['phase'] == 'serve') == (shot['stroke'] == 'serve')
                  and cue['spin'] in ENUMS['spin'] and cue['spinBasis'] in ('reported', 'measured', 'inferred', 'unknown')
                  and (cue['spin'] == 'unknown') == (cue['spinBasis'] == 'unknown'), 'Invalid shot context')
            if cue['linked']:
                prev, _, prev_cue = items[i-1]
                check(i and prev['playerId'] != shot['playerId'] and prev['result'] in ('in', 'unknown')
                      and not prev_cue['secondBounceMs'] and shot['stroke'] != 'serve' and prev['tMs'] >= begin,
                      'Invalid reply')
            def inside(ms):
                return cue['sourceClock'] and type(ms) is int and t < ms < stop
            second = cue['secondBounceMs']
            check(second is None or inside(second) and shot['bounce'] and shot['bounce']['tMs'] < second,
                  'Invalid second bounce')
            move = cue['response']
            if move is not None:
                check(isinstance(move, dict) and inside(move['tMs']) and
                      type(move.get('timingErrorMs', 0)) is int and move.get('timingErrorMs', 0) >= 0
                      and move['state'] in ('waiting', 'adjusting', 'splitAir', 'travelling')
                      and move['action'] in ('starts', 'brakes', 'turns', 'continues')
                      and all(move[k] in ('left', 'right', 'forward', 'backward', None)
                              for k in ('toward', 'direction')), 'Invalid movement')
            check(isinstance(cue['support'], list), 'Invalid support')
            for m in cue['support']:
                check(isinstance(m, dict) and inside(m['tMs']) and m['playerId'] in ('A', 'B')
                      and m['kind'] in ('split', 'push', 'brake', 'support')
                      and pair(m['xyM']) and abs(m['xyM'][0]) <= 30 and abs(m['xyM'][1]) <= 50,
                      'Invalid support mark')
            speed = cue['launch']
            if speed is not None:
                check(isinstance(speed, dict) and shot['stroke'] == 'serve'
                      and speed['method'] in ('display', 'radar', 'joint', 'endpoint', 'partial')
                      and number(speed['kph']) and 0 < speed['kph'] < 350, 'Check serve speed')
                bounds = speed['range']
                check((bounds is None and speed['method'] in ('display', 'radar')) or
                      (pair(bounds) and 0 < bounds[0] <= speed['kph'] <= bounds[1] and bounds[0] < bounds[1]),
                      'Check serve speed range')
            check(isinstance(fact, dict) and {'shotId', 'result'} <= fact.keys() <= EXTRAS | MOTION | {'shotId'}
                  and shot['shotId'] == fact['shotId'] == cue['shotId'], 'Mismatched match shot')
            def timing(v, ms):
                return (pair(v) and v[0] > v[1] > 0 and abs(v[0]*1000-(ms-t)) <= 1.001
                        and number(fact.get('contactErrorSeconds')) and fact['contactErrorSeconds'] > 0
                        and v[1] >= fact['contactErrorSeconds'])
            if 'responseTime' in fact:
                check(move is not None and move.get('timingErrorMs') and timing(fact['responseTime'], move['tMs']),
                      'Check movement timing')
            if 'preparation' in fact:
                prep = fact['preparation']
                check(move is None and isinstance(prep, dict) and {'state'} <= prep.keys() <= {'state', 'direction'}
                      and prep['state'] in ('waiting', 'adjusting', 'splitAir', 'travelling')
                      and ('direction' not in prep or prep['state'] == 'travelling' and
                           prep['direction'] in ('left', 'right', 'forward', 'backward')), 'Invalid preparation')
            if 'steps' in fact:
                check(isinstance(fact['steps'], list), 'Invalid step list')
                seen, prior = set(), t
                mapped = {(m['playerId'], m['tMs'], m['kind']) for m in cue['support']}
                for m in fact['steps']:
                    required = {'playerId', 'tMs', 'kind', 'status'}
                    check(isinstance(m, dict) and required <= m.keys() <= required | {'shift', 'timing'}
                          and m['playerId'] in ('A', 'B') and inside(m['tMs']) and m['tMs'] >= prior
                          and m['kind'] in ('split', 'push', 'brake', 'support')
                          and (m['playerId'], m['tMs']) not in seen
                          and m['status'] in ('mapped', 'noError', 'unstable', 'unmapped', 'conflict')
                          and ('timing' not in m or timing(m['timing'], m['tMs'])), 'Invalid step')
                    prior = m['tMs']
                    seen.add((m['playerId'], prior))
                    if m['status'] == 'mapped':
                        check(pair(m.get('shift')) and 0 <= min(m['shift']) and max(m['shift']) <= .85
                              and (m['playerId'], prior, m['kind']) in mapped, 'Invalid mapped step')
                        mapped.remove((m['playerId'], prior, m['kind']))
                    else:
                        check('shift' not in m, 'Unmapped step has coordinates')
                check(not mapped, 'Missing mapped steps')
            for key, value in fact.items():
                if key == 'shotId' or key in MOTION:
                    continue
                if key == 'regions':
                    valid = regions(value)
                elif key == 'flightStatus':
                    valid = isinstance(value, str) and value.isascii() and 1 <= len(value) <= 40 and value.replace('-', '').isalnum()
                elif key in METRICS:
                    valid = number(value)
                elif key in PAIRS:
                    valid = pair(value)
                else:
                    valid = value in (ENUMS[key] if key in TAGS else CHOICES[key])
                check(valid, 'Invalid match fact ' + key)
            from coach_exchange import result
            check(result(dict(fact, stroke=shot['stroke'])) == shot['result'], 'Mismatched reviewed result')


def encode(body, cues, chart):
    data, info = parse(body), parse(cues)
    chart.update(sha256=sha(body), cuesSha256=sha(cues))
    validate_chart(chart, data, info, sha(cues))
    facts = compact(chart)
    check(len(facts) <= CHART_LIMIT, 'Local match facts exceed 12 MiB. Select a shorter reviewed range')
    raw = compact(dict(schema=SCHEMA, analysis=body.decode(), cues=cues.decode(), cuesSha256=sha(cues),
                       coaching=facts.decode(), coachingSha256=sha(facts))) + b'\n'
    check(len(raw) <= LIMIT, 'Match file exceeds 64 MiB. Select a shorter reviewed range')
    return raw


def decode(packet):
    check(packet.keys() == {'schema', 'analysis', 'cues', 'cuesSha256', 'coaching', 'coachingSha256'}
          and packet['schema'] == SCHEMA and all(isinstance(v, str) for v in packet.values()),
          'Expected one Tenmulate match file')
    facts = packet['coaching'].encode()
    check(len(facts) <= CHART_LIMIT and sha(facts) == packet['coachingSha256'], 'Match facts checksum mismatch')
    chart = parse(facts)
    validate_chart(chart, parse(packet['analysis'].encode()), parse(packet['cues'].encode()), packet['cuesSha256'])
    return chart


def audit(data, cues, chart, record, plan, clock):
    """Point-indexed repair queue. Count each problematic contact only once."""
    from collections import Counter, defaultdict
    pending = defaultdict(list)
    for s in record['shots']:
        if s['status'] != 'excluded':
            pending[s['pointId']].append(s)
    queue = []
    reasons = Counter()
    total = tracked = openings = 0
    for n, (p, row, point, selected) in enumerate(zip(
            data['points'], cues['points'], chart['points'], plan['points'], strict=True), 1):
        def add(when, problems, shot=None, sid=None, until=None):
            if not problems:
                return
            reasons.update(problems)
            a, b = next(((a, b) for a, b in row['cuts'] if when is not None and a <= when < b), (None, None))
            queue.append(dict(point=n, shot=shot, shotId=sid, tMs=when, reasons=problems,
                              fromMs=max(a, when-360) if a is not None else None,
                              toMs=min(b, (until or when)+260) if b is not None else None))

        hits = list(events(p, point, row))
        opening = int('opening' in row)
        openings += opening
        if not hits:
            add(p['startMs'], ['no-reviewed-contacts'])
        elif not p['nearId']:
            add(p['startMs'], ['unknown-end'])
        for s in pending[selected['pointId']]:
            # These have no exported shot ID. Never count the local opening twice.
            issue = ('candidate' if s['status'] == 'candidate' else
                     'unreviewed-confidence' if s.get('confidence', 'unknown') == 'unknown' else
                     'serve-attempt' if s['stroke'] == 'serve' and not s.get('attempt') else None)
            if not issue or not row['cuts']:
                continue
            try:
                when = clock.event(s['t'], s.get('clock') == 'source' and bool(s.get('clockEvidence')))
            except ValueError:
                continue  # out-of-recording candidate outside the retained clips
            if (any(a <= when < b for a, b in row['cuts']) and
                    not (opening and issue == 'serve-attempt' and hits[0][0]['tMs'] == when)):
                add(when, [issue])
        for i, (hit, fact, cue) in enumerate(hits):
            total += 1
            problems = ['serve-attempt'] if opening and i == 0 else []
            track = (hit['track'] or {}).get('samples', [])
            if not cue['sourceClock']:
                problems.append('source-clock')
            if hit['confidence'] == 'low':
                problems.append('low-confidence')
            if not hit['feetM'] or not hit['opponentM']:
                problems.append('stance')
            if not track:
                problems.append('flight-' + fact.get('flightStatus', 'missing'))
            elif len(track) < 2 or any(b[0]-a[0] > 400 for a, b in zip(track, track[1:])):
                problems.append('sparse-track')
            else:
                tracked += 1
            until = (hit['bounce'] or {}).get('tMs')
            if i + 1 < len(hits):
                nxt, _, following = hits[i+1]
                if following['linked'] or (opening and not i):
                    until = nxt['tMs']
                    stop = track[-1][0] if track else hit['tMs']
                    if until - stop > 80 or not nxt['track']:
                        problems.append('arrival')
                    if not hit['bounce'] and nxt.get('form') != 'volley':
                        problems.append('check-landing-or-volley')
                elif hit['result'] in ('in', 'unknown') and nxt['stroke'] != 'serve':
                    problems.append('check-cut-or-reply')
            elif hit['result'] == 'unknown':
                problems.append('finish')
            add(hit['tMs'], problems, i+1, hit['shotId'], until)
    return dict(contacts=total, tracked=tracked, unnumberedOpenings=openings, revisit=len(queue),
                reasons=dict(reasons), windows=queue, status='recheck-source' if queue else 'inspect-playback')


def open_match(path, kit, profiles=None, names=None, day=None):
    """Build the dashboard input from reviewed facts. Never accept a serialized DB snapshot."""
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from coach_exchange_series import read_packet, conformance
    body, extra, chart, stamp = read_packet(path)
    check(chart is not None, 'Use match.json from match-export for coaching and profiles')
    with TemporaryDirectory() as folder:
        source = Path(folder) / 'analysis.json'
        source.write_bytes(body)
        conformance(kit, source)
    data, cues = parse(body), parse(extra)
    check(not names or profiles, 'Provide both local profile IDs with the two names')
    check(not profiles or len(profiles) == 2 and all(identifier(k) for k in profiles)
          and len(set(profiles)) == 2, 'Use distinct player IDs in A, B order')
    check(not names or len(names) == 2 and all(0 < len(n.strip()) <= 100 for n in names), 'Check player names')
    check(not day or (day == date.fromisoformat(day).isoformat() and chart['date'] in (None, day)),
          'Use the recorded match date')
    roster = {}
    if profiles:
        for i, slot in enumerate('AB'):
            hand = cues['hands'][slot]
            check(hand in ('left', 'right', 'unknown'), 'Invalid racket hand')
            roster[slot] = dict(id=profiles[i], name=(names or profiles)[i], hand=hand)
    mid = 'match-' + data['analysisId']
    scope = chart['scope']
    rows, points = [], []
    for p, detail, review in zip(data['points'], chart['points'], cues['points'], strict=True):
        point = {k: v for k, v in detail.items() if k in POINT_FIELDS or k == 'pointId'}
        point.update(server=p['serverId'])
        if p['winnerId']:
            point['winner'] = p['winnerId']
        points.append(point)
        shots = list(events(p, detail, review))
        for i, (s, fact, c) in enumerate(shots):
            slot = s['playerId']
            opponent = 'B' if slot == 'A' else 'A'
            sign = 1 if slot == p['nearId'] else -1
            t = s['tMs']
            def relative(xy):
                return [sign*x for x in xy]
            row = {k: v for k, v in fact.items() if k in EXTRAS}
            if 'regions' in row:
                row['regions'] = {k: v for k, v in row['regions'].items() if k != 'receiver'}
                if not row['regions']:
                    del row['regions']
            row.update(id=s['shotId'], match=mid, pointId=p['pointId'], player=slot, t=t/1000,
                       phase=c['phase'], stroke=s['stroke'], spin=c['spin'], spinBasis=c['spinBasis'],
                       surface=data['surface'], confidence=s['confidence'], viewId=p['pointId'], assetId='source',
                       profile=roster.get(slot, {}).get('id'), opponent=roster.get(opponent, {}).get('id'))
            if p['winnerId']:
                row['won'] = p['winnerId'] == slot
            if s['attempt']:
                row['attempt'] = s['attempt']
            if c['linked'] or (i == 1 and 'opening' in review):
                row['replyTo'] = shots[i-1][0]['shotId']
            if s['bounce']:
                row['bounceOffset'] = (s['bounce']['tMs'] - t)/1000
            if c['secondBounceMs'] is not None:
                row['secondOffset'] = (c['secondBounceMs'] - t)/1000
            if p['nearId']:
                for k, xy in (('feet', s['feetM']), ('receiver', s['opponentM']),
                              ('bounce', (s['bounce'] or {}).get('xyM'))):
                    if xy:
                        row[k] = relative(xy)
                if s['track']:
                    row['contact'] = relative(s['track']['samples'][0][1:3])
            if c['launch'] and s['result'] in ('in', 'ace', 'winner'):
                speed = c['launch']
                row.update(speed=speed['kph'], speedMethod=speed['method'])
                if speed['range']:
                    row['speedRange'] = speed['range']
            if c['response']:
                move = c['response']
                row['responseMove'] = dict(player=opponent, offset=(move['tMs']-t)/1000,
                                           **{k: move[k] for k in ('state', 'action', 'toward', 'direction')
                                              if move[k] is not None})
                if 'responseTime' in fact:
                    row['responseMove']['elapsed'], row['responseMove']['bound'] = fact['responseTime']
            elif 'preparation' in fact:
                row['responseMove'] = dict(player=opponent, **fact['preparation'])
            marks = fact.get('steps', c['support'])
            if marks:
                support = {(m['playerId'], m['tMs'], m['kind']): m['xyM'] for m in c['support']}
                row['footwork'] = []
                for m in marks:
                    who, when, kind = m['playerId'], m['tMs'], m['kind']
                    step = dict(player=who, kind=kind, sameTeam=who == slot, offset=(when-t)/1000,
                                status=m.get('status', 'mapped'))
                    if step['status'] == 'mapped':
                        if p['nearId']:
                            step['xy'] = relative(support[who, when, kind])
                            if 'shift' in m:
                                step['shift'] = m['shift']
                        else:
                            step['status'] = 'unmapped'
                    if 'timing' in m:
                        step['elapsed'], step['bound'] = m['timing']
                    row['footwork'].append(step)
            rows.append(row)
    snap = dict(id=mid, date=day or chart['date'], title='Match ' + data['analysisId'][:8],
                profiles=roster, surface=data['surface'], scope=scope, rows=rows, points=points,
                revision=chart['revision'], total=len(rows))
    snap['baselineKey'] = digest(snap)
    return snap, stamp
