"""Private series with separate analysis, follow and local replay outputs."""

import hashlib
import json
import os
import secrets
import subprocess
import tempfile
from bisect import bisect_left
from collections import Counter, defaultdict
from pathlib import Path

from coach_exchange import (
    ID,
    MAX_BYTES,
    SCHEMA,
    SHA,
    compile_match,
    encode,
    source_selection,
)
from coach_exchange_clock import original_clock
from coach_record import check, digest, load, validate
from job_workspace import safe_path
from source_binding import unchanged


class Identities:
    """Local keys never become public labels. Retain issued numbers through insertions."""

    def __init__(self, project, record, analysis, prior=None):
        self.analysis = analysis
        check(isinstance(analysis, str) and ID.fullmatch(analysis), 'Invalid analysis ID')
        self.people = [p['id'] for p in project['players']]
        self.owner = digest(
            [
                project['projectId'],
                record['matchId'],
                self.people,
                [record['profiles'].get(p, {}).get('id') for p in self.people],
            ]
        )
        self.points, self.shots, self.windows, self.times = {}, {}, {}, {}
        if prior:
            check(self.owner == prior['owner'], 'Project or participant identity changed. Start a new series')
            self.points, self.shots = dict(prior['points']), dict(prior['shots'])
            self.windows = dict(prior['windows'])
            self.times = dict(prior['times'])
        self.counts = Counter(item['point'] for item in self.shots.values())
        self.anchors = defaultdict(list)
        for item in self.shots.values():
            self.anchors[item['point']].append(self.times[item['shotId']])
        for times in self.anchors.values():
            times.sort()

    def player(self, who):
        return ('A', 'B')[self.people.index(who)]

    def point(self, pid, start, end):
        key = digest(pid)
        if key not in self.points:
            self.points[key] = f'P{len(self.points) + 1:03}'
        point = self.points[key]
        if start is not None:
            # A gap can acquire timing later. Keep the first known interval as
            # the anchor even if the point disappears from the next excerpt.
            a, b = self.windows.setdefault(point, [start, end])
            check(start < b and a < end, 'Point ID reused for a disjoint interval. Use a new local ID')
        return point

    def shot(self, sid, point, actor, time):
        key = digest(sid)
        if key not in self.shots:
            self.counts[point] += 1
            self.shots[key] = dict(shotId=f'{point}-{self.counts[point]}', point=point, player=actor)
            self.times[self.shots[key]['shotId']] = time
            return self.shots[key]['shotId']
        info = self.shots[key]
        check(
            (info['point'], info['player']) == (point, actor),
            'Shot ID reused for another point or player. Give the new contact a fresh local ID',
        )
        # Permit refined brackets, but never shift an old key to another
        # previously indexed stroke, even for the same hitter in the same rally.
        anchors = self.anchors[point]
        i = bisect_left(anchors, time)
        nearest = anchors[max(0, i - 1) : i + 1]
        check(
            abs(time - self.times[info['shotId']]) == min(abs(time - stamp) for stamp in nearest),
            'Shot ID moved to a different contact. Use a fresh local ID',
        )
        self.times[info['shotId']] = time
        return info['shotId']

    def state(self):
        return dict(
            owner=self.owner, points=self.points, shots=self.shots, windows=self.windows, times=self.times
        )


# Execute a locally installed, reviewed contract only. Do not vendor a divergent
# schema or execute a script selected by a match, a project or a downloaded file.
SCHEMA_SHA = '5219bd071ae1c7e239b2a9b3322141dcb2f8f75980174cefc0d3b2189ea40cb4'
LARGE_READER = '296761515c607dc0adf8748727f8d82f4a79ed0b8fdad1a491e3205c1cc637e2'
LOCAL_BYTES = 16 * 1024 * 1024
READERS = {
    # 233ac4d, 32 MiB ceiling for analysis only, same draft and schema
    LARGE_READER: {
        'decode.mjs': '3f24b3360ffd65ca19eaabc54cddb59c1b67ef7ab6ffdf612c5b0a8135c18527',
        'view.mjs': 'f8f25c69a47c0a127984f9fbea8eda99f50cfbb5e908696b984cede60cde316c',
    },
    # bd6e297, initial shared baseline
    'a001425f3bde5b448d3182cdd410ad04e6f0eaa85e16520051e735d57e196541': {},
    # d8b82e2, same interface, browser and CLI decoder
    'e5fe1ed6652d65ebc0b8df8ee0288e041ec1bbe37c44e028a06ea4f97b0715ec': {
        'decode.mjs': 'c0fb186b998a4fca9adee05d11914c5d92f441ab867e9be46fdd179ee8e51bf4',
        'view.mjs': 'f8f25c69a47c0a127984f9fbea8eda99f50cfbb5e908696b984cede60cde316c',
    },
}


def sha(body):
    return hashlib.sha256(body).hexdigest()


def read_bytes(path, *, analysis=False):
    file = safe_path(path)
    check(file.is_file(), 'Missing exchange file')
    limit = MAX_BYTES if analysis else LOCAL_BYTES
    message = 'Analysis exceeds 32 MiB' if analysis else 'File exceeds 16 MiB'
    check(file.stat().st_size <= limit, message)
    with file.open('rb') as stream:
        body = stream.read(limit + 1)
    check(len(body) <= limit, message)
    return body


def parse(body):
    def unique(entries):
        obj = dict(entries)
        check(len(obj) == len(entries), 'Duplicate JSON member')
        return obj

    def reject(_):
        raise ValueError('Nonfinite JSON value')

    def bounded(value, depth=0):
        check(depth <= 16, 'Exchange document nested too deeply')
        if isinstance(value, (list, dict)):
            for part in value.values() if isinstance(value, dict) else value:
                bounded(part, depth + 1)

    try:
        data = json.loads(body.decode('utf-8'), object_pairs_hook=unique, parse_constant=reject)
        bounded(data)
        return data
    except RecursionError as exc:
        raise ValueError('Exchange document nested too deeply') from exc


def conformance(kit, filename):
    check(kit, 'Set TENNIS_MATCH_KIT or use --kit for the reviewed checker in references/match-exchange.md')
    folder = safe_path(kit)
    script = folder / 'check.mjs'
    key = sha(read_bytes(script))
    check(key in READERS, 'Use the reviewed Tenmulate checker')
    if key != LARGE_READER:
        check(filename.stat().st_size <= LOCAL_BYTES, 'This reader supports 16 MiB. Update the reviewed kit')
    for name, expected in {'schema.json': SCHEMA_SHA, **READERS[key]}.items():
        check(sha(read_bytes(folder / name)) == expected, 'Shared reader or schema changed')
    result = subprocess.run(
        ['node', str(script), str(filename.resolve())], capture_output=True, text=True, timeout=45
    )
    if result.returncode or not result.stdout.startswith(SCHEMA + ' '):
        raise ValueError(
            'Shared check failed. Check Node 24.2+, dependencies and evidence. ' + result.stderr.strip()[-400:]
        )


def load_series(root):
    """Verify saved bytes and the private ID map before extending the series."""
    last, previous, index = None, None, None
    times = {}
    if root.exists():
        folders = sorted(root.iterdir())
        check(folders, 'For a new analysis series, choose a new directory')
        for expected, folder in enumerate(folders, 1):
            check(folder.name == f'r{expected:010d}' and folder.is_dir(), 'Missing revision or unrelated file')
            body = read_bytes(folder / 'analysis.json', analysis=True)
            checksum = sha(body)
            data = parse(body)
            check(
                data['schema'] == SCHEMA
                and data['revision'] == expected
                and data['previousSha256'] == previous
                and (last is None or all(data[k] == last[k] for k in ('analysisId', 'recording', 'matchRef')))
                and read_bytes(folder / 'analysis.sha256') == (checksum + '\n').encode(),
                'Revision history or analysis checksum mismatch',
            )
            state = parse(read_bytes(folder / 'private.json'))
            for point in data['points']:
                times.update((s['shotId'], s['tMs']) for s in point['shots'])
            check(
                state['sha256'] == checksum
                and state['checksum'] == digest([checksum, state['ids']])
                and state['ids'].get('times') == times,
                'Private ID map changed',
            )
            if index:
                check(
                    state['ids']['owner'] == index['owner']
                    and all(
                        all(state['ids'][kind].get(k) == v for k, v in index[kind].items())
                        for kind in ('points', 'shots', 'windows')
                    ),
                    'ID history changed',
                )
            last, previous, index = data, checksum, state['ids']
    return last, previous, index


def snapshot(store):
    project = store.get()
    data = load(store, project)
    check(data['revision'] and not data['stale'], 'Save and reconcile current coaching evidence first')
    check(
        len(project['assets']) == 1 and 'lineup' not in data['record'],
        'Select a single original singles recording',
    )
    return project, data['record']


def draft(store, output):
    target = safe_path(output)
    check(not target.is_relative_to(store.directory), 'Keep the selection outside the editable project')
    with store.locked():
        project, record = snapshot(store)
        validate(record, project)
        plan = source_selection(project, record)
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
        json.dump(plan, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    return dict(points=len(plan['points']), coverage=plan['coverage'])


def _check_append(old, data):
    previous = old['points']
    check(old['coverage'] == 'excerpt' and len(data['points']) > len(previous)
          and data['points'][:len(previous)] == previous
          and all(data[k] == old[k] for k in ('surface', 'players', 'matchRef', 'recording')),
          'Follow only appends reviewed points. Export corrections separately and reopen manually')


def _publication(folder, root, store, data, old, body, retry):
    """Check the flat, analysis-only folder before committing either side."""
    folder = safe_path(folder)
    for private in (root, store.directory):
        check(not folder.is_relative_to(private) and not private.is_relative_to(folder),
              'Use a dedicated follow folder outside the series and project')
    if old and not retry:
        _check_append(old, data)
    index = data['revision']
    name = f'r{index:010d}.json'
    target = safe_path(folder / name)
    if folder.exists():
        check(folder.is_dir(), 'Expected a local follow directory')
        # Opening the folder in Finder or Explorer can create metadata
        # between exports. Never read or transfer these sidecars.
        entries = {p.name for p in folder.iterdir()
                   if p.name not in {'.DS_Store', 'Thumbs.db', 'desktop.ini'}}
        if name in entries:
            check(retry and read_bytes(target, analysis=True) == body, 'Published revision already differs')
            entries.remove(name)
        check(len(entries) == index - 1 and all(f'r{i:010d}.json' in entries for i in range(1, index)),
              'Use a dedicated folder with the earlier revisions only')
    if index > 1:
        prior = read_bytes(folder / f'r{index-1:010d}.json', analysis=True)
        check(sha(prior) == data['previousSha256'], 'The follow folder has a different predecessor')
        if retry:
            # A manual correction cannot bypass the prefix check via a retry.
            earlier = parse(prior)
            _check_append(earlier, data)
    return target


REPLAY_SCHEMA = 'tenmulate-local-replay/v1'
REPLAY_LIMIT = 48 * 1024 * 1024


def local_replay(body, cues):
    # Retain the exact bytes of each verified document. No paths, local IDs,
    # video or export receipt enter this optional, local-only container.
    packet = dict(schema=REPLAY_SCHEMA, analysis=body.decode('utf-8'),
                  cues=cues.decode('utf-8'), cuesSha256=sha(cues))
    raw = json.dumps(packet, ensure_ascii=False, separators=(',', ':')).encode('utf-8') + b'\n'
    check(len(raw) <= REPLAY_LIMIT, 'Replay exceeds 48 MiB. Use separate analysis and cues files')
    return raw


def read_packet(path):
    from match_file import LIMIT, SCHEMA as MATCH, decode
    file = safe_path(path)
    check(file.is_file() and file.stat().st_size <= LIMIT, 'Choose a match JSON up to 64 MiB')
    with file.open('rb') as stream:
        raw = stream.read(LIMIT + 1)
    check(len(raw) <= LIMIT, 'Match exceeds 64 MiB')
    packet = parse(raw)
    check(isinstance(packet, dict), 'Choose match.json created by coach.py match-export')
    unified = packet.get('schema') == MATCH
    check(unified or (len(raw) <= REPLAY_LIMIT and packet.get('schema') == REPLAY_SCHEMA and
                      set(packet) == {'schema', 'analysis', 'cues', 'cuesSha256'}),
          'Choose match.json from coach.py match-export, or an older replay file')
    check(all(isinstance(packet.get(k), str) for k in ('analysis', 'cues', 'cuesSha256')),
          'Invalid local match documents')
    body, cues = packet['analysis'].encode('utf-8'), packet['cues'].encode('utf-8')
    from replay_cues import LIMIT
    check(len(body) <= MAX_BYTES and len(cues) <= LIMIT and sha(cues) == packet['cuesSha256'],
          'Check the replay size and cues checksum')
    info = parse(cues)
    check(isinstance(info, dict) and info.get('sha256') == sha(body), 'Replay analysis and cues differ')
    data = parse(body)
    from replay_cues import SCHEMA as CUES
    check(isinstance(data, dict) and data.get('schema') == SCHEMA and info.get('schema') == CUES and
          all(info.get(k) == data.get(k) for k in ('analysisId', 'revision')), 'Check the match revision')
    return body, cues, decode(packet) if unified else None, sha(raw)


def unpack_replay(path):
    return read_packet(path)[:2]


def _same_bytes(path, body):
    file = safe_path(path)
    if not file.is_file() or file.stat().st_size != len(body):
        return False
    with file.open('rb') as stream:
        return stream.read(len(body) + 1) == body


def _publish(target, body):
    """Expose only complete validated bytes, without overwriting a competing writer."""
    target.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
    safe_path(target)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        pending = Path(temp) / 'pending'
        with pending.open('xb') as stream:
            stream.write(body)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(pending, target)
        except FileExistsError:
            check(_same_bytes(target, body), 'Published revision changed')


def default_series(store):
    return store.directory.with_name(store.directory.name + '-match')


def export(store, output, selection, kit, previous=None, match_ref=None, *, max_mib=32,
           through=None, follow_dir=None, stabilize_views=None, replay_cues=None,
           edited_video=None, edit_receipt=None, replay_file=None, match_file=None, default_match=False,
           expected_versions=None):
    """Append at most one immutable revision. Retries return the identical file."""
    root = safe_path(output)
    check(
        not root.is_relative_to(store.directory) and not store.directory.is_relative_to(root),
        'Use a separate analysis series directory outside the project',
    )
    check(previous is None or SHA.fullmatch(previous), 'Expected the previous 64-digit SHA-256')
    # Use the same conservative, chronological excerpt as match-draft.
    # Never manufacture a whole-match claim or promote a review decision.
    with store.locked():
        project, record = snapshot(store)
        coach_revision = load(store, project)['revision'] if edited_video or match_file or default_match else None
    if expected_versions is not None:
        check((project['revision'], coach_revision) == expected_versions, 'Reload before exporting the match')
    selection_bytes = read_bytes(selection) if selection is not None else None
    plan = parse(selection_bytes) if selection_bytes is not None else source_selection(project, record)
    if through is not None:
        check(type(through) is int and isinstance(plan, dict) and isinstance(plan.get('points'), list)
              and 1 <= through <= len(plan['points']) <= 2000
              and plan.get('coverage') in ('excerpt', 'whole-match'), 'Choose a valid reviewed point count')
        if through < len(plan['points']):
            plan = dict(plan, points=plan['points'][:through], coverage='excerpt')
    if default_match and not match_file:
        # Keep the handoff in its own folder. No private series files to choose between.
        match_file = root.parent / (root.name + '-delivery') / 'match.json'
    check(not (replay_file and match_file), 'Choose just one match file')
    chart = dict(revision=coach_revision) if match_file else None
    replay_file = match_file or replay_file
    check(not edit_receipt or edited_video, 'Choose the edited video for this receipt')
    check(not edited_video or replay_cues or replay_file, 'Include match.json to bind a local editor cut (legacy clients can use --replay-cues)')
    old, head, prior = load_series(root)
    if old:
        check(match_ref in (None, old['matchRef']), 'Match reference changed. Start a new series')
        match_ref = old['matchRef']
    else:
        check(previous is None, 'Missing earlier revisions')
    clock, identity = original_clock(project['assets'][0], project['fps'])
    check(not old or old['recording'] == clock.recording, 'Different source. Start a new series')
    ids = Identities(project, record, old['analysisId'] if old else secrets.token_hex(16), prior)
    cues = None
    replay_cues = safe_path(replay_cues) if replay_cues is not None else None
    replay_file = safe_path(replay_file) if replay_file is not None else None
    check(replay_file is None or replay_file != replay_cues, 'Use separate replay and cues paths')
    for dest in (replay_cues, replay_file):
        if dest is None:
            continue
        for folder in [root, store.directory] + ([safe_path(follow_dir)] if follow_dir is not None else []):
            check(not dest.is_relative_to(folder) and not folder.is_relative_to(dest),
                  'Keep optional replay cues and files outside the project, analysis series and follow folder')
        check(dest.suffix.lower() == '.json' and (selection is None or dest != safe_path(selection)),
              'Use a separate replay cues or replay JSON path')
        cues = {}
    data, report = compile_match(project, record, plan, clock, ids, match_ref,
                                 stabilize_views=stabilize_views, cues=cues, chart=chart)
    if old:
        data.update(revision=old['revision'], previousSha256=old['previousSha256'])
    body = encode(data, max_mib=max_mib)
    retry = bool(old and sha(body) == head)
    if retry:
        check(previous in (None, head, old['previousSha256']), 'Stale predecessor')
    elif old:
        if follow_dir is not None and previous is None:
            _check_append(old, data)
            previous = head
        check(previous == head, 'Correction requires --previous with the latest exact analysis SHA-256 (analysisSha256 in the match receipt)')
        check(old['revision'] < 2**31 - 1, 'Revision limit reached')
        data.update(revision=old['revision'] + 1, previousSha256=head)
        body = encode(data, max_mib=max_mib)
    checksum = sha(body)
    if cues is not None:
        from replay_cues import encode as encode_cues
        if edited_video:
            from replay_edit import verified_cut
            cues['editor'], movie, proofs = verified_cut(project, coach_revision, plan, clock, edited_video, edit_receipt)
            report['editorIntervals'] = len(cues['editor']['clips'])
        cues_bytes = encode_cues(cues, data, checksum, report)
        check(replay_cues is None or not replay_cues.exists() or _same_bytes(replay_cues, cues_bytes),
              'Choose a fresh replay cues path for the new evidence')
        if replay_file is not None:
            if chart is not None:
                from match_file import encode as encode_match, audit
                packet = encode_match(body, cues_bytes, chart)
                if default_match:
                    replay_file = safe_path(replay_file.parent / f"r{data['revision']:010d}-{sha(packet)[:10]}" / 'match.json')
                    check(not replay_file.is_relative_to(store.directory) and
                          (not follow_dir or not replay_file.is_relative_to(safe_path(follow_dir))),
                          'Use a separate delivery folder')
                report['review'] = audit(data, cues, chart, record, plan, clock)
            else:
                packet = local_replay(body, cues_bytes)
            check(not replay_file.exists() or _same_bytes(replay_file, packet),
                  'Choose a new match.json path for this revision' if match_file else
                  'Choose a fresh replay JSON path for the new evidence')
    revision = data['revision']
    target = root / f'r{revision:010d}'
    publication = None
    if follow_dir is not None:
        publication = _publication(follow_dir, root, store, data, old, body, retry)
    result = dict(
        file=str(target / 'analysis.json'), revision=revision, sha256=checksum, unchanged=retry, **report
    )
    root.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root.parent) as tmp:
        stage = Path(tmp) / 'revision'
        stage.mkdir(mode=0o700)
        path = stage / 'analysis.json'
        path.write_bytes(body)
        conformance(kit, path)
        check(sha(read_bytes(path, analysis=True)) == checksum, 'Analysis changed during validation')
        (stage / 'analysis.sha256').write_text(checksum + '\n', encoding='ascii', newline='')
        state = ids.state()
        private = dict(sha256=checksum, ids=state, checksum=digest([checksum, state]))
        index = json.dumps(private, separators=(',', ':')).encode()
        check(len(index) <= LOCAL_BYTES, 'ID history exceeds 16 MiB')
        (stage / 'private.json').write_bytes(index)
        with store.locked():
            now, current = snapshot(store)
            check(
                project['revision'] == now['revision'] and digest(record) == digest(current)
                and (not match_file or load(store, now)['revision'] == coach_revision),
                'Project changed during export. Review it again',
            )
            check(selection is None or read_bytes(selection) == selection_bytes, 'Selection changed during export. Review it again')
            check(load_series(root)[1] == head, 'Series changed during export. Check the latest digest')
            unchanged(identity)
            if edited_video:
                unchanged(movie)
                check(all(read_bytes(path) == body for path, body in proofs)
                      and load(store, now)['revision'] == coach_revision,
                      'The approved cut changed during export')
            if not retry:
                check(not target.exists(), 'Revision already exists')
                if old:
                    stage.rename(target)
                else:
                    new = stage.parent / 'series'
                    new.mkdir(mode=0o700)
                    stage.rename(new / target.name)
                    new.rename(root)
            if publication is not None:
                _publish(publication, body)
                result['followFile'] = str(publication)
            if replay_cues is not None:
                _publish(replay_cues, cues_bytes)
                result.update(replayCues=str(replay_cues), cuesSha256=sha(cues_bytes))
            if replay_file is not None:
                _publish(replay_file, packet)
                if match_file:
                    result.update(matchFile=str(replay_file), matchSha256=sha(packet), analysisId=data['analysisId'],
                                  pointCount=len(data['points']), contactCount=report['review']['contacts'],
                                  cuesSha256=sha(cues_bytes))
                else:
                    result.update(replayFile=str(replay_file), replaySha256=sha(packet))
    return result
