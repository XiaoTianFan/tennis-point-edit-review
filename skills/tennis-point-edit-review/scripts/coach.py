"""Portable shot ledger CLI and opt-in local profile library."""
import argparse
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from fractions import Fraction
from pathlib import Path

from coach_record import (Conflict, ENGINE, SPEED_FIELDS, binding, card_kph, check, digest, from_keypoints, keyed, participants,
                          load, read, save, write)
from coach_geometry import landmarks
from local_model import Store, review_payload
from output_language import resolve_language


def identities(teams, profiles, player):
    """One profile per person. A pair is independent of order and profile IDs cannot contain '+'."""
    home = teams[player]
    peers = [k for k in teams if teams[k] == home and k != player]
    away = [k for k in teams if teams[k] != home]
    result = dict(profile=profiles.get(player, {}).get('id'), opponent=None)
    if all(k in profiles for k in away):
        result['opponent'] = '+'.join(sorted(profiles[k]['id'] for k in away))
    if peers:
        result.update(partner=profiles.get(peers[0], {}).get('id'), team=home)
    return result


def speed_comparison(row, shot):
    """Match like quantities only. A board cannot validate its own reading."""
    card = shot.get('card')
    if not card:
        return
    row.update(cardValue=card['value'], cardUnit=card['unit'], cardTiming=card['timing'],
               cardKph=card_kph(card))
    if 't' in card:
        row['cardOffset'] = card['t'] - shot['t']
    if card['timing'] == 'launch' and shot.get('launchCheck'):
        trial = shot['launchCheck']
        row.update(trialKph=trial['kph'], trialRange=trial['range'])
    elif card['timing'] == 'flight' and row.get('flightMeanKph') and row.get('placement') != 'conflict':
        row['trialKph'] = row['flightMeanKph']
    if 'trialKph' in row:
        row['paceGapKph'] = row['trialKph'] - row['cardKph']


def motion_observation(row, shot, fps):
    move = shot.get('responseMove')
    if not move:
        return
    entry = {k:move[k] for k in ('player','state','direction','action','toward') if k in move}
    row['responseMove'] = entry
    if 't' not in move:
        return
    dt = entry['offset'] = move['t'] - shot['t']
    if not move.get('timingError') or not row.get('contactErrorSeconds'):
        return
    period = 1/float(Fraction(fps))
    bound = max(period, row['contactErrorSeconds']) + max(period, move['timingError'])
    if dt > bound + 1e-9:
        entry.update(elapsed=dt, bound=bound)


def facts(data, project):
    """Small, media-free rows for aggregation. Normalize end changes by 180 degrees."""
    if data['stale']:
        raise Conflict('Reconcile changed source, clips or review before analysis')
    r = data['record']
    answers = {x['pointId']: x for x in review_payload(project)['rows']}
    assets = {v['id']: v['assetId'] for v in r['views']}
    teams = {k: p['team'] for k, p in participants(r, project).items()}
    rows = []
    for s in r['shots']:
        decision = answers.get(s['pointId'], {})
        if s['status'] != 'reviewed' or decision.get('countsTowardScore') is False:
            continue
        d = data['derived'][s['id']]
        sign = 1 if s['end'] == 'near' else -1
        row = {k: s[k] for k in ('id', 'pointId', 't', 'phase', 'stroke', 'spin', 'form',
                                 'result', 'pressure', 'balance', 'attempt', 'side', 'miss',
                                 'confidence', 'netTouch', 'replyTo', 'arrival', 'spacing') if k in s}
        # Keep a doubtful interpretation in the local evidence and replay.
        # Never use it as this shot's or the next hitter's incoming class.
        row['spinBasis'] = s.get('spinBasis', 'unknown' if s['spin'] == 'unknown' else 'inferred')
        if row['spinBasis'] == 'tentative':
            row['spin'] = 'unknown'
        if s.get('bounce'):
            row['bounceOffset'] = s['bounce'][0] - s['t']
        if s.get('secondBounce'):
            row['secondOffset'] = s['secondBounce'][0] - s['t']
            row['secondPosition'] = d.get('secondBounceStatus', 'unmapped')
            if d.get('secondInterval'):
                times = d['secondInterval']
                row.update(secondSeconds=times['before']+times['after'], secondErrorSeconds=times['bound'],
                           secondPreSeconds=times['before'], secondPostSeconds=times['after'],
                           secondPreErrorSeconds=times['bound'], secondPostErrorSeconds=times['bound'])
        # The playhead is always useful for navigation. A duration is a
        # physical observation only on a checked, real-time source clock.
        if s.get('clock') == 'source' and s.get('clockEvidence') and s.get('timingError'):
            row['contactErrorSeconds'] = s['timingError']
            if 'bounce' in s and d.get('bounceStatus') != 'conflict':
                # Same event bracket as the first-flight fit. Store a duration
                # so trimming dead time never changes the physical intervals.
                row['toBounceSeconds'] = s['bounce'][0] - s['t']
        row.update(match=r['matchId'], player=s['player'], surface=r['surface'],
                   viewId=s['viewId'], assetId=assets[s['viewId']],
                   placement=d.get('bounceStatus', 'unknown'), flightStatus=d['flight'].get('reason') or 'estimated',
                   **identities(teams, r['profiles'], s['player']))
        if d.get('regions'):
            row['regions'] = {field: [sorted(sign*v for v in axis) for axis in bounds]
                              for field, bounds in d['regions'].items()}
        if d.get('positions'):
            row['positions'] = {k: [sign*x for x in xy] for k, xy in d['positions'].items()}
            if d.get('positionShifts'):
                row['positionShifts'] = d['positionShifts']
        if d.get('footwork'):
            row['footwork'] = []
            for mark in d['footwork']:
                entry = {k: mark[k] for k in ('player', 'kind', 'sameTeam', 'status', 'shift',
                                               'elapsed', 'bound') if k in mark}
                # Relative replay offset survives cuts and pauses. Only
                # elapsed carries physical timing after source checks.
                entry['offset'] = mark['t'] - s['t']
                if mark.get('xy'):
                    entry['xy'] = [x * sign for x in mark['xy']]
                row['footwork'].append(entry)
        for k in ('feet', 'opponent', 'bounce', 'secondBounce'):
            if d.get(k):
                field = 'receiver' if k == 'opponent' else k
                row[field] = [x * sign for x in d[k]]
                if d.get(k+'Shift'):
                    row[field+'Shift'] = d[k+'Shift']
        if s.get('serveSpeed') and s['result'] in ('in', 'ace', 'winner'):
            row['speed'] = s['serveSpeed']['kph']
            row['speedMethod'] = s['serveSpeed']['method']
            if 'range' in s['serveSpeed']:
                row['speedRange'] = s['serveSpeed']['range']
        if s.get('rebound') and row['placement'] != 'conflict':
            row.update(rebound=s['rebound']['m'], reboundMethod='documented', reboundStage='apex')
        elif d.get('rise', {}).get('stage'):
            rise = d['rise']
            row.update(reboundMethod='estimated', reboundStage=rise['stage'])
            if rise['stage'] == 'apex':
                row['rebound'] = rise['m']
                if rise.get('heightRange'):
                    row['reboundRange'] = rise['heightRange']
        f = d['flight']
        if 'impactInterval' in d:
            row['impactInterval'] = d['impactInterval']
        if 'netInterval' in d:
            row['netInterval'] = d['netInterval']['margin']
            row['netWindow'] = d['netInterval']['window']
        if f.get('path'):
            row.update(contact=[sign*f['contact'][0], sign*f['contact'][1]],
                       height=f['contact'][2], clearance=f['clearance'], flightMeanKph=f.get('flightMeanKph'),
                       depthSource=f.get('depthSource','feet'))
            for k in ('heightRange','marginRange','contactXRange'):
                if k in f:
                    row[k] = sorted(x*sign for x in f[k]) if k=='contactXRange' else f[k]
        if decision.get('status') == 'resolved':
            row['won'] = decision['scoringPlayerId'] == teams[s['player']]
        speed_comparison(row, s)
        motion_observation(row, s, project['fps'])
        rows.append(row)
    reviewed = {row['id'] for row in rows}
    for row in rows:
        if row.get('replyTo') not in reviewed:
            row.pop('replyTo', None)
    return rows


def point_facts(record, project, rows):
    """One entry per live timeline point, even without a reviewed contact.

    A point-level broadcast or chart observation lives in a separate column.
    The dashboard never fills in missing review decisions from shot outcomes.
    """
    decisions = {x['pointId']: x for x in review_payload(project)['rows']}
    ids = dict.fromkeys(c['pointId'] for c in project['clips']
                        if c.get('pointId') and c.get('kind') != 'hold')
    servers = {s['pointId']: s.get('team', s['player']) for s in rows if s['phase'] == 'serve'}
    endings = {s['pointId']:s for s in rows if s['result'] in ('winner','ace','forced','unforced','error')}
    points = []
    for pid in ids:
        d = decisions.get(pid, {})
        if d.get('countsTowardScore') is False:
            continue
        server = d.get('serverId') or servers.get(pid)
        if pid in servers and servers[pid] != server:
            server = None  # Unreconciled roles do not support a split.
        entry = dict(pointId=pid, server=server)
        if d.get('status') == 'resolved':
            entry['winner'] = d['scoringPlayerId']
        for source, call in record.get('pointCalls', {}).get(pid, {}).items():
            entry[source] = call['winner']
            if source == 'broadcast':
                entry['method'] = call['method']
        # Keep disagreements auditable. Neither source can confirm a review.
        seen = {entry[k] for k in ('winner', 'broadcast', 'chart') if k in entry}
        terminal = endings.get(pid)
        if len(seen) > 1 or (seen and terminal and
                ((terminal.get('team', terminal['player']) in seen) != (terminal['result'] in ('ace', 'winner')))):
            entry['disputed'] = True
        points.append(entry)
    return points


def snapshot(data, project):
    r = data['record']
    rows = facts(data, project)
    points = point_facts(r, project, rows)
    # Private evidence, media paths and arbitrary extra profile fields stay in the project.
    profiles = {
        k: {
            field: value
            for field, value in p.items()
            if field in ('id', 'name', 'hand', 'focus', 'test', 'followUp')
        }
        for k, p in r['profiles'].items()
    }
    # Coaching questions and notes may change without invalidating a retest.
    # Outcome, geometry, scope, opponents or a revised event model may not.
    key = digest(
        [
            ENGINE,
            r['matchId'],
            r['date'],
            r['scope'],
            r['surface'],
            rows,
            points,
            {k: p['id'] for k, p in profiles.items()},
        ]
    )
    snap = dict(
        id=r['matchId'],
        baselineKey=key,
        title=project['title'],
        date=r['date'],
        scope=r['scope'],
        surface=r['surface'],
        profiles=profiles,
        revision=data['revision'],
        total=len(r['shots']),
        rows=rows,
        points=points,
    )
    if 'lineup' in r:
        snap['teams'] = {k: p['team'] for k, p in participants(r, project).items()}
        snap['baselineKey'] = digest([key, snap['teams']])
    return snap


def _index_people(db, match):
    # One row per participating player. A fresh project can offer the roster
    # without sending every other player's shot history to the browser.
    db.execute('DELETE FROM participants WHERE match=?', (match['id'],))
    db.executemany(
        'INSERT INTO participants(match,player,day,details) VALUES(?,?,?,?)',
        [
            (match['id'], p['id'], match['date'], json.dumps(p, ensure_ascii=False))
            for p in match['profiles'].values()
        ],
    )


def _publish(db, project, data):
    _save_snapshot(db, project['projectId'], snapshot(data, project))


def match_player(slot_or_id, profiles):
    """File reports can refer to a stable slot or a mapped local ID."""
    if slot_or_id in ('A', 'B'):
        return slot_or_id
    for slot, profile in profiles.items():
        if profile['id'] == slot_or_id:
            return slot
    raise ValueError('For match.json select --player A or B, or a player ID supplied in --profiles')


def _save_snapshot(db, project_id, snap, *, imported=False):
    check(
        snap['date'] and len(snap['profiles']) == (4 if snap.get('teams') else 2) and
        (snap['rows'] or any(p.get('winner') for p in snap['points'])),
        'Set a date, all player IDs and review shots or resolve at least one point first',
    )
    db.execute('BEGIN IMMEDIATE')
    db.execute(
        'CREATE TABLE IF NOT EXISTS matches (id TEXT PRIMARY KEY, project TEXT UNIQUE, '
        'revision INTEGER, fingerprint TEXT, body TEXT)'
    )
    # Avoid collisions and silently replaying old backups across project copies.
    old = db.execute(
        'SELECT id,project,revision,fingerprint FROM matches WHERE id=? OR project=?',
        (snap['id'], project_id),
    ).fetchall()
    fingerprint = digest(snap)
    for mid, pid, rev, fp in old:
        if (
            mid != snap['id']
            or pid != project_id
            or rev > snap['revision']
            or (rev == snap['revision'] and fp != fingerprint)
        ):
            raise Conflict('Match ID collision or newer snapshot in the library')
    if imported and old:
        body, = db.execute('SELECT body FROM matches WHERE id=?', (snap['id'],)).fetchone()
        previous = json.loads(body)
        if {k: v['id'] for k, v in previous['profiles'].items()} != {k: v['id'] for k, v in snap['profiles'].items()}:
            raise Conflict('Check the existing A/B profile mapping before importing a correction')
        if old[0][3] == fingerprint:
            return False
    db.execute(
        'INSERT OR REPLACE INTO matches VALUES(?,?,?,?,?)',
        (
            snap['id'],
            project_id,
            snap['revision'],
            fingerprint,
            json.dumps(snap, ensure_ascii=False, allow_nan=False),
        ),
    )
    db.execute(
        'CREATE TABLE IF NOT EXISTS participants (match TEXT, player TEXT, day TEXT, '
        'details TEXT, PRIMARY KEY(match,player))'
    )
    db.execute('CREATE INDEX IF NOT EXISTS participants_by_player ON participants(player,day)')
    _index_people(db, snap)
    # Migrate legacy libraries only on an explicit write. No paths or media.
    for (body,) in db.execute(
        'SELECT body FROM matches WHERE NOT EXISTS '
        '(SELECT 1 FROM participants WHERE participants.match=matches.id)'
    ).fetchall():
        _index_people(db, json.loads(body))
    return True


def library(path, project, data, publish=False):
    """Only the CLI chooses the path. Return relevant sessions and the latest roster."""
    if not path:
        check(not publish, 'Launch with --library FILE to record match history')
        return None, []
    if str(path) == ':memory:':
        raise ValueError('Use a persistent file')
    path = Path(path).resolve()
    if publish:
        path.parent.mkdir(parents=True, exist_ok=True)
    elif not path.exists():
        return [], []
    ids = {p['id'] for p in data['record']['profiles'].values()}
    roster = {}
    history = []
    # A view-only connection must never create a file, table or index.
    uri = path.as_uri() + ('?mode=rwc' if publish else '?mode=ro')
    with closing(sqlite3.connect(uri, uri=True)) as db, db:
        if publish:
            _publish(db, project, data)
        else:
            db.execute('BEGIN')
        tables = {k for (k,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'matches' not in tables:
            return [], []
        if 'participants' not in tables:
            # Compatible with the first archive, until its next explicit publish.
            for (body,) in db.execute(
                'SELECT body FROM matches WHERE project<>? ORDER BY id', (project['projectId'],)
            ):
                m = json.loads(body)
                for p in m['profiles'].values():
                    if p['id'] not in roster or roster[p['id']][0] < m['date']:
                        roster[p['id']] = m['date'], p
                if any(p['id'] in ids for p in m['profiles'].values()):
                    history.append(m)
            return history, [p for _, p in roster.values()]
        # Break ties by most recent publication, without relying on match IDs.
        for key, profile in db.execute(
            'SELECT p.player,p.details FROM participants p JOIN matches m ON m.id=p.match '
            'WHERE m.project<>? ORDER BY p.day DESC, p.rowid DESC',
            (project['projectId'],),
        ):
            if key not in roster:
                roster[key] = json.loads(profile)
        if ids:
            placeholders = ','.join('?' for _ in ids)
            query = (
                'SELECT body FROM matches WHERE project<>? AND id IN '
                f'(SELECT match FROM participants WHERE player IN ({placeholders})) ORDER BY id'
            )
            history = [json.loads(row[0]) for row in db.execute(query, (project['projectId'], *ids))]
    return history, list(roster.values())


def bundle(store, path=None, request=None):
    saved = None
    if request is not None:
        check(isinstance(request, dict) and request.get('action') in ('save', 'publish', 'reconcile')
              and type(request.get('revision')) is int, 'Expected an action and integer revision')
        if request['action'] == 'save':
            saved = save(store, request['record'], request['revision'])
        elif request['action'] == 'reconcile':
            p = store.get()
            pending = load(store,p)
            changes = pending.get('changes', {})
            if (not pending['stale'] or changes.get('blocked') or
                    type(request.get('projectRevision')) is not int or
                    request.get('projectRevision') != p['revision'] or
                    request.get('binding') != changes.get('binding') or
                    request.get('checked') is not True):
                raise Conflict('Review the current edit and its contacts before continuing')
            # save takes a write lock, checks revision, binding, and validates again.
            saved = save(store, dict(pending['record'],binding=changes['binding']), request['revision'])
    with store.locked():
        p = store.get()
        data = load(store, p)
        if saved and (data['revision'] != saved['revision'] or data['stale']):
            raise Conflict('Project changed again after saving, reopen the editor')
        publish = request and request['action'] == 'publish'
        if publish and (request['revision'] != data['revision'] or data['stale']):
            raise Conflict('Reload before recording this match')
        try:
            history, roster = library(path, p, data, publish)
        except sqlite3.Error as exc:
            raise ValueError('Cannot read or write the coaching library') from exc
        current = None if data['stale'] else snapshot(data, p)
        return dict(
            **data,
            current=current,
            history=history,
            roster=roster,
            projectRevision=p['revision'],
            landmarks={k: landmarks(k) for k in ('singles', 'doubles')},
        )


def start(directory, source, language, points=None, names=None, title=None, doubles=None):
    """One source and one or more bounded rallies. Never infer scores or links."""
    from fractions import Fraction
    from tempfile import TemporaryDirectory
    from coach_record import blank, identifier, label, number
    from local_editor import initialize
    from local_media import direct_media
    from source_binding import verify_original

    folder = Path(directory).resolve()
    check(not folder.exists(), 'Choose a new project directory')
    path = Path(source).resolve()
    if path.name.lower().endswith('.media.json'):
        asset = read(path)
        verify_original(asset)
    else:
        asset = direct_media(path)
    check(language in ('en', 'zh-CN'), 'Use en or zh-CN')
    en = language == 'en'
    if doubles is not None:
        check(len(doubles) == 4 and all(label(n, 100) for n in doubles), 'Name all four players')
        names = names or (('Team A', 'Team B') if en else ('组合 A', '组合 B'))
    names = names or (('Player A', 'Player B') if en else ('球员 A', '球员 B'))
    check(len(names) == 2 and all(label(s, 100) for s in names), 'Name both players or leave both unknown')
    players = [dict(id=k, name=n) for k, n in zip('AB', names)]
    rate = Fraction(str(asset['fps']))
    if points is None:
        points = [dict(inFrame=0, outFrame=asset['frames'])]
    check(isinstance(points, list) and points, 'Supply a non-empty list of points')
    frames = {'inFrame', 'outFrame'}
    times = {'inSeconds', 'outSeconds'}
    fields = {'pointId', 'serverId', 'note', 'shots', 'cues', 'pointCall'} | frames | times
    calls = {}
    clips, review, views, shots, cues, notes = [], [], [], [], [], {}
    end = 0
    for i, row in enumerate(points, 1):
        check(isinstance(row, dict) and row.keys() <= fields, 'Unexpected point field')
        if row.keys() & frames:
            check(frames <= row.keys() and not row.keys() & times, 'Use one pair of frame or second bounds')
            lo, hi = row['inFrame'], row['outFrame']
        else:
            check(all(number(row.get(k)) for k in times), 'Supply inSeconds and outSeconds')
            lo, hi = (round(Fraction(str(row[k])) * rate) for k in ('inSeconds', 'outSeconds'))
        check(
            type(lo) is int and type(hi) is int and end <= lo < hi <= asset['frames'],
            'Points must be in order, disjoint and inside the source',
        )
        end = hi
        a, b = (float(n / rate) for n in (lo, hi))
        pid, vid = row.get('pointId', f'P{i:03}'), f'view-{i}'
        check(identifier(pid), 'Invalid point ID')
        note = row.get('note')
        if note is not None:
            notes[pid] = note
        if 'pointCall' in row:
            calls[pid] = row['pointCall']
        clips.append(dict(id=f'clip-{i}', assetId='source', pointId=pid, inFrame=lo, outFrame=hi))
        review.append(
            dict(
                pointId=pid,
                reviewId=f'R{i:03}',
                serverId=row.get('serverId'),
                gameNumber=None,
                serveNumber=None,
                mainStartSeconds=a,
                reviewStartSeconds=a,
                sourceRangesSeconds=[[a, b]],
                initial={},
                reason=note or ('Check point outcome' if en else '待核该分归属'),
            )
        )
        views.append(
            dict(id=vid, assetId='source', start=a, stop=b, supports='doubles', marks={}, confirmed=False)
        )
        for key in ('shots', 'cues'):
            check(isinstance(row.get(key, []), list), key + ' must be a list')
        for j, s in enumerate(row.get('shots', []), 1):
            check(
                isinstance(s, dict)
                and {'t', 'end', 'player', 'evidence'} <= s.keys()
                and not {'viewId', 'pointId'} & s.keys(),
                'Supply t, end, player and evidence within each point',
            )
            serve = s.get('stroke') == 'serve' or s.get('phase') == 'serve'
            shot = dict(
                id=f'{pid}-{j:02}',
                pointId=pid,
                viewId=vid,
                status='candidate',
                stroke='serve' if serve else 'unknown',
                phase='serve' if serve else 'unknown',
                result='unknown',
                spin='unknown',
            )
            shot.update(s)
            shots.append(shot)
        for j, cue in enumerate(row.get('cues', []), 1):
            check(
                isinstance(cue, dict) and {'t', 'kind', 'evidence'} <= cue.keys() and 'viewId' not in cue,
                'Supply cue t, kind and evidence within each point',
            )
            cues.append({**dict(id=f'{pid}-audio-{j:02}', viewId=vid), **cue})
    plan = dict(
        title=title or path.stem,
        outputLanguage=language,
        players=players,
        clips=clips,
        assets=[{**asset, 'id': 'source'}],
        review=dict(
            purpose='initial-labeling',
            rows=review,
            source=asset['sourceIdentity']['sha256'],
            ledgerRevision='rallies-1',
        ),
    )
    # Validate both ledgers before exposing a project. Media stays at its own
    # absolute path. A failed first draft is safe to retry in the same folder.
    folder.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=folder.parent) as staging:
        work = Path(staging) / 'editor'
        project = initialize(plan, work)
        record = blank(project)
        if doubles is not None:
            record['lineup'] = [dict(id=k, team=k[0], name=n)
                                for k, n in zip(('A1', 'A2', 'B1', 'B2'), doubles)]
        record.update(
            shots=shots,
            views=views,
            cues=cues,
            pointNotes=notes,
            pointCalls=calls,
            scope='fragment' if len(points) == 1 else 'sample',
        )
        data = save(Store(work), record, 0)
        check(not folder.exists(), 'Project was created elsewhere')
        work.rename(folder)
    return dict(
        points=len(points),
        shots=len(shots),
        revision=data['revision'],
        timing=asset['timing'],
        directory=str(folder),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path, help='Editor project, or match.json for report and publish')
    sub = parser.add_subparsers(dest='action', required=True)
    begin = sub.add_parser('start', help='Create a new single-source project with bounded points')
    begin.add_argument('source', type=Path, help='Compatible MP4 or prepared .media.json')
    begin.add_argument('--language', required=True, choices=['en', 'zh-CN'])
    begin.add_argument('--names', nargs=2, metavar=('PLAYER_A', 'PLAYER_B'))
    begin.add_argument('--doubles', nargs=4, metavar=('A1', 'A2', 'B1', 'B2'),
                       help='Name the partners on each scoring side. --names sets team names.')
    begin.add_argument('--title')
    choice = begin.add_mutually_exclusive_group(required=True)
    choice.add_argument('--one-point', action='store_true', help='The entire clip is one point')
    choice.add_argument('--points', type=Path, help='JSON list of points and optional observations')
    draft = sub.add_parser('draft', help='Copy the current record for agent editing')
    draft.add_argument('output', type=Path)
    draft.add_argument('--keypoints', type=Path, help='One cv_pipeline court observation, same pixels')
    draft.add_argument('--view')
    pack = sub.add_parser('pack', help='Save one path-independent project JSON without its MP4')
    pack.add_argument('output', type=Path)
    select = sub.add_parser('match-draft', help='List source points for a private singles export review')
    select.add_argument('output', type=Path, help='New selection JSON outside the project')
    exchange = sub.add_parser('match-export', help='Make match.json for Tenmulate first-person replay, coaching and profiles')
    exchange.add_argument('output', type=Path, nargs='?', help='Local series directory (default PROJECT-match)')
    exchange.add_argument('--selection', type=Path, help='Optional match-draft selection. Default is the reviewed source excerpt')
    output_kind = exchange.add_mutually_exclusive_group()
    output_kind.add_argument('--match-file', '--replay-file', type=Path, metavar='FILE',
                             help='Destination for the one local match.json (default in a separate delivery folder)')
    output_kind.add_argument('--exchange-only', action='store_true',
                             help='Service attachment or follow only. Omit the local match file')
    exchange.add_argument('--replay-cues', type=Path, metavar='FILE',
                          help='Keep denser fitted samples and save optional local movement and cut cues separately')
    exchange.add_argument('--edited-video', type=Path, help='Bind an editor MP4 and its verified cut to local cues')
    exchange.add_argument('--edit-receipt', type=Path, help='Editor export.json if outside the MP4 folder')
    exchange.add_argument('--kit', type=Path, default=os.environ.get('TENNIS_MATCH_KIT'),
                          help='Trusted local Tenmulate collaboration/match folder (or TENNIS_MATCH_KIT)')
    exchange.add_argument('--max-mib', type=int, choices=(16, 32), default=32,
                          help='Analysis size ceiling in MiB. Use 16 for older readers (default 32)')
    exchange.add_argument('--stabilize-view', action='append', metavar='ID',
                          help='Cross-check confirmed marks and stabilize observed frames for this export')
    exchange.add_argument('--through', type=int, metavar='N', help='Export a reviewed prefix through point slot N')
    exchange.add_argument('--follow-dir', type=Path, help='Publish cumulative analysis JSON to a dedicated local folder')
    exchange.add_argument('--previous', help='Last published package SHA-256 for a correction')
    exchange.add_argument('--match-ref', help='Optional opaque reference issued by the match service')
    resume = sub.add_parser('restore', help='Open a saved study against the exact original MP4')
    resume.add_argument('input', type=Path)
    resume.add_argument('--source', required=True, type=Path)
    put = sub.add_parser('apply')
    put.add_argument('input', type=Path)
    put.add_argument('--revision', required=True, type=int)
    put.add_argument(
        '--reconciled', action='store_true', help='Rebind only after reconciling edits with this project'
    )
    measure = sub.add_parser('measure', help='Inspect audio, court lines, camera motion or a seeded ball track')
    measure.add_argument('--view')
    measure.add_argument('--start', type=float)
    measure.add_argument('--stop', type=float)
    which = measure.add_mutually_exclusive_group()
    which.add_argument('--shot')
    which.add_argument('--streak', type=Path, help='New motion map PNG for one short original interval')
    measure.add_argument('--faint', action='store_true', help='Reveal faint changes with --streak')
    which.add_argument('--camera', action='store_true', help='Check landmark movement in one short view')
    which.add_argument('--transfer', nargs=2, type=int, metavar=('FROM_FRAME','TO_FRAME'),
                       help='Propose marks for a blank frame in a moving view')
    measure.add_argument('--lower-graphics',action='store_true',
                         help='Exclude the bottom fifth during transfer for a fixed score or logo')
    which.add_argument('--auto-court', type=float, metavar='SECONDS',
                       help='Find a court independently and check it against manual marks')
    which.add_argument('--correct-camera', action='store_true',
                       help='Propose source-frame corrections from a confirmed manual reference')
    which.add_argument('--lines-at', type=float, help='Suggest painted line intersections at source seconds')
    which.add_argument('--track', type=Path, help='One dense track in view coordinates for event hints')
    measure.add_argument('--radius', type=int, default=24)
    measure.add_argument('--search', choices=('colour', 'pale'), help='Ball search near the guide. Try pale on a washed-out or floodlit ball')
    launch = sub.add_parser('launch', help='Check a source-bound first-bounce estimate without adopting it')
    launch.add_argument('--shot',required=True)
    launch.add_argument('--case',type=Path,required=True,help='Reviewed timing, continuity and aerodynamic evidence')
    study = sub.add_parser('study', help='Write pre-impact JSONL and a separate private chart and answer key')
    study.add_argument('output', type=Path, help='New local folder')
    study.add_argument('--gap', type=float, default=.12, help='Seconds before earliest contact (0.12 to 1)')
    trial = sub.add_parser('practice', help='Private A/B practice plans, results and portable cards')
    trial.add_argument('--library', type=Path, required=True)
    trial.add_argument('--player', required=True, help='Local player ID')
    trial.add_argument('--request', type=Path, help='JSON request, defaults to listing this profile’s plans')
    trial.add_argument('--output', type=Path, help='New JSON report or HTML card')
    for command in ('publish', 'report'):
        subparser = sub.add_parser(command)
        subparser.add_argument('--library', type=Path, required=command == 'publish')
        subparser.add_argument('--kit', type=Path, help='Reviewed Tenmulate collaboration/match folder for match.json')
        subparser.add_argument('--profiles', nargs=2, metavar=('ID_A', 'ID_B'), help='Local profile IDs for match.json')
        subparser.add_argument('--names', nargs=2, metavar=('NAME_A', 'NAME_B'), help='Private display names')
        subparser.add_argument('--date', help='Match date YYYY-MM-DD if missing from match.json')
        if command == 'report':
            subparser.add_argument('--player', required=True, help='For match.json use A, B or a mapped ID from --profiles. For a project use the local slot')
            subparser.add_argument('--filter', type=json.loads, default={})
            subparser.add_argument('--compare', type=json.loads, help='Question JSON with phase, outcome, field, value, optional against')
            subparser.add_argument('--all-matches', action='store_true')
            subparser.add_argument('--compact', action='store_true', help='Omit detailed shot rows, retain counts and evidence links')
            subparser.add_argument('--group-by', default='phase')
            subparser.add_argument('--format', choices=['json', 'html', 'csv', 'points-csv', 'steps-csv'], default='json')
            subparser.add_argument('--output', type=Path, help='Create a new report file instead of writing to stdout')
            subparser.add_argument('--language', choices=['en', 'zh-CN'], help='Override the project language for HTML')
            subparser.add_argument('--include-notes', action='store_true',
                                   help='Include current coach lessons in a single unfiltered HTML brief')
        else:
            subparser.add_argument('--revision', type=int, help='Required for a project. Match files use their sealed revision')
    args = parser.parse_args()
    if args.action == 'start':
        points = read(args.points) if args.points else None
        check(not args.points or isinstance(points,list), 'Expected a list of points')
        print(json.dumps(start(args.directory,args.source,args.language,points,args.names,args.title,args.doubles),
                         ensure_ascii=False))
        return
    if args.action == 'restore':
        from coach_transfer import restore
        print(json.dumps(restore(args.directory, args.input, args.source), ensure_ascii=False))
        return
    store = Store(args.directory)
    if args.action in ('match-draft', 'match-export'):
        from coach_exchange_series import default_series, draft, export
        try:
            result = (draft(store, args.output) if args.action == 'match-draft' else
                      export(store, args.output or default_series(store), args.selection, args.kit, args.previous, args.match_ref,
                             max_mib=args.max_mib, through=args.through, follow_dir=args.follow_dir,
                             stabilize_views=args.stabilize_view, replay_cues=args.replay_cues,
                             match_file=args.match_file, default_match=not args.exchange_only and not args.match_file,
                             edited_video=args.edited_video, edit_receipt=args.edit_receipt))
        except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as exc:
            parser.error(str(exc))
        if 'matchFile' in result:
            # Keep the CLI's single default path and checksum unambiguous for general agents.
            result['file'] = result.pop('matchFile')
            result['analysisSha256'] = result.pop('sha256')
            result['sha256'] = result.pop('matchSha256')
            # The exchange omits serves whose attempt is unknown. Keep its
            # diagnostics distinct from the contacts the user will see.
            result['analysisContacts'] = result.pop('contacts', 0)
            result['schema'] = 'tenmulate-match/v1'
            result['site'] = 'https://tenmulate.xiaotianfanx.com/match-replay'
            result['next'] = 'Run replay_render.py --match FILE --viewer A --layout pov --plan-only (B for the other end). Check gaps, then render to MP4 or use --open with an authorized --attach browser.'
        print(json.dumps(result, ensure_ascii=False))
        return
    if args.action == 'pack':
        from coach_transfer import archive
        body = archive(store)
        with args.output.open('x', encoding='utf-8') as stream:
            stream.write(body)
        return
    if args.action == 'study':
        from coach_inputs import write_study
        info = write_study(store,args.output,args.gap)
        print(json.dumps({k:info[k] for k in ('reviewed','points','eligible','priorContacts','skipped')}))
        return
    if args.action == 'practice':
        from coach_practice import practice
        request = read(args.request) if args.request else {'action':'list'}
        check(isinstance(request,dict), 'Supply one practice request')
        check(not args.output or not args.output.exists(), 'Choose a new output path')
        result = practice(store,args.library,{**request,'player':args.player})
        body = result['html'] if 'html' in result else json.dumps(result,ensure_ascii=False,indent=2)
        if args.output:
            with args.output.open('x',encoding='utf-8') as f:
                f.write(body)
        else:
            print(body)
        return
    imported = None
    if args.action in ('report', 'publish'):
        if args.directory.is_file():
            from match_file import open_match
            args.kit = args.kit or os.environ.get('TENNIS_MATCH_KIT')
            try:
                check(args.kit, 'Use --kit or TENNIS_MATCH_KIT with match.json')
                imported, stamp = open_match(args.directory, args.kit, args.profiles, args.names, args.date)
                p = dict(projectId='portable:' + imported['id'], outputLanguage='en')
                if args.action == 'publish':
                    check(args.profiles and imported['date'], 'Set --profiles ID_A ID_B and supply --date if missing')
                    check(args.revision in (None, imported['revision']), 'Check the selected match revision')
                    from job_workspace import safe_path
                    target = safe_path(args.library)
                    check(target != safe_path(args.directory), 'Use a separate library file')
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with closing(sqlite3.connect(target)) as db, db:
                        changed = _save_snapshot(db, p['projectId'], imported, imported=True)
                    print(json.dumps(dict(match=imported['id'], sha256=stamp, changed=changed)))
                    return
                args.player = match_player(args.player, imported['profiles'])
                check(not args.include_notes, 'Private notes stay in the original editor project')
                check(not args.all_matches or (args.profiles and args.library), 'Use --profiles and --library to compare history')
            except (ValueError, OSError, subprocess.SubprocessError, sqlite3.Error) as exc:
                parser.error(str(exc))
            except (KeyError, TypeError, IndexError, AttributeError, OverflowError, RecursionError):
                parser.error('Invalid match data. Use the original match.json created by match-export.')
        else:
            check(not any((args.kit, args.profiles, args.names, args.date)), 'Use file options with match.json only')
            check(args.action != 'publish' or args.revision is not None, 'Use --revision to publish a project')
    if not imported:
        p = store.get()
        data = load(store, p)
    if args.action == 'draft':
        check(not args.output.exists(), 'Choose a new draft path')
        record = data['record']
        if args.keypoints:
            v = keyed(record['views'], 'view')[args.view]
            check('keyframes' not in v, 'Set marks on a specific frame in moving views')
            v.update(marks=from_keypoints(read(args.keypoints)['rawKeypoints']), confirmed=False)
        write(args.output, record)
        print(json.dumps(dict(revision=data['revision'], stale=data['stale'], binding=binding(p))))
    elif args.action == 'apply':
        record = read(args.input)
        if args.reconciled:
            record['binding'] = binding(p)
        result = save(store, record, args.revision)
        print(json.dumps(dict(revision=result['revision'], shots=len(result['record']['shots']), outdated=result['outdated'],
                              recheckSpeed=[s['id'] for s in result['record']['shots']
                                            if any(k in s for k in SPEED_FIELDS.values())],
                              maps={k:v['status'] for k,v in result['maps'].items()})))
    elif args.action == 'launch':
        from coach_launch import audit
        print(json.dumps(audit(p,data,args.shot,read(args.case)),ensure_ascii=False,indent=2,allow_nan=False))
    elif args.action == 'measure':
        from coach_measure import measure, transitions, motion, paint
        check(not data['stale'], 'Reconcile stale coaching data')
        check(not args.search or args.shot, '--search requires --shot')
        check(not args.lower_graphics or args.transfer is not None, '--lower-graphics requires --transfer')
        check(not args.faint or args.streak, '--faint requires --streak')
        if args.streak:
            from coach_streak import streak
            check(args.view and args.start is not None and args.stop is not None,
                  'Use --view ID --start SECONDS --stop SECONDS --streak NEW.png')
            request = dict(viewId=args.view, start=args.start, stop=args.stop)
            values = streak(p, data['record'], request, args.streak, args.faint)
        elif args.transfer is not None:
            from coach_pan import transfer
            check(args.view and args.start is None and args.stop is None, 'Use --view ID --transfer FROM TO')
            values = transfer(p, keyed(data['record']['views'], 'view')[args.view], *args.transfer,
                              lower_graphics=args.lower_graphics)
        elif args.auto_court is not None:
            check(args.view and args.start is None and args.stop is None, 'Use --view ID --auto-court SECONDS')
            values = paint(p, keyed(data['record']['views'], 'view')[args.view], args.auto_court, auto=True)
        elif args.correct_camera:
            from coach_measure import corrections
            check(args.view, 'Select a camera view')
            values = corrections(p, keyed(data['record']['views'], 'view')[args.view], args.start, args.stop)
        elif args.lines_at is not None:
            check(args.view and args.start is None and args.stop is None, 'Use --view ID and --lines-at SECONDS')
            values = paint(p, keyed(data['record']['views'], 'view')[args.view], args.lines_at)
        elif args.camera:
            check(args.view, 'Select a camera view')
            values = motion(p, keyed(data['record']['views'], 'view')[args.view], args.start, args.stop)
        elif args.track:
            check(args.view and args.start is None and args.stop is None, 'Use --view ID and --track FILE')
            values = transitions(p, data['record'], args.view, read(args.track))
        else:
            check(args.shot or args.view, 'Select a shot or camera view')
            values = measure(p, data['record'], args.view, args.shot, args.start, args.stop, args.radius, args.search or "colour")
        print(json.dumps(values, ensure_ascii=False, allow_nan=False))
    elif args.action == 'publish':
        bundle(store, args.library, dict(action='publish', revision=args.revision))
        print('Saved local match snapshot')
    elif args.action == 'report':
        if imported:
            record = dict(profiles=imported['profiles'])
            history, _ = library(args.library, p, dict(record=record))
            b = dict(record=record, current=imported, history=history, outdated=[])
            people = {slot: dict(name=slot) for slot in 'AB'}
        else:
            b = bundle(store, args.library)
            check(not b['stale'], 'Reconcile stale coaching data')
            people = participants(b['record'], p)
        check(args.player in people, 'Unknown player')
        check(not args.compact or args.format == 'json', '--compact applies to JSON only')
        check(not args.language or args.format == 'html', '--language applies to HTML only')
        if args.include_notes:
            check(args.format == 'html' and not args.all_matches and not args.filter and args.compare is None,
                  'Include coach notes only on a single unfiltered HTML brief')
        opts = dict(player=args.player, filters=args.filter, history=args.all_matches, split=args.group_by,
                    compact=args.compact)
        if args.compare is not None:
            opts['compare'] = args.compare
        profile = b['current']['profiles'].get(args.player, {})
        settings = dict(opts, language=resolve_language(args.language or p.get('outputLanguage')),
                        lessons=args.include_notes, doubles=len(people) == 4,
                        playerName=profile.get('name') or people[args.player]['name'])
        payload = dict(current=b['current'], history=b['history'], options=opts, format=args.format,
                       settings=settings, lessons=b['record'].get('lessons', []), outdated=b['outdated'])
        script = Path(__file__).parent/'local_web'/'coach-stats.mjs'
        # Read JSON from stdin. Keep the browser module free of Node internals
        # so it can run unchanged in a portable local replay.
        code = ("import {readFileSync} from 'node:fs';"
                "import {report} from './coach-stats.mjs';"
                "import {brief,csv,pointCsv,stepCsv} from './coach-brief.mjs';"
                "const input=JSON.parse(readFileSync(0,'utf8')),r=report(input);"
                "if(input.format==='json')console.log(JSON.stringify(r));"
                "else process.stdout.write(({'html':brief,'points-csv':pointCsv,'steps-csv':stepCsv,'csv':csv})[input.format](r,input.settings));")
        result = subprocess.run(['node', '--input-type=module', '-e', code], cwd=script.parent,
                                input=json.dumps(payload).encode(), stdout=subprocess.PIPE, check=True)
        if args.output:
            with args.output.open('xb') as f:
                f.write(result.stdout)
        else:
            sys.stdout.buffer.write(result.stdout)


if __name__ == '__main__':
    main()
