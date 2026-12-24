"""Render pre-point display values from one ledger while keeping presentation choices."""

from copy import deepcopy
from hashlib import sha256
import json
import re

from local_model import duration, review_payload
from output_language import resolve_language
from score_audit import audit

NORMAL = {'0', '15', '30', '40', 'AD'}
UNKNOWN = {'', '—', '-', '?', '待核', 'Pending', 'TBC', 'Unknown'}
DYNAMIC = ('server', 'pointsA', 'pointsB', 'gamesA', 'gamesB')
STYLE = {
    'panel',
    'header',
    'accent',
    'ink',
    'font',
    'transparentBackground',
    'nameA',
    'nameB',
    'gamesLabel',
    'pointsLabel',
}


def score_values(props, mode='game', *, allow_unknown=False):
    """Never infer a tiebreak from the numbers themselves."""
    if mode not in ('game', 'tiebreak'):
        raise ValueError('Use scoreMode game or tiebreak')
    pair = tuple(props.get('points' + side) for side in 'AB')
    for v in pair:
        if allow_unknown and isinstance(v, str) and v in UNKNOWN:
            continue
        if not isinstance(v, str) or not (
            re.fullmatch(r'0|[1-9][0-9]*', v) if mode == 'tiebreak' else v in NORMAL
        ):
            raise ValueError(
                'Invalid scoreboard. Use before.display (0/15/30/40/AD) or explicitly mark a numeric tiebreak.'
            )
    if 'AD' in pair and '40' not in pair:
        raise ValueError('Advantage requires 40 on the other side')


def evidence_key(project):
    # Deliberately independent of cuts, playback order, colors and font.
    facts = [project.get(k) for k in ('players', 'review', 'answers')]
    return sha256(json.dumps(facts, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def check_cards(project, clips=None):
    selected = {c['id']: c for c in (project['clips'] if clips is None else clips)}
    proof = project.get('scoreProof')
    checked = set()
    for item in project.get('overlays', []):
        if (
            item['component'] != 'scoreboard'
            or item['clipId'] not in selected
            or item.get('view') == 'review'
        ):
            continue
        props = item.get('props', {})
        mode = item.get('scoreMode', 'game')
        score_values(props, mode, allow_unknown=True)
        if proof:
            if not checked and proof.get('review') != evidence_key(project):
                raise ValueError('Review changed. Regenerate scorecards from the reconciled ledger.')
            pid = selected[item['clipId']].get('pointId')
            expected = proof['before'].get(pid)
            if not expected or expected != dict(mode=mode, **{k: props.get(k) for k in DYNAMIC}):
                raise ValueError(f'Scorecard disagrees with pre-point score for {pid}')
            checked.add(pid)
    return len(checked)


def build_cards(project, ledger):
    """The caller supplies adopted ledger order, including points cut out of the movie."""
    if ledger.get('ledgerRevision') != project['review']['ledgerRevision']:
        raise ValueError('Reconcile the current ledger revision first')
    sides = ledger.get('sides', {k: k for k in 'AB'})
    people = {p['id']: p['name'] for p in project['players']}
    if set(sides) != {'A', 'B'} or set(sides.values()) != set(people):
        raise ValueError('Map score sides A and B to both project players')
    scored = audit(ledger['config'], ledger['points'])
    if scored['conflicts']:
        raise ValueError('Reconcile score conflicts first: ' + str(scored['conflicts'][0]))
    calls = {s['pointId']: s for s in scored['states']}
    for row in review_payload(project)['rows']:
        pid = row['pointId']
        state = calls.get(pid)
        if row['countsTowardScore'] is False:
            if state and not state.get('excluded'):
                raise ValueError(f'Exclude replay or extra point {pid}')
            continue
        if not row['reviewConfirmed']:
            continue
        if (
            not state
            or state.get('excluded')
            or row['status'] != 'resolved'
            or sides[state['winner']] != row['scoringPlayerId']
            or row.get('serverId')
            and sides[state['server']] != row['serverId']
        ):
            raise ValueError(f'Score ledger conflicts with review at {pid}')
    out = deepcopy(project)
    before = {}
    for pid, state in calls.items():
        if state.get('excluded'):
            continue
        b = state['before']
        before[pid] = dict(
            mode='tiebreak' if b['badge'] == 'TB' else 'game',
            server=state['server'],
            pointsA=b['display']['A'],
            pointsB=b['display']['B'],
            gamesA=str(b['games']['A']),
            gamesB=str(b['games']['B']),
        )
    style = ledger.get('style', {})
    if not isinstance(style, dict) or set(style) - STYLE:
        raise ValueError('Only scoreboard style and display names may override the ledger')
    out.setdefault('overlays', [])
    boards = [o for o in out['overlays'] if o['component'] == 'scoreboard']
    inherited = {
        k: v
        for k, v in next((o.get('props', {}) for o in boards if o.get('view') != 'review'), {}).items()
        if k in STYLE
    }
    ids = {o['id'] for o in out['overlays']}
    en = resolve_language(out.get('outputLanguage')) == 'en'
    for index, clip in enumerate(out['clips']):
        pid = clip.get('pointId')
        if not pid or clip.get('kind') == 'hold':
            continue
        if pid not in calls:
            raise ValueError('Missing point in score ledger: ' + pid)
        existing = [o for o in boards if o['clipId'] == clip['id']]
        if pid not in before:
            if existing:
                raise ValueError(f'Review overlays on excluded point {pid}')
            continue
        if not any(o.get('view') != 'review' for o in existing):
            key = 'score-' + str(index + 1)
            while key in ids:
                key += 'a'
            ids.add(key)
            item = dict(
                id=key,
                component='scoreboard',
                view='full',
                clipId=clip['id'],
                startFrame=0,
                endFrame=duration(clip),
                props={**inherited},
            )
            out['overlays'].append(item)
            existing.append(item)
        current = before[pid]
        tb = current['mode'] == 'tiebreak'
        advantage = ledger['config'].get('advantage', False)
        label = (
            ('Tie-break' if en else '抢七')
            if tb
            else ('Advantage' if en else '有占先')
            if advantage
            else ('No-ad' if en else '无占先')
        )
        for card in existing:
            props = card.setdefault('props', {})
            for k in 'AB':
                props.setdefault('name' + k, people[sides[k]])
            props.update(style)
            if (
                'rule' not in props
                or card.get('scoreMode', 'game') != current['mode']
                or card.get('autoRule')
            ):
                props['rule'] = label
                card['autoRule'] = True
            props.update({k: current[k] for k in DYNAMIC})
            card['scoreMode'] = current['mode']
    out['scoreProof'] = dict(review=evidence_key(out), before=before)
    check_cards(out)
    return out


def verify_graphics(render):
    from media_probe import identity

    active = {c['id'] for c in render['clips']}
    for o in render.get('overlays', []):
        if o['component'] != 'scoreboard' or o['clipId'] not in active or o.get('view') == 'review':
            continue
        values = o.get('props', {})
        saved = o.get('renderedScore')
        if saved:
            if (
                saved['props'] != values
                or not o.get('image')
                or identity(o['image'])['sha256'] != saved['pngSha256']
            ):
                raise ValueError('Scoreboard data or PNG changed. Rebuild graphics before rendering.')
        elif render.get('scoreProof'):
            raise ValueError('Render the audited scorecards before exporting.')
