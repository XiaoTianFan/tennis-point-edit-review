"""Move one edited coaching study. The recipient always supplies the video separately."""
import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from coach_record import (ENGINE, SPEED_FIELDS, binding, check, digest, identifier, label,
                          load, save, validate)
from local_model import Store, normalize_answer

SCHEMA = 'courtside-project/v1'
PROJECT = {'title', 'outputLanguage', 'players', 'clips', 'answers', 'needsRebuild', 'review'}
SOURCE = {'id', 'fps', 'width', 'height', 'frames', 'sourceMapping', 'hasAudio'}
CLIP = {'id', 'assetId', 'pointId', 'inFrame', 'outFrame', 'gameNumber', 'setNumber', 'kind'}
FLAGS = {'clip-evidence', 'graphics-timing', 'score-and-statistics', 'presentation-order'}


def identity(asset):
    return {**{k: asset[k] for k in SOURCE},
            'sourceIdentity': {k: asset['sourceIdentity'][k] for k in ('size', 'sha256')}}


def supported(project):
    check(set(project) == PROJECT and label(project['title'], 512), 'Invalid project fields')
    check(isinstance(project['needsRebuild'], list) and set(project['needsRebuild']) <= FLAGS,
          'Keep the original project for its rebuild steps')
    check(all(set(c) <= CLIP and c.get('kind', 'video') == 'video' and identifier(c['pointId'])
              for c in project['clips']), 'Use plain point clips')
    check(all(set(p) == {'id', 'name'} and label(p['name'], 100) for p in project['players']),
          'Expected two named scoring sides')
    review = project['review']
    check(review.keys() <= {'source', 'ledgerRevision', 'purpose', 'rows'}
          and review.get('purpose') in (None, 'initial-labeling')
          and all(identifier(row['pointId']) and identifier(row['reviewId']) for row in review['rows']),
          'Use the original project for this review')
    check(label(review['source']) and not any(x in review['source'] for x in ('/', '\\')),
          'Keep file paths out of review source labels')
    teams = {p['id'] for p in project['players']}
    for row in review['rows']:
        raw = project['answers'].get(row['pointId'], row.get('initial', {}))
        answer = normalize_answer(raw, teams)
        check(all(answer[k] == value for k, value in raw.items()), 'Conflicting scoring fields')
        server = answer.get('serverId', row.get('serverId')) if review.get('purpose') else row['serverId']
        if answer['deadBallType'] == 'ace':
            check(server and answer['scoringPlayerId'] == server, 'Ace must belong to server')
        if answer['doubleFaultConfirmed']:
            check(server and answer['scoringPlayerId'] != server, 'Check double fault and server')


def archive(store, browser=False):
    """Read the saved state under one lock. No player database, approval, edits in progress or render."""
    with store.locked():
        p = store.get()
        check(len(p['assets']) == 1 and not any(p.get(k) for k in ('overlays', 'statistics', 'visionReview')),
              'Transfer one plain source without graphics, statistics or event overlays')
        asset = p['assets'][0]
        source = identity(asset)
        if not browser:
            from local_media import direct_media
            from source_binding import verify_original
            verify_original(asset)
            direct = direct_media(asset['originalPath'])
            check(source == identity(dict(direct, id=asset['id'])), 'Use a full original on the same grid')
        data = load(store, p)
        check(not data['stale'], 'Open Coach and reconcile the changed edit before saving a copy')
        record = copy.deepcopy(data['record'])
        validate(record, p)
        project = {k: p[k] for k in PROJECT}
        supported(project)
        # Drop only current seals. Pending measurements and outdated lessons must stay pending.
        del record['binding']
        for shot in record['shots']:
            for field in SPEED_FIELDS:
                shot.get(field, {}).pop('evidenceKey', None)
        for lesson in record.get('lessons', []):
            if lesson['id'] not in data['outdated']:
                lesson.pop('basis', None)
        body = dict(schema=SCHEMA, engine=ENGINE, source=source, project=project, record=record)
        return json.dumps(dict(body, sha256=digest(body)), ensure_ascii=False, allow_nan=False)


def restore(directory, filename, source):
    """Recreate current state in a new project using a freshly probed asset and clock."""
    from local_editor import initialize
    from local_media import direct_media
    folder = Path(directory).resolve()
    check(not folder.exists(), 'Choose a new project directory')
    body = json.loads(Path(filename).read_text(encoding='utf-8-sig'))
    check(isinstance(body, dict) and body.get('schema') == SCHEMA and
          body.keys() == {'schema', 'engine', 'source', 'project', 'record', 'sha256'},
          'Expected a Courtside project file')
    stamp = body.pop('sha256')
    check(stamp == digest(body), 'Project checksum mismatch')
    check(body['engine'] == ENGINE, 'Use the same analysis engine to restore this project')
    try:
        p, record = body['project'], body['record']
        supported(p)
        aid = body['source']['id']
        check(identifier(aid), 'Invalid asset ID')
        asset = dict(direct_media(Path(source).resolve()), id=aid)
        check(identity(asset) == body['source'], 'Select the exact original MP4. Check its hash and clock.')
        plan = {k: p[k] for k in ('title', 'outputLanguage', 'players', 'clips', 'review')}
        plan['assets'] = [asset]
        folder.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=folder.parent) as tmp:
            work = Path(tmp) / 'editor'
            project = initialize(plan, work)
            check(identity(project['assets'][0]) == body['source'], 'Original changed during restore')
            store = Store(work)
            project.update(answers=p['answers'], needsRebuild=p['needsRebuild'])
            project = store.commit(project, 0, dict(type='restore'))
            record['binding'] = binding(project)
            data = save(store, record, 0)
            check(not folder.exists(), 'Project was created elsewhere')
            work.rename(folder)
    except (KeyError, AttributeError, IndexError, TypeError) as exc:
        raise ValueError('Invalid study fields') from exc
    return dict(points=len(p['review']['rows']), shots=len(record['shots']), revision=data['revision'],
                outdated=data['outdated'], directory=str(folder))
