"""Project-bound shot evidence. No edits to timing, answers, approvals or score."""
import copy
import hashlib
import json
import math
import re
from datetime import date
from fractions import Fraction

from coach_geometry import (BASE, HALF, SERVICE, calibrate, ground, ground_shift, project,
                            rebound_fit, reconstruct, CV_KEYS)
from local_model import Conflict, keyed, read, review_payload, write
from coach_zones import regions, impact_interval, net_interval

SCHEMA = 'courtside-coach/v1'
ENGINE = ('conditional-arc/v3+ground-check/v6+net/v1+conditional-rebound/v1+shape/v1+footwork/v1+'
          'bounces/v1+regions/v1+intervals/v1')
STEPS = ('support', 'split', 'brake', 'push')
ENUMS = {
    'status': ('candidate', 'reviewed', 'excluded'),
    'end': ('near', 'far'),
    'phase': ('serve', 'return', 'plusOne', 'rally', 'net', 'unknown'),
    'stroke': ('forehand', 'backhand', 'serve', 'overhead', 'tweener', 'unknown'),
    'spin': ('flat', 'slice', 'kick', 'topspin', 'unknown'),
    'spinBasis': ('tentative', 'inferred', 'reported', 'measured', 'unknown'),
    'form': ('drive', 'volley', 'halfVolley', 'drop', 'lob', 'smash', 'unknown'),
    'result': ('in', 'winner', 'ace', 'forced', 'unforced', 'error', 'fault', 'let', 'unknown'),
    'miss': ('net', 'long', 'wide', 'unknown'),
    'netTouch': ('cord', 'possibleCord', 'clear', 'unknown'),
    'pressure': ('attacking', 'neutral', 'defending', 'unknown'),
    'balance': ('stable', 'stretched', 'moving', 'unknown'),
    'arrival': ('set', 'braking', 'running', 'unknown'),
    'spacing': ('jammed', 'free', 'reaching', 'unknown'),
    'side': ('deuce', 'ad', 'unknown'),
    'confidence': ('low', 'medium', 'high', 'unknown'),
}
CUES = ('hit', 'bounce', 'shoes', 'voice', 'crowd', 'commentary', 'net', 'other')


def digest(obj):
    # Browsers round-trip 1.0 as 1. That must not invalidate all cached flights.
    def normalize(value):
        if isinstance(value, dict):
            return {k: normalize(v) for k, v in value.items()}
        if isinstance(value, (tuple, list)):
            return [normalize(v) for v in value]
        if isinstance(value, float) and value.is_integer():
            return int(value)
        return value
    return hashlib.sha256(json.dumps(normalize(obj), ensure_ascii=False, sort_keys=True,
                                     allow_nan=False, separators=(',', ':')).encode()).hexdigest()


def binding(project):
    return digest({k: project.get(k) for k in
                   ('projectId', 'players', 'fps', 'assets', 'clips', 'review', 'answers')})


def review_index(project):
    """Small change inventory. Keep source paths and the text of notes out."""
    groups = {}
    for item in project['clips']:
        groups[item['id']] = [item.get('pointId'), item['inFrame'],
                              item.get('outFrame'), item.get('durationFrames')]
    rows = review_payload(project)['rows']
    return dict(
        fixed=digest([project.get(k) for k in ('projectId', 'players', 'fps', 'assets', 'review')]+[
            {item['id']:{key:value for key,value in item.items()
                         if key not in ('inFrame','outFrame','durationFrames')}
             for item in project['clips']}]),
        clips=groups,
        order=list(groups),
        calls={r['pointId']:dict(
            player=r['scoringPlayerId'], status=r['status'], cause=r['deadBallType'],
            counts=r['countsTowardScore'], note=digest(r['note']),
            fields=digest(r)) for r in rows})


def changed_review(data, project):
    """Compare to the actual saved record. A different source needs manual review."""
    old = data.get('reviewIndex')
    new = review_index(project)
    if not old or old['fixed'] != new['fixed']:
        return dict(blocked='identity', differences=[])
    changes = []
    if old['order'] != new['order']:
        changes.append(dict(kind='order'))
    for k, (pid, *frames) in new['clips'].items():
        before = old['clips'][k][1:]
        if frames != before:
            changes.append(dict(kind='clip', clip=k, pointId=pid, before=before, now=frames))
    for pid, row in new['calls'].items():
        prior = old['calls'][pid]
        if prior['fields'] != row['fields']:
            changes.append(dict(kind='review', pointId=pid,
                                fields=[k for k in row if k != 'fields' and row[k] != prior[k]],
                                before=[prior[k] for k in ('player','cause','status')],
                                now=[row[k] for k in ('player','cause','status')]))
    proposed = dict(data['record'], binding=binding(project))
    try:
        validate(proposed, project)
    except (Conflict, ValueError) as e:
        return dict(blocked='conflict', detail=str(e), differences=changes)
    return dict(binding=proposed['binding'], differences=changes)


SPEED_FIELDS = {'card':'cardReview', 'launchCheck':'launchReview', 'serveSpeed':'speedReview'}


def card_kph(card):
    return card['value'] * (1.609344 if card['unit'] == 'mph' else 1)


def speed_stamp(shot, view, asset, fps, speed, field='serveSpeed'):
    """Bind a source reading to its event, and a fitted speed to its inputs too."""
    event = 'id pointId player end phase t attempt side viewId'.split()
    keys = ('id', 'sourceIdentity', 'sourceMapping', 'width', 'height', 'frames')
    source = {k:asset.get(k) for k in keys}
    if not source['sourceIdentity']:
        source['path'] = asset.get('path')
    camera = None
    if field != 'card' and speed['method'] not in ('radar', 'display'):
        camera = {k:view.get(k) for k in ('marks','keyframes','supports','confirmed','start','stop')}
        event += ('bounce contactPx track afterBounce netTouch miss feet pixelError timingError '
                  'clock clockEvidence serveDepth').split()
    inputs = ['launch-input/v1',source,fps,camera,{k:shot.get(k) for k in event},
              {k:v for k,v in speed.items() if k!='evidenceKey'}]
    if field != 'serveSpeed':
        inputs.append(field)
    elif speed['method'] == 'display' and shot.get('card'):
        inputs.append({k:v for k,v in shot['card'].items() if k!='evidenceKey'})
    return digest(inputs)


def bind_speeds(record, project, previous=None):
    """Keep invalidated estimates for review. Never quietly reuse a changed mapping."""
    shots = record.get('shots')
    if not isinstance(shots, list):
        return
    views = keyed(record['views'], 'view')
    assets = keyed(project['assets'], 'asset')
    old = {s['id']:s for s in (previous or {}).get('shots',[])}
    for shot in shots:
        for field, pending in SPEED_FIELDS.items():
            saved = shot.get(field)
            if not isinstance(saved,dict):
                continue
            view = views[shot['viewId']]
            key = speed_stamp(shot,view,assets[view['assetId']],project['fps'],saved,field)
            prior = old.get(shot['id'],{}).get(field) or {}
            # Repeated submissions of an unchanged draft inherit the original binding.
            previous_body = {k:v for k,v in prior.items() if k!='evidenceKey'}
            if 'evidenceKey' not in saved and saved == previous_body and prior.get('evidenceKey'):
                saved['evidenceKey'] = prior['evidenceKey']
            if saved.get('evidenceKey',key) == key:
                saved['evidenceKey'] = key
                shot.pop(pending,None)
            else:
                shot[pending] = dict(shot.pop(field),accepted=False)


def blank(project):
    fps = Fraction(str(project['fps']))
    return dict(schema=SCHEMA, binding=binding(project), matchId=project['projectId'],
                date=None, surface='unknown', scope='fragment', profiles={}, cues=[], shots=[], lessons=[],
                views=[dict(id=a['id'], assetId=a['id'], start=0, stop=float(a['frames']/fps),
                            supports='doubles', marks={}, confirmed=False) for a in project['assets']])


def check(ok, message):
    if not ok:
        raise ValueError(message)


def number(n):
    return type(n) in (float, int) and math.isfinite(n)


def identifier(value):
    return isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,80}', value)


def label(value, maximum=2000):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= maximum


def participants(record, project):
    """Only the scoring sides live in the timeline. Shot ownership follows individuals."""
    sides = keyed(project['players'], 'scoring side')
    if 'lineup' not in record:
        return {k: dict(id=k, team=k, name=p['name']) for k, p in sides.items()}
    lineup = record['lineup']
    check(isinstance(lineup, list) and len(lineup) == 4, 'Doubles requires four players')
    people = keyed(lineup, 'player')
    check(set(people) == {'A1', 'A2', 'B1', 'B2'}, 'Use local court IDs A1, A2, B1 and B2')
    check(people['A1']['team'] == people['A2']['team'] and people['B1']['team'] == people['B2']['team'],
          'Teammates must share a scoring side')
    check(all(set(p) == {'id', 'name', 'team'} and label(p['name'], 100)
              and p['team'] in sides and p['id'] not in sides for p in lineup),
          'Use distinct player and scoring side IDs, a team and a display name')
    check(all(sum(p['team'] == k for p in lineup) == 2 for k in sides),
          'Doubles requires two players per scoring side')
    return people


def from_keypoints(points, scale_x=1, scale_y=1):
    """Adapt CV candidates to DRAFT marks only, after verifying view and rotation."""
    result = {}
    for p in points:
        if p.get('selected') is not None:
            index = p['keypoint']
            check(type(index) is int and 0 <= index < len(CV_KEYS), 'Unknown model point')
            result[CV_KEYS[index]] = [p['selected']['x'] * scale_x, p['selected']['y'] * scale_y]
    return result


def check_view(view, assets, fps):
    a = assets[view['assetId']]
    if 'referenceStart' in view:
        check(number(view['referenceStart']) and view['referenceStart'] >= 0,
              'Reference time at view start must be nonnegative')
    check(view.get('supports') in ('singles', 'doubles'), 'Specify net supports')
    check(number(view['start']) and number(view['stop']) and
          0 <= view['start'] < view['stop'] <= float(a['frames']/fps) + 1e-6, 'Invalid view range')
    check(type(view['confirmed']) is bool, 'Invalid view confirmation')
    if 'keyframes' in view:
        check(view['marks'] == {} and not view['confirmed'] and isinstance(view['keyframes'], list),
              'A moving view requires separate maps and no fixed confirmation')
        samples = {}
        previous = -1
        for item in view['keyframes']:
            frame = item['frame']
            check(set(item) == {'frame','marks','confirmed'} and type(frame) is int and
                  previous < frame < a['frames'] and
                  view['start'] <= float(frame/fps)+1e-7 < view['stop'] and type(item['confirmed']) is bool,
                  'Use distinct, ordered map frames inside the view')
            cal = calibrate(dict(item, supports=view['supports']), a['width'], a['height'])
            if item['confirmed']:
                check(cal['H'] is not None, f"Cannot confirm frame {frame}: {cal['reason']}")
                cal.update(status='floor', camera=None, reason='moving')
            samples[str(frame)] = cal
            previous = frame
        return dict(status='perFrame',reason='moving',H=None,camera=None,errors={},fps=str(fps),
                    samples=samples)
    cal = calibrate(view, a['width'], a['height'])
    if view['confirmed']:
        check(cal['H'] is not None, 'Cannot confirm this map: ' + str(cal['reason']))
    cal['fps'] = str(fps)
    return cal


def check_move(s, view, players, fps):
    """One opponent's visible preparation and optional action after the strike."""
    move = s['responseMove']
    tag = s['id'] + ': '
    check(isinstance(move, dict) and set(move) <= {
        'player', 'state', 'direction', 'action', 'toward', 't', 'timingError', 'evidence'
    } and isinstance(move.get('player'), str) and move['player'] in players and
        players[move['player']]['team'] != players[s['player']]['team'] and label(move.get('evidence')),
        tag + 'identify an opponent and the visible preparation or action')
    state, action = move.get('state'), move.get('action')
    directions = ('left','right','forward','backward')
    check(state in ('waiting','adjusting','splitAir','travelling') and
          ('direction' not in move or state == 'travelling' and move['direction'] in directions),
          tag + 'direction at contact requires visible travel')
    if state == 'splitAir':
        planted = s.get('opponent') if len(players) == 2 else s.get('positions',{}).get(move['player'])
        check(planted is None, tag + 'an airborne player has no grounded support at contact')
    if 'action' not in move:
        check(not {'t','timingError','toward'} & move.keys(), tag + 'mark the action before timing it')
        return
    t = move.get('t')
    check(number(t) and t < view['stop'] and image_number(t, fps) > image_number(s['t'], fps),
          tag + 'observe an action after the contact frame in this view')
    check(action in ('starts','turns','brakes','continues'), tag + 'invalid movement action')
    check('toward' not in move or move['toward'] in directions, tag + 'check movement direction')
    if action == 'starts':
        check(state in ('waiting','adjusting','splitAir') and 'toward' in move,
              tag + 'a start needs visible preparation and new directional travel')
    else:
        check(state == 'travelling', tag + 'show travel at impact before marking continuation, braking or a turn')
        if action == 'turns':
            check('direction' in move and 'toward' in move and move['direction'] != move['toward'],
                  tag + 'identify the old and new direction')
        elif action == 'continues':
            check('direction' in move and move.get('toward', move['direction']) == move['direction'],
                  tag + 'check continued travel')
        else:
            check('toward' not in move, tag + 'do not infer a new direction from braking')
    if 'timingError' in move:
        check(number(move['timingError']) and 0 < move['timingError'] <= 1,
              tag + 'state the timing limit for the action in seconds')


def check_shot(s, v, a, players, fps):
    tag = s['id'] + ': '
    check(s['player'] in players, tag + 'unknown player')
    check(number(s['t']) and v['start'] <= s['t'] < v['stop'], tag + 'outside view')
    check(label(s['evidence']), tag + 'describe evidence or uncertainty')
    for key, options in ENUMS.items():
        check(s.get(key, 'unknown') in options, tag + 'invalid ' + key)
    for key in ('phase', 'stroke', 'spin', 'result'):
        check(key in s, tag + 'use explicit unknown for ' + key)
    serve = s['phase'] == 'serve'
    check(serve == (s['stroke'] == 'serve'), tag + 'serve phase and stroke must agree')
    check(not s.get('gap') or s.get('replyTo') is None, tag + 'break the link at a gap')
    if s.get('form') == 'volley':
        check(not serve, tag + 'a serve cannot be a volley')
    if s.get('miss', 'unknown') != 'unknown':
        check(s['result'] in ('forced', 'unforced', 'error', 'fault'), tag + 'miss on successful shot')
    if s.get('miss') == 'net':
        check(s.get('netTouch') != 'clear', tag + 'a net miss cannot clear the net')
    if s.get('side', 'unknown') != 'unknown':
        check(serve, tag + 'service court belongs to a serve')
    if serve:
        check(s['result'] in ('in', 'ace', 'winner', 'fault', 'let', 'unknown'), tag + 'serve outcome')
        check(s.get('attempt') is None or (type(s['attempt']) is int and s['attempt'] in (1, 2)), tag + 'attempt')
    else:
        check(s['result'] not in ('ace', 'fault', 'let') and s.get('attempt') is None
              and 'serveSpeed' not in s and s['spin'] != 'kick', tag + 'nonserve has serve data')
    if s['result'] in ('forced', 'unforced'):
        check(label(s.get('pressureEvidence')), tag + 'describe incoming pressure')
    if any(s.get(k, 'unknown') != 'unknown' for k in ('arrival', 'spacing')):
        check(label(s.get('movementEvidence')), tag + 'describe the footwork or room to swing')
    for key in ('note', 'pressureEvidence', 'gap', 'spinEvidence', 'continuity', 'movementEvidence',
                'twoBounceEvidence'):
        if key in s:
            check(label(s[key]), tag + key)
    for key in ('timingError', 'pixelError'):
        if key in s:
            check(number(s[key]) and 0 < s[key] <= (1 if key == 'timingError' else 100), tag + key)
    if 'serveDepth' in s:
        depth = s['serveDepth']
        lo,hi = depth['range']
        check(serve and 'feet' not in s and 'contactPx' in s
              and all(number(x) for x in (lo,depth['m'],hi))
              and 0 < lo < depth['m'] < hi <= 22 and label(depth['basis']),
              tag + 'airborne serve needs contact pixels, independent depth and bounds instead of feet')
    if 'card' in s:
        card = s['card']
        check(isinstance(card, dict) and
              set(card) <= {'value', 'unit', 'timing', 'source', 't', 'evidenceKey'} and
              number(card['value']) and card['unit'] in ('mph', 'km/h') and 0 < card_kph(card) < 350 and
              card['timing'] in ('launch', 'flight', 'unknown') and label(card['source'], 120) and
              ('t' not in card or number(card['t']) and s['t'] <= card['t'] < v['stop']),
              tag + 'check speed graphic, unit, timing and source')
    if 'launchCheck' in s:
        trial = s['launchCheck']
        check(serve and isinstance(trial,dict) and trial['method'] == 'endpoint' and
              trial['accepted'] is False and label(trial['audit']) and
              'bounce' in s and s.get('clock') == 'source' and s.get('timingError') and
              s.get('netTouch') not in ('cord', 'possibleCord') and s.get('miss') != 'net' and
              s['result'] != 'let', tag+'use a separate, unapproved first-flight check')
        lo, hi = trial['range']
        check(all(number(n) for n in (lo, trial['kph'], hi)) and
              0 < lo <= trial['kph'] <= hi and lo < hi and trial['kph'] < 350,
              tag+'check launch sensitivity range')
    for live, pending in SPEED_FIELDS.items():
        if pending in s:
            check(isinstance(s[pending],dict) and s[pending].get('accepted') is False and live not in s,
                  tag+'invalid pending speed evidence')
    if 'serveSpeed' in s:
        speed = s['serveSpeed']
        check(isinstance(speed,dict),tag+'invalid speed')
        if speed['method'] == 'display' and 'card' in s:
            check(s['card']['timing'] == 'launch' and number(speed['kph']) and
                  abs(speed['kph'] - card_kph(s['card'])) < .11,
                  tag+'only a launch reading may supply the displayed initial speed')
        if 'firstImpact' in speed:
            check(speed['method'] in ('endpoint', 'joint') and speed['firstImpact'] in ('net','bounce'),
                  tag + 'firstImpact belongs to a collision-based speed')
            if speed['firstImpact'] == 'net':
                check(s.get('netTouch') == 'cord' or s.get('miss') == 'net',
                      tag + 'confirm a net collision before using it for speed')
        if s.get('netTouch') in ('cord', 'possibleCord') or s.get('miss') == 'net' or s['result']=='let':
            check(speed['method'] not in ('endpoint', 'joint') or speed.get('firstImpact') == 'net',
                  tag + 'possible net contact breaks an uninterrupted speed estimate')
        check(number(speed['kph']) and 0 < speed['kph'] < 350 and
              speed['method'] in ('endpoint', 'partial', 'joint', 'radar', 'display') and
              label(speed['audit']) and speed['accepted'] is True, tag + 'audited launch speed required')
        if speed['method'] not in ('radar', 'display') or 'range' in speed:
            lo, hi = speed['range']
            check(number(lo) and number(hi) and 0 < lo <= speed['kph'] <= hi and lo < hi, tag + 'speed range')
    if 'speedReview' in s:
        pending = s['speedReview']
        check(isinstance(pending,dict) and pending.get('accepted') is False and
              label(pending.get('audit')) and number(pending.get('kph')) and 'serveSpeed' not in s,
              tag+'invalid pending estimate')
    if s['spin'] != 'unknown':
        # Older records with evidence describe visual estimates. They can
        # never be upgraded to a reported or instrumented class by default.
        check(s.get('spinBasis', 'inferred') != 'unknown', tag + 'describe the spin source or keep unknown')
        if s.get('status') == 'reviewed':
            check(label(s.get('spinEvidence')), tag + 'describe the basis for the spin estimate or keep unknown')
    else:
        check(s.get('spinBasis', 'unknown') == 'unknown', tag + 'spin basis without a proposed class')
    if 'rebound' in s:
        r = s['rebound']
        check('bounce' in s and number(r['m']) and 0 < r['m'] < 12 and label(r['basis'])
              and number(r['t']) and s['bounce'][0] < r['t'] < v['stop'], tag + 'reviewed rebound apex required')

    def pixel(p):
        return (isinstance(p, list) and len(p) == 2 and number(p[0]) and number(p[1])
                and 0 <= p[0] <= a['width'] and 0 <= p[1] <= a['height'])

    for key in ('feet', 'opponent', 'contactPx'):
        if key in s:
            check(pixel(s[key]), tag + key)
    if 'responseMove' in s:
        check_move(s, v, players, fps)
    marks = s.get('footwork', [])
    check(isinstance(marks, list), tag + 'footwork must be a list')
    if marks:
        check(label(s.get('movementEvidence')), tag + 'describe the visible supports and gaps')
    last, frames = s['t'], set()
    for step in marks:
        check(isinstance(step, dict) and set(step) <= {
            'player', 'kind', 't', 'xy', 'pixelError', 'timingError'
        } and step.get('player') in players and step.get('kind') in STEPS and pixel(step.get('xy')),
              tag + 'mark a known player, footwork event and visible ground support')
        t = step.get('t')
        check(number(t) and last <= t < v['stop'], tag + 'order steps within this view')
        n = image_number(t, fps)
        check(n > image_number(s['t'], fps) and (step['player'], n) not in frames,
              tag + 'one mark per player per frame after contact')
        frames.add((step['player'], n))
        last = t
        for key, limit in (('timingError', 1), ('pixelError', 100)):
            if key in step:
                check(number(step[key]) and 0 < step[key] <= limit, tag + 'step ' + key)
    if len(players) == 4:
        check('opponent' not in s, tag + 'use individual positions in doubles')
        other = s.get('positions', {})
        check(isinstance(other, dict) and all(k in players and k != s['player'] and pixel(xy)
                                              for k, xy in other.items()),
              tag + 'positions must identify other players. Use feet for the hitter')
    else:
        check('positions' not in s, tag + 'use opponent for singles')
    if 'bounce' in s:
        t, x, y = s['bounce']
        check(number(t) and s['t'] < t < v['stop'] and pixel([x, y]), tag + 'bounce')
    last = s['t'] - 1
    check(isinstance(s.get('track', []), list), tag + 'track')
    for t, x, y in s.get('track', []):
        check(number(t) and s['t'] <= t < s.get('bounce', [v['stop']])[0] and t > last
              and pixel([x, y]), tag + 'track must be ordered from contact until before bounce')
        last = t
    after = s.get('afterBounce', [])
    check(isinstance(after, list) and (not after or 'bounce' in s),
          tag + 'afterBounce requires a first bounce')
    last = s.get('bounce', [0])[0]
    for t, x, y in after:
        check(number(t) and last < t < v['stop'] and pixel([x, y]),
              tag + 'afterBounce must be ordered strictly after the bounce within the view')
        last = t
    if 'secondBounce' in s:
        t, x, y = s['secondBounce']
        check('bounce' in s and s['result'] in ('unknown', 'winner', 'ace', 'in') and
              number(t) and max(last, s.get('rebound', {}).get('t', 0)) < t < v['stop'] and
              image_number(t, fps) > image_number(s['bounce'][0], fps) and pixel([x, y]),
              tag + 'mark a live second bounce after the first bounce and its rebound samples')
    check(type(s.get('fit', False)) is bool, tag + 'fit must be true or false')
    if 'clockEvidence' in s:
        check(label(s['clockEvidence']), tag + 'clockEvidence')
    if s.get('fit'):
        check(s['fit'] is True and s.get('clock') == 'source' and label(s.get('clockEvidence')),
              tag + 'check original timestamps and capture rate before fitting')


def last_observation(s):
    return max(s['t'], s.get('bounce', [-1])[0], s.get('rebound', {}).get('t', -1),
               s.get('responseMove',{}).get('t',-1),
               s.get('secondBounce', [-1])[0],
               s['footwork'][-1]['t'] if s.get('footwork') else -1,
               s['track'][-1][0] if s.get('track') else -1,
               s['afterBounce'][-1][0] if s.get('afterBounce') else -1)


def validate(record, project):
    # This is both a CLI import boundary and a JSON API. Keep failures explicit
    # even for an incomplete edit, such as a broken coordinate array.
    try:
        return _validate(record, project)
    except (KeyError, IndexError, AttributeError, TypeError, OverflowError) as exc:
        raise ValueError('Malformed coaching record or missing field: ' + str(exc)) from exc


def _follow_up(plan, owner):
    """Keep a fixed question and a reference to evidence, never a cached score."""
    check(
        isinstance(plan, dict)
        and set(plan) == {'player', 'baseline', 'key', 'question'}
        and owner == plan['player']
        and identifier(plan['baseline'])
        and re.fullmatch(r'[0-9a-f]{64}', plan['key']),
        'Invalid retest baseline or player ID',
    )
    q = plan['question']
    check(
        isinstance(q, dict)
        and set(q) == {'phase', 'outcome', 'field', 'value', 'against'}
        and q['phase'] in ENUMS['phase'][:-1]
        and q['outcome']
        in (
            'miss',
            'defending',
            'stretched',
            'defensiveReply',
            'stretchedReply',
            'forcedReply',
            'deepReply',
            'shortReply',
            'followMiss',
            'followAttack',
            'followDefending',
        )
        and all(identifier(q[k]) and q[k] != 'unknown' for k in ('field', 'value'))
        and (
            q['against'] is None
            or (identifier(q['against']) and q['against'] not in ('unknown', q['value']))
        ),
        'Invalid retest question',
    )


def _validate(record, project):
    check(all(isinstance(record[k], list) for k in ('shots', 'views', 'cues')),
          'Shots, views and cues must be arrays')
    check(record['schema'] == SCHEMA and identifier(record['matchId']), 'Invalid match or schema')
    if record['binding'] != binding(project):
        raise Conflict('Edit or review changed. Reconcile shots against the current project first.')
    if record.get('date') is not None:
        check(date.fromisoformat(record['date']).isoformat() == record['date'], 'Use YYYY-MM-DD')
    check(record['scope'] in ('full', 'sample', 'fragment', 'practice'), 'Specify coverage')
    check(label(record['surface'], 40), 'Specify surface or unknown')
    players = participants(record, project)
    profiles = record['profiles']
    check(isinstance(profiles, dict) and profiles.keys() <= players.keys(), 'Bad player mapping')
    for p in profiles.values():
        check(identifier(p['id']) and label(p['name'], 100) and
              p.get('hand', 'unknown') in ('left', 'right', 'unknown'), 'Invalid player profile')
        for field in ('focus', 'test'):
            if field in p:
                check(label(p[field], 500), 'Invalid training focus or follow-up test')
        if 'followUp' in p:
            _follow_up(p['followUp'],p['id'])
    check(len({p['id'] for p in profiles.values()}) == len(profiles), 'Players must have distinct IDs')
    assets = keyed(project['assets'], 'asset')
    views = keyed(record['views'], 'view')
    check(bool(views), 'At least one view required')
    fps = Fraction(str(project['fps']))
    maps = {k: check_view(v, assets, fps) for k, v in views.items()}
    if 'lineup' in record:
        check(all(v['supports'] == 'doubles' for v in views.values()), 'Use doubles posts with a pair')
    for a in assets:
        windows = sorted((v['start'], v['stop']) for v in views.values() if v['assetId'] == a)
        check(all(u[1] <= v[0] for u, v in zip(windows, windows[1:])), 'Overlapping camera views')
    points = {}
    for c in project['clips']:
        if c.get('pointId') and c.get('kind') != 'hold':
            points.setdefault((c['pointId'], c['assetId']), []).append(
                (float(c['inFrame']/fps), float(c['outFrame']/fps)))
    notes = record.get('pointNotes', {})
    check(isinstance(notes, dict) and set(notes) <= {k[0] for k in points} and
          all(label(text, 400) for text in notes.values()), 'Point notes must cite real point IDs')
    keyed(record['cues'], 'cue')
    decisions = {row['pointId']: row for row in review_payload(project)['rows']}
    # Side observations require an explicit source. Never copy a proposed
    # winner, a reaction, or a chart into the editor's answers.
    calls = record.get('pointCalls', {})
    check(isinstance(calls, dict) and set(calls) <= {k[0] for k in points},
          'Point observations must cite real point IDs')
    for pid, sources in calls.items():
        check(isinstance(sources, dict) and sources and set(sources) <= {'broadcast', 'chart'} and
              decisions.get(pid, {}).get('countsTowardScore') is not False,
              pid + ': use broadcast or chart for a live point')
        for source, call in sources.items():
            fields = {'winner', 'evidence'} | ({'method'} if source == 'broadcast' else set())
            check(isinstance(call, dict) and set(call) == fields and
                  call['winner'] in {p['team'] for p in players.values()} and label(call['evidence']) and
                  (source == 'chart' or call['method'] in ('scoreboard', 'announcement')),
                  pid + ': cite a verified score change, announcement or independent chart')
    for cue in record['cues']:
        v = views[cue['viewId']]
        check(number(cue['t']) and v['start'] <= cue['t'] < v['stop'] and
              cue['kind'] in CUES and label(cue['evidence']), 'Invalid audio cue')
    shots = keyed(record['shots'], 'shot')
    linked, times, terminals = set(), set(), set()
    ends, servers = {}, {}
    for s in shots.values():
        v = views[s['viewId']]
        a = assets[v['assetId']]
        check((s['pointId'], a['id']) in points, 'Unknown point or source')
        check_shot(s, v, a, players, fps)
        for field in SPEED_FIELDS:
            if s.get(field,{}).get('evidenceKey') is not None:
                check(s[field]['evidenceKey']==speed_stamp(s,v,a,project['fps'],s[field],field),
                      s['id']+': speed evidence needs a new audit')
        if s['status'] == 'excluded':
            continue
        # The editor remains the sole authority for the score. Contradictory
        # proposed labels can coexist while they are still under review.
        decision = decisions.get(s['pointId'], {})
        team = players[s['player']]['team']
        if s['status'] == 'reviewed' and s['phase'] == 'serve':
            check(servers.setdefault(s['pointId'], s['player']) == s['player'],
                  s['id'] + ': different servers within the same point')
        if s['status'] == 'reviewed' and s['result'] in ('ace', 'winner', 'forced', 'unforced', 'error'):
            check(s['pointId'] not in terminals, 'Only one reviewed terminal per point, omit replays')
            terminals.add(s['pointId'])
        if s['status'] == 'reviewed' and decision.get('status') == 'resolved':
            if s['phase'] in ('serve', 'return', 'plusOne') and decision.get('serverId'):
                check((team == decision['serverId']) == (s['phase'] != 'return'),
                      s['id'] + ': role conflicts with resolved server')
            if s['result'] in ('winner', 'ace', 'forced', 'unforced', 'error'):
                check((s['result'] in ('winner', 'ace')) == (team == decision['scoringPlayerId']),
                      s['id'] + ': result conflicts with resolved winner')
        windows = points[s['pointId'], a['id']]
        last_time = last_observation(s)
        check(any(start <= s['t'] <= last_time < stop for start, stop in windows),
              s['id'] + ': shot outside a continuous source interval assigned to this point')
        if 't' in s.get('card',{}):
            # A delayed board change can follow a return. It is not part of the flight.
            check(any(start <= s['t'] <= s['card']['t'] < stop for start,stop in windows),
                  s['id'] + ': speed graphic outside the point clip')
        # End changes between points are expected. Flips within a fixed point/view are not.
        side = (s['pointId'], s['viewId'])
        same = ends.setdefault(side, (team, s['end']))
        check((team == same[0]) == (s['end'] == same[1]),
              s['id'] + ': player changed ends within a point')
        stamp = (v['assetId'], s['t'])
        check(stamp not in times, 'Duplicate contact')
        times.add(stamp)
        if s.get('replyTo') is None:
            continue
        prev = shots[s['replyTo']]
        if 'secondBounce' in prev:
            check(label(s.get('twoBounceEvidence')),
                  s['id'] + ': explain the two-bounce rule in use or break the link')
        previous_view = views[prev['viewId']]
        if previous_view != v:
            check(label(s.get('continuity')) and previous_view['stop'] == v['start'],
                  s['id'] + ': explain continuous play through the camera move or break the link')
        check(prev['id'] not in linked and prev['status'] != 'excluded' and
              previous_view['assetId'] == a['id'] and prev['pointId'] == s['pointId'] and
              any(start <= prev['t'] < s['t'] < stop for start, stop in windows) and
              players[prev['player']]['team'] != team and prev['end'] != s['end'] and
              prev['result'] in ('in', 'unknown') and s['phase'] != 'serve' and
              last_observation(prev) < s['t'],
              s['id'] + ': invalid reply chain')
        check((s['phase'] == 'return') == (prev['phase'] == 'serve') or s['phase'] == 'unknown',
              'A linked serve is followed by its return')
        check(s['phase'] != 'plusOne' or prev['phase'] == 'return', 'Serve +1 must follow return')
        if s.get('form') == 'volley':
            check('bounce' not in prev, s['id'] + ': incoming ball bounced before a volley')
        linked.add(prev['id'])
    last = {}
    for s in sorted(shots.values(), key=lambda r: r['t']):
        if s['status'] == 'excluded':
            continue
        asset_id = views[s['viewId']]['assetId']
        previous = shots.get(last.get(asset_id))
        if previous:
            if 't' in previous.get('responseMove',{}):
                check(image_number(previous['responseMove']['t'],fps) < image_number(s['t'],fps),
                      previous['id'] + ': mark opponent action before the reply frame')
            if previous.get('secondBounce'):
                check(image_number(previous['secondBounce'][0], fps) < image_number(s['t'], fps),
                      previous['id'] + ': second bounce overlaps the next contact frame')
            if previous.get('footwork'):
                check(image_number(previous['footwork'][-1]['t'], fps) < image_number(s['t'], fps),
                      previous['id'] + ': end footwork before the next contact frame')
            check(last_observation(previous) < s['t'],
                  previous['id'] + ': flight overlaps the next contact')
        if s.get('replyTo'):
            check(last.get(asset_id) == s['replyTo'], 'Do not skip a contact in a reply chain')
        last[asset_id] = s['id']
    lessons = record.get('lessons', [])
    check(isinstance(lessons, list), 'Lessons must be a list')
    keyed(lessons, 'lesson')
    for lesson in lessons:
        check(lesson['player'] in players, 'Unknown lesson player')
        for k in ('title', 'observed', 'interpretation', 'alternative', 'practice', 'test'):
            check(label(lesson[k]), lesson['id'] + ': missing ' + k)
        examples, comparisons = lesson['shots'], lesson.get('comparisons', [])
        check(isinstance(examples, list) and examples and isinstance(comparisons, list),
              'Cite the shots behind a coaching suggestion')
        citations = examples + comparisons
        check(all(isinstance(k, str) and k in shots for k in citations) and
              len(citations) == len(set(citations)) and all(
            shots[k]['status'] == 'reviewed' and
            decisions.get(shots[k]['pointId'], {}).get('countsTowardScore') is not False
            for k in citations), 'Cite distinct reviewed shots from live points only')
        if 'pair' in lesson:
            pair = lesson['pair']
            check(isinstance(pair, dict) and set(pair) == {'a', 'b', 'watch'} and
                  pair['a'] in citations and pair['b'] in citations and label(pair['watch'], 260),
                  'Pair two cited shots and give one viewing cue')
            a, b = shots[pair['a']], shots[pair['b']]
            check(a['pointId'] != b['pointId'] and a['player'] == b['player'],
                  'Use two distinct points and the same opening player in a coaching pair')
    return maps


def landing_status(s, xy, error, doubles=False):
    """Check projection against the recorded call. Never adjudicate from pixels."""
    x, y = (v if s['end'] == 'near' else -v for v in xy)
    half = 5.485 if doubles and s['phase'] != 'serve' else HALF
    margins = [half - abs(x), y]
    if s['phase'] == 'serve':
        margins.append(SERVICE - y)
        if s.get('side') in ('ad', 'deuce'):
            margins.append(x if s['side'] == 'ad' else -x)
    else:
        margins.append(BASE - y)
    if s['result'] in ('in', 'ace', 'winner') and min(margins) < 0:
        return 'conflict'
    # A close call is still close when the score or ending is unknown.
    if abs(min(margins)) <= error:
        return 'edge'
    return 'mapped'


def event_error(shot, period):
    if (
        shot.get("clock") == "source"
        and shot.get("clockEvidence")
        and shot.get("timingError")
    ):
        return max(shot["timingError"], period)
    return None


def image_number(seconds, fps):
    return math.floor(seconds * float(Fraction(fps)) + 1e-7)


def event_map(calibration, seconds):
    """A panning view never falls back to a previous, adjacent or interpolated map."""
    if calibration.get('status') != 'perFrame':
        return calibration
    frame = image_number(seconds, calibration['fps'])
    return calibration['samples'].get(str(frame), {'H': None})


def step_marks(shot, cal, teams):
    """Keep support pixels reviewable even without a clock or a usable ground map."""
    result = []
    for mark in shot['footwork']:
        t, who = mark['t'], mark['player']
        team = teams.get(who, who) == teams.get(shot['player'], shot['player'])
        row = dict(t=t, player=who, kind=mark['kind'], sameTeam=team, status='unmapped')
        result.append(row)
        # A support is a different event from ball contact. Do not inherit
        # the ball's pixel error or silently assume a one-frame time bracket.
        if (shot.get('clock') == 'source' and shot.get('clockEvidence') and shot.get('timingError')
                and mark.get('timingError') and cal.get('fps')):
            bound = max(mark['timingError'], 1/float(Fraction(cal['fps']))) + shot['timingError']
            row['bound'] = bound
            if t-shot['t'] > bound + 1e-9:
                row['elapsed'] = t - shot['t']
        mapping = event_map(cal, t)
        if mapping['H'] is None:
            continue
        if 'pixelError' not in mark:
            row['status'] = 'noError'
            continue
        pixel, h = mark['xy'], mapping['H']
        err, shifts = ground_shift(h, pixel, max(mark['pixelError'], mapping['rmsPx'], 1.))
        if err is None or err > .85:
            row['status'] = 'unstable'
            continue
        xy = ground(h, pixel)
        # Do not count landmarks projecting across the net, or where
        # sensitivity straddles the net, towards placement or movement.
        if (xy[1] < 0) != ((shot['end'] == 'near') == team):
            row['status'] = 'conflict'
        elif abs(xy[1]) <= shifts[1]:
            row['status'] = 'unstable'
        else:
            row.update(xy=xy, shift=shifts, status='mapped')
    return result


def derive(record, maps, prior=None):
    views = keyed(record['views'], 'view')
    teams = {p['id']: p['team'] for p in record.get('lineup', [])}
    replies = {s['replyTo']: s for s in record['shots'] if s.get('replyTo')}
    derived = {}
    for s in record['shots']:
        cal = maps[s['viewId']]
        view = views[s['viewId']]
        post = bool(s.get('afterBounce') and s.get('fit') and not s.get('rebound') and not s.get('secondBounce'))
        reply = replies.get(s['id']) if post else None
        moving = cal.get('status') == 'perFrame'
        at_hit = event_map(cal, s['t'])
        at_bounce = event_map(cal, s['bounce'][0]) if 'bounce' in s else at_hit
        context = [at_hit, at_bounce, cal['fps']] if moving else [view, cal]
        if moving and s.get('footwork'):
            context.append([event_map(cal, m['t']) for m in s['footwork']])
        if moving and 'secondBounce' in s:
            context.append(event_map(cal, s['secondBounce'][0]))
        key = digest([s, *context, SCHEMA, ENGINE, reply] + ([teams] if teams else []))
        saved = (prior or {}).get(s['id'], {})
        if saved.get('key') == key and all(saved.get(k, {}).get('reason') != 'scipy'
                                          for k in ('flight', 'rise')):
            derived[s['id']] = saved
            continue
        row = derived[s['id']] = dict(key=key, flight={'reason': 'off'})
        if s['status'] != 'reviewed':
            continue
        if s.get('footwork'):
            row['footwork'] = step_marks(s, cal, teams)
        if s.get('secondBounce') and s.get('clock') == 'source' and s.get('clockEvidence') and (
                s.get('timingError') and cal.get('fps')):
            # A visible event, not a prediction of a future bounce. Quote
            # intervals only if all three event brackets are distinct.
            before = s['bounce'][0] - s['t']
            after = s['secondBounce'][0] - s['bounce'][0]
            bound = 2 * max(s['timingError'], 1 / float(Fraction(cal['fps'])))
            if min(before, after) > bound + 1e-9:
                row['secondInterval'] = dict(before=before, after=after, bound=bound)
        interrupted = s.get('netTouch') in ('cord', 'possibleCord') or s.get('miss') == 'net'
        if interrupted:
            row['flight'] = {'reason': 'interrupted'}
        if moving:
            row['moving'] = True
            if not interrupted:
                row['flight'] = {'reason': 'moving'}
            if post:
                row['rise'] = {'reason': 'moving'}
        elif cal['H'] is None:
            if post:
                row['rise'] = {'reason': 'camera'}
            if s.get('fit') and not interrupted:
                row['flight'] = {'reason': 'camera'}
            continue
        sigma = max(s.get('pixelError', 2.), at_hit.get('rmsPx',0.), 1.)
        for k in ('feet', 'opponent', 'bounce', 'secondBounce'):
            if not s.get(k):
                continue
            pixel = s[k][-2:]
            here = at_bounce if k == 'bounce' else at_hit
            if k == 'secondBounce':
                if 'pixelError' not in s:
                    row[k+'Status'] = 'noError'
                    continue
                here = event_map(cal, s[k][0])
            if here['H'] is None:
                row[k+'Status'] = 'unmapped'
                continue
            err, axes = ground_shift(here['H'], pixel, max(s.get('pixelError',2.), here['rmsPx'], 1.))
            row[k+'Sensitivity'] = err
            if err is None or err > .85:
                row[k+'Status'] = 'unstable'
                continue
            xy = ground(here['H'], pixel)
            if k == 'bounce':
                row['bounceStatus'] = landing_status(s, xy, err, bool(teams))
                if row['bounceStatus'] == 'conflict':
                    row['disputedBounce'] = xy
                    row.pop('secondInterval', None)
                    continue
            # Only the first landing is a placement. A live second bounce
            # may be outside the lines, or even back over the net.
            elif k == 'secondBounce':
                row[k+'Status'] = 'mapped'
                row['secondTime'] = s[k][0]
            elif (xy[1] < 0) != ((s['end'] == 'near') == (k == 'feet')):
                row[k+'Status'] = 'conflict'
                continue
            row[k] = xy
            row[k+'Shift'] = axes
        # Coarse regions have independent support on each axis. They never
        # upgrade an unstable floor point, generate a dot or enable a 3D fit.
        bounds = regions(s, at_hit, at_bounce, view['supports'])
        if 'bounce' in bounds:
            xy = ground(at_bounce['H'], s['bounce'][1:])
            if (not xy or s.get('miss') == 'net' or
                    landing_status(s, xy, 0, bool(teams)) == 'conflict'):
                del bounds['bounce']
        if bounds:
            row['regions'] = bounds
        if teams:
            locations, rejected, shifts = {}, {}, {}
            for player, pixel in s.get('positions', {}).items():
                if at_hit['H'] is None:
                    rejected[player] = 'unmapped'
                    continue
                err, axes = ground_shift(at_hit['H'], pixel, sigma)
                if err is None or err > .85:
                    rejected[player] = 'unstable'
                    continue
                xy = ground(at_hit['H'], pixel)
                near = (s['end'] == 'near') == (teams[player] == teams[s['player']])
                if (xy[1] < 0) != near:
                    rejected[player] = 'conflict'
                    continue
                locations[player] = xy
                shifts[player] = axes
            if row.get('feet'):
                locations[s['player']] = row['feet']
                shifts[s['player']] = row['feetShift']
            row.update(positions=locations, positionIssues=rejected, positionShifts=shifts)
        if moving:
            continue
        if post:
            # A tape deflection before the bounce breaks the first flight.
            # A separately observed bounce-to-strike segment can still stand.
            if not row.get('bounce'):
                row['rise'] = {'reason': row.get('bounceStatus', 'unstable')}
            else:
                row['rise'] = rebound_fit(s, reply, cal, view['supports'])
                if row['rise'].get('stage') == 'apex' and reply.get('form') == 'halfVolley':
                    row['rise'] = {'reason': 'conflict'}
        if s.get('fit') and not interrupted:
            if s.get('serveDepth') and (s['t']-s.get('timingError',0) < view['start'] or
                    s.get('bounce',[s['t']])[0]+s.get('timingError',0) >= view['stop']):
                row['flight'] = {'reason': 'clock'}
            elif row.get('bounceStatus') == 'conflict' or row.get('feetStatus') == 'conflict':
                row['flight'] = {'reason': 'conflict'}
            else:
                row['flight'] = reconstruct(s, cal, view['supports'])
                path = row['flight'].get('path')
                if path:
                    if s.get('contactPx'):
                        # The recorded impact is held outside the trajectory solver.
                        # Allow pixel noise plus motion during the timing bracket.
                        head = project(cal['camera'], [q[1:] for q in path[:2]])
                        drift = math.dist(*head)*s['timingError']/(path[1][0]-path[0][0])
                        error = math.dist(s['contactPx'], head[0])
                        limit = 3*math.hypot(sigma, row['flight']['rmsPx']) + drift
                        row['contactResidualPx'] = error
                        row['contactLimitPx'] = limit
                        if error > limit:
                            row['flight'] = {'reason': 'contact'}
                            continue
                    # Sampled integral of the fitted pre-bounce path. This is a
                    # conditional mean, deliberately separate from serve launch.
                    length = sum(math.dist(a[1:], b[1:]) for a, b in zip(path, path[1:]))
                    row['flight']['flightMeanKph'] = 3.6 * length / (path[-1][0] - path[0][0])
                elif (row['flight'].get('reason') in ('unstable', 'samples', 'span') and
                      cal.get('status') == 'spatial' and s.get('timingError') and
                      s.get('clock') == 'source' and s.get('clockEvidence') and
                      s.get('balance') != 'stretched' and s.get('spacing') != 'reaching' and
                      s['t'] - s['timingError'] >= view.get('start', 0) and
                      s.get('bounce', [s['t']])[0] + s['timingError'] < view.get('stop', 0)):
                    # A separate, partial reading. Never relax the checks on the
                    # original flight or retry a contradiction or camera failure.
                    height = impact_interval(cal, view['supports'], s, bounds.get('feet'))
                    if height:
                        row['impactInterval'] = height
                    net = net_interval(s, cal, view['supports'], bounds)
                    if net:
                        row['netInterval'] = net
    return derived


def check_lessons(data, initial=False):
    """Recheck coaching interpretations after a change to the underlying play."""
    r = data['record']
    data['outdated'] = []
    if not r.get('lessons') or data['stale']:
        return
    participants = {side: [p['id'], p['name'], p.get('hand', 'unknown')]
                    for side, p in r['profiles'].items()}
    basis = digest([r['binding'], r['scope'], r['surface'], participants, r.get('pointNotes', {}),
                    r['shots'], r['views'], r['cues'], ENGINE] + ([r['lineup']] if 'lineup' in r else [])
                   + ([r['pointCalls']] if r.get('pointCalls') else []))
    for lesson in r['lessons']:
        if initial:
            lesson.setdefault('basis', basis)
        if lesson.get('basis') != basis:
            data['outdated'].append(lesson['id'])


def load(store, project):
    path = store.directory / 'coach.json'
    if not path.exists():
        record = blank(project)
        return dict(revision=0, record=record, maps=validate(record, project), derived={}, stale=False, outdated=[])
    data = read(path)
    data['stale'] = data['record']['binding'] != binding(project)
    if data['stale']:
        data['changes'] = changed_review(data, project)
    else:
        bind_speeds(data['record'],project)
    if not data['stale'] and data.get('engine') != ENGINE:
        data['maps'] = validate(data['record'], project)
        data['derived'] = derive(data['record'], data['maps'])
        data['engine'] = ENGINE
    check_lessons(data)
    return data


def save(store, record, revision):
    with store.locked():
        project = store.get()
        previous = load(store, project)
        if type(revision) is not int or revision != previous['revision']:
            raise Conflict('Coaching record changed. Reopen before editing.')
        record = copy.deepcopy(record)
        try:
            bind_speeds(record,project,previous['record'])
        except (KeyError,IndexError,AttributeError,TypeError) as exc:
            raise ValueError('Invalid coaching record or speed input') from exc
        maps = validate(record, project)
        derived = derive(record, maps, previous['derived'])
        result = dict(revision=revision+1, engine=ENGINE, record=record, maps=maps, derived=derived, stale=False,
                      reviewIndex=review_index(project))
        check_lessons(result, initial=True)
        if revision:
            previous.pop('changes', None)
            write(store.directory / 'coach-history' / f'{revision:06}.json', previous)
        write(store.directory / 'coach.json', result)
    return result
