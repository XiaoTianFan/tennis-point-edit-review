"""Export selected complete points as a local replay or a baked coaching reel.

The normal export engine owns original verification, clip order, frame and audio
clocks, holds, graphics and approval semantics. No publication or cloud dependency.
"""
import argparse
import base64
import copy
import json
import re
import tempfile
from fractions import Fraction
from pathlib import Path

from local_pages import WEB, page_template
from coach import identities, snapshot
from coach_record import check, load, validate
from local_media import export_video
from local_model import Store, check_export_request, duration, keyed



def selection(store, points, requested):
    with store.locked():
        project = store.get()
        check_export_request(project, requested)
        data = load(store, project)
        check(not data['stale'], 'Reconcile changes to clips and review before exporting')
        validate(data['record'], project)
        match = snapshot(data, project)
    available = {r['pointId'] for r in match['rows']}
    chosen = set(points) if points else available
    check(chosen and chosen <= available, 'Choose live points containing reviewed shots')
    clips = [c for c in project['clips'] if c.get('pointId') in chosen]
    return project, data, clips


def options(clips, width, height, name):
    return dict(scope='selected', clipIds=[c['id'] for c in clips], width=width, height=height, filename=name)


def keys(obj, fields):
    return {k: copy.deepcopy(obj[k]) for k in fields.split() if k in obj}


def portable(project, data, clips):
    """Rebase selected source observations to the edited video, omit local metadata."""
    record = data['record']
    fps = Fraction(str(project['fps']))
    assets = keyed(project['assets'], 'asset')
    views = keyed(record['views'], 'view')
    match = snapshot(data, project)
    eligible = {s['id'] for s in match['rows']}
    source_shots = {s['id']: s for s in record['shots'] if s['id'] in eligible}
    safe = keys(project, 'title fps outputLanguage')
    safe.update(revision=0, players=[keys(p, 'id name') for p in project['players']], clips=[])
    width, height = project['width'], project['height']
    new = dict(views=[], profiles={}, shots=[], cues=[], lessons=[], pointNotes={})
    if 'lineup' in record:
        new['lineup'] = [keys(p, 'id team name') for p in record['lineup']]
    out = dict(record=new, projectRevision=0, maps={}, landmarks={}, derived={}, stale=False,
               history=None, outdated=[])
    converted = {}
    count = 0
    for index, clip in enumerate(clips):
        if clip['pointId'] in record.get('pointNotes', {}):
            new['pointNotes'][clip['pointId']] = record['pointNotes'][clip['pointId']]
        a = assets[clip['assetId']]
        job_start = float(count/fps)
        safe['clips'].append(dict(assetId='replay', id='part-'+str(index), pointId=clip['pointId'],
                                  inFrame=count, outFrame=count+duration(clip)))
        count += duration(clip)
        if clip.get('kind') == 'hold':
            new['views'].append(dict(id='hold-'+str(index), assetId='replay', start=job_start,
                                     stop=float(count/fps), supports='doubles'))
            continue
        t0, t1 = (float(clip[k]/fps) for k in ('inFrame', 'outFrame'))
        def mapped(t):
            if t == t0:
                return job_start
            if t == t1:
                return float(count/fps)
            return job_start + (t - t0)
        ratio = min(width/a['width'], height/a['height'])
        def xy(pair):
            return [v*ratio + (extent-ratio*a[axis])/2
                    for v, extent, axis in zip(pair, (width, height), ('width', 'height'))]
        def mark(m):
            return [mapped(m[0]), *xy(m[1:])]
        for k, v in views.items():
            if v['assetId'] != a['id'] or min(v['stop'],t1) <= max(v['start'],t0):
                continue
            vid = 'view-' + str(len(new['views'])+1)
            new['views'].append(dict(id=vid, assetId='replay', supports=v['supports'],
                                     start=mapped(max(t0, v['start'])), stop=mapped(min(t1, v['stop']))))
            if 'referenceStart' in v:
                new['views'][-1]['referenceStart'] = v['referenceStart'] + max(t0, v['start']) - v['start']
            if 'keyframes' in v:
                new['views'][-1]['moving'] = True
            for cue in record['cues']:
                if cue['viewId'] == k and t0 <= cue['t'] < t1:
                    new['cues'].append(dict(viewId=vid, kind=cue['kind'], t=mapped(cue['t']),
                                            evidence=cue['evidence']))
            for sid, src in source_shots.items():
                if src['viewId'] != k or clip['pointId'] != src['pointId'] or not t0 <= src['t'] < t1:
                    continue
                check(sid not in converted, 'Overlapping source cuts would duplicate a shot')
                s = keys(src, 'id pointId player end phase stroke form spin result confidence status '
                         'evidence pressureEvidence spinBasis spinEvidence note gap continuity balance pressure '
                         'replyTo attempt side miss netTouch arrival spacing movementEvidence twoBounceEvidence')
                s.update(viewId=vid, t=mapped(src['t']))
                if src.get('serveSpeed'):
                    s['serveSpeed'] = keys(src['serveSpeed'], 'kph range method audit firstImpact')
                if src.get('launchCheck'):
                    s['launchCheck'] = keys(src['launchCheck'], 'kph range method audit accepted')
                if src.get('responseMove'):
                    move = src['responseMove']
                    s['responseMove'] = keys(move,'player state direction action toward evidence')
                    if 't' in move:
                        s['responseMove']['t'] = mapped(move['t'])
                if src.get('card'):
                    s['card'] = keys(src['card'], 'value unit timing source')
                    shown = src['card'].get('t')
                    if shown is not None and t0 <= shown < t1:
                        s['card']['t'] = mapped(shown)
                if src.get('serveDepth'):
                    s['serveDepth'] = keys(src['serveDepth'], 'm range basis')
                if src.get('contactPx'):
                    s['contactPx'] = xy(src['contactPx'])
                for kind in ('bounce', 'secondBounce'):
                    if src.get(kind):
                        s[kind] = mark(src[kind])
                for k_track in ('track', 'afterBounce'):
                    if src.get(k_track):
                        s[k_track] = [mark(p) for p in src[k_track]]
                if src.get('rebound'):
                    s['rebound'] = keys(src['rebound'], 'm basis')
                    s['rebound']['t'] = mapped(src['rebound']['t'])
                converted[sid] = s
                new['shots'].append(s)
                d = data['derived'][sid]
                row = keys(d, 'feet bounce opponent feetStatus bounceStatus opponentStatus bounceSensitivity moving regions '
                           'impactInterval netInterval secondBounce secondBounceStatus secondBounceShift secondBounceSensitivity '
                           'contactResidualPx positions positionIssues positionShifts feetShift opponentShift bounceShift')
                if d.get('secondInterval'):
                    row['secondInterval'] = keys(d['secondInterval'], 'before after bound')
                if d.get('secondTime') is not None:
                    row['secondTime'] = mapped(d['secondTime'])
                if d.get('footwork'):
                    steps = [keys(m, 'player kind sameTeam status xy shift bound elapsed t') for m in d['footwork']]
                    for m in steps:
                        m['t'] = mapped(m['t'])
                    row['footwork'] = steps
                    s['footwork'] = [dict(player=m['player'], t=mapped(m['t']), kind=m['kind'], xy=xy(m['xy']))
                                     for m in src['footwork']]
                f = row['flight'] = keys(d['flight'], 'reason path contact crossing clearance heightRange '
                                         'marginRange contactXRange holdoutPx rmsPx flightMeanKph depthSource samplesUsed')
                if f.get('path'):
                    if d['flight'].get('shape'):
                        f['shape'] = keys(d['flight']['shape'], 'liftM bowM')
                    for p in f['path']:
                        p[0] = mapped(p[0])
                    f['crossing'] = mapped(f['crossing'])
                if 'rise' in d:
                    rise = row['rise'] = keys(d['rise'], 'reason stage path point m heightRange '
                                             'holdoutPx rmsPx endpointPx reachPerM')
                    if rise.get('path'):
                        for p in rise['path']:
                            p[0] = mapped(p[0])
                        rise['t'] = mapped(d['rise']['t'])
                        rise['timeRange'] = [mapped(x) for x in d['rise']['timeRange']]
                out['derived'][sid] = row
    check(converted, 'No reviewed shots in the selected edit')
    for s in new['shots']:
        if s.get('replyTo') not in converted:
            s.pop('replyTo', None)
    for a in record.get('lessons', []):
        if a['id'] not in data.get('outdated', []) and set(a['shots']+a.get('comparisons', [])) <= converted.keys():
            new['lessons'].append(keys(a, 'id player title observed interpretation alternative practice test shots comparisons pair'))
    safe['assets'] = [dict(id='replay', frames=count, width=width, height=height)]
    projected = []
    for src in match['rows']:
        if src['id'] not in converted:
            continue
        s = converted[src['id']]
        row = {k:v for k,v in src.items() if k not in ('profile','opponent','partner','replyTo')}
        row.update(match='selection', viewId=s['viewId'], assetId='replay', t=s['t'])
        if 'cardOffset' in row:
            row.pop('cardOffset')
            if 't' in s.get('card',{}):
                row['cardOffset'] = s['card']['t'] - s['t']
        if 'replyTo' in s:
            row['replyTo'] = s['replyTo']
        projected.append(row)
    selected = {c.get('pointId') for c in clips if c.get('kind') != 'hold'}
    points = [x for x in match['points'] if x['pointId'] in selected]
    complete = len(eligible) == len(converted) and len(points) == len(match['points'])
    scope = match['scope'] if complete else 'sample'
    out['current'] = dict(id='selection', title=project['title'], date=None, scope=scope,
                          surface=match['surface'], profiles={}, rows=projected, points=points, total=len(projected))
    if 'teams' in match:
        out['current']['teams'] = match['teams']
    return dict(project=safe, data=out)


def safe_json(value):
    return (json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
            .replace('<','\\u003c').replace('>','\\u003e').replace('&','\\u0026'))


def modules():
    # Module names inside data URLs must resolve via the import map, never file:// fetch.
    result = {}
    for path in sorted(WEB.glob('coach*.js')) + sorted(WEB.glob('coach*.mjs')):
        source = re.sub(r"from '\./(coach[-a-z]*\.m?js)'", r"from 'courtside/\1'", path.read_text(encoding='utf-8'))
        result['courtside/'+path.name] = 'data:text/javascript;base64,'+base64.b64encode(source.encode()).decode()
    return safe_json({'imports': result})


def link_players(sessions, records):
    """Link reviewed rows inside one file by exact ID, using file-local aliases.

    Read only the records selected for this export. No database, profile names,
    training notes, retest keys, prior projects, or other history are included.
    """
    check(len(sessions) == len(records) > 1, 'Add a second session to compare players')
    check(len({r['matchId'] for r in records}) == len(records), 'Choose distinct match IDs')
    aliases, slots = {}, 0
    for number, (part, record) in enumerate(zip(sessions, records), 1):
        match = part['data']['current']
        players = record.get('lineup', part['project']['players'])
        teams = {p['id']:p.get('team', p['id']) for p in players}
        slots += len(players)
        check(set(record['profiles']) == set(teams) and record.get('date'),
              'Set all player IDs and the date for every linked session')
        local = {}
        for player in players:
            key = player['id']
            original = record['profiles'][key]['id']
            # Session aliases share exactly the scope of the comparisons. A
            # doubles appearance alone cannot link a player's singles record.
            alias = aliases.setdefault((len(players), original), 'p' + str(len(aliases)+1))
            local[key] = {'id': alias, 'name': player['name']}
        match.update(id='session-'+str(number), profiles=local, date=record['date'])
        for row in match['rows']:
            key = row['player']
            row.update(match=match['id'], **identities(teams, local, key))
        part['data']['linked'] = True
    check(len(aliases) < slots, 'No shared player ID within the same format in these sessions')


def offline(directories, target, points=None, requested=False, linked=False):
    """One independent HTML file, with only the selected video and coaching text."""
    target = Path(target)
    check(target.suffix.lower() == '.html' and not target.exists(), 'Choose a new HTML file')
    check(not points or len(directories) == 1, 'Point filters apply to one project at a time')
    with tempfile.TemporaryDirectory(prefix='courtside-replay-') as temp:
        selected = [selection(Store(d), points, requested) for d in directories]
        sessions = [portable(p, data, clips) for p, data, clips in selected]
        if linked:
            link_players(sessions, [data['record'] for _, data, _ in selected])
        files = []
        for i, (p, _, clips) in enumerate(selected):
            ratio = min(1, 1280/p['width'], 1080/p['height'])
            dims = [max(2, round(p[k]*ratio/2)*2) for k in ['width','height']]
            result = export_video(p, Path(temp)/str(i), options=options(clips,*dims,'replay.mp4'),
                                  user_requested=requested)
            check(result['frames'] == sessions[i]['project']['assets'][0]['frames'], 'Clock mismatch')
            files.append(Path(result['path']))
        template = page_template('coach-offline.html')
        top, tail = template.split('<!-- VIDEO -->')
        # Inject user text last and only as escaped JSON. No remote dependencies,
        # original paths, internal profiles, revision tokens, or full history.
        top = (top.replace('__MODULES__',modules()).replace('__SESSIONS__',safe_json(sessions)))
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('xb') as f:
            f.write(top.encode('utf-8'))
            for i, path in enumerate(files):
                f.write(f'<script type="application/octet-stream" id="video-{i}">'.encode())
                with path.open('rb') as source:
                    while chunk := source.read(3*1024*1024):
                        f.write(base64.b64encode(chunk))
                f.write(b'</script>')
            f.write(tail.encode('utf-8'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kind', choices=('offline', 'reel'))
    parser.add_argument('directory', type=Path, help='Editor project')
    parser.add_argument('output', type=Path, help='New .html file, or a new private reel directory')
    parser.add_argument('--point', action='append', help='Include a point with all its assigned clips, repeatable')
    parser.add_argument('--add', type=Path, action='append', help='Add another session to the offline page')
    parser.add_argument('--link-players', action='store_true',
                        help='Include dates and shared player identities within this collection only')
    parser.add_argument('--font', help='Path to a TrueType or OpenType font for the reel')
    parser.add_argument('--progressive', action='store_true',
                        help='Reel only. Show marks as play unfolds, omit timelines and result graphics')
    parser.add_argument('--user-requested', action='store_true', help='The user explicitly requested this export')
    args = parser.parse_args()
    if args.kind == 'offline':
        check(not args.progressive, '--progressive applies to a reel')
        offline([args.directory, *(args.add or [])], args.output, args.point, args.user_requested, args.link_players)
    else:
        check(not args.add and not args.link_players, 'Reels use one project per export')
        from coach_reel import reel
        p, data, clips = selection(Store(args.directory), args.point, args.user_requested)
        reel(p, data, clips, args.output, args.font, args.user_requested, progressive=args.progressive)
    print(args.output)


if __name__ == '__main__':
    main()
