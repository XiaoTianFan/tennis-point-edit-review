"""Synthetic pairs. The scoring side and individual hitter are separate keys."""

import copy
import json
import sqlite3
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from demo.coach_demo import build, px, synthetic
import coach
from coach import library, snapshot
from coach_export import link_players, portable
from coach_record import binding, derive, landing_status, validate, save
from local_model import Store
from coach_reel import Layout


def sample(session=0):
    project, record = synthetic(session, 2)
    for p in project['players']:
        p['name'] = 'Pair ' + p['id']
    record['binding'] = binding(project)
    players = ['A1', 'A2', 'B1', 'B2']
    record['lineup'] = [dict(team=k[0], id=k, name='Display ' + k) for k in players]
    record['profiles'] = {
        k: dict(id='private-' + k, name='Member ' + k, focus='private note') for k in players
    }
    for i, s in enumerate(record['shots']):
        s['fit'] = False
        team = s['player']
        opposite = 'A' if team == 'B' else 'B'
        s['player'] = team + ('2' if i % 3 == 2 else '1')
        remaining = team + ('1' if s['player'].endswith('2') else '2')
        sign = 1 if s['end'] == 'near' else -1
        s['positions'] = {
            opposite + '1': s.pop('opponent'),
            remaining: px([3, -2 * sign, 0]),
            opposite + '2': px([-2, 3 * sign, 0]),
        }
    maps = validate(record, project)
    data = dict(record=record, stale=False, revision=1, maps=maps, derived=derive(record, maps))
    return project, data


class Doubles(TestCase):
    def test_minimal_doubles_start_and_revision_checked_publish(self):
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            build(work / 'source', count=1)
            directory = work / 'editor'
            cli = [sys.executable, coach.__file__, str(directory)]
            db = work / 'archive.db'
            labels = ['Deuce', 'Ad', 'Right', 'Left']
            subprocess.check_output(cli + ['start', work / 'source' / 'diagram.mp4', '--language',
                                           'en', '--one-point', '--doubles', *labels])
            store = Store(directory)
            r = coach.bundle(store)['record']
            self.assertEqual([p['name'] for p in r['lineup']], labels)
            _, data = sample()
            r.update(profiles=data['record']['profiles'], date='2026-01-03')
            r['shots'] = [dict(id='one', player='B2', phase='serve', stroke='serve', t=1, result='in',
                               viewId=r['views'][0]['id'], status='reviewed', pointId='P001',
                               end='far', spin='unknown', evidence='Visible serve')]
            save(store, r, 1)
            publish = cli + ['publish', '--library', db, '--revision']
            self.assertNotEqual(subprocess.run(publish + ['1'], capture_output=True).returncode, 0)
            subprocess.check_output(publish + ['2'])
            report = json.loads(subprocess.check_output(cli + ['report', '--player', 'B2', '--all-matches',
                                                                '--library', db, '--group-by', 'partner']))
            self.assertEqual(report['summary']['shots'], 1)
            self.assertEqual(report['timeline'][0]['partnerId'], 'private-B1')

    def test_format_change_alone_cannot_create_shared_replay(self):
        p, d = sample()
        second, r = synthetic(1,2)
        r['profiles']['A']['id'] = 'private-A1'
        for s in r['shots']:
            s['fit'] = False
        maps = validate(r, second)
        other = dict(record=r, revision=1, stale=False, maps=maps, derived=derive(r, maps))
        sessions = [portable(p, d, p['clips']), portable(second, other, second['clips'])]
        with self.assertRaisesRegex(ValueError, 'No shared player'):
            link_players(sessions, [d['record'], r])

    def test_server_partner_and_teams_keep_different_denominators(self):
        p, d = sample()
        saved = snapshot(d, p)
        rows = saved['rows']
        self.assertEqual([r['player'] for r in rows[:3]], ['A1', 'B1', 'A2'])
        self.assertEqual([r['team'] for r in rows[:3]], ['A', 'B', 'A'])
        self.assertEqual([r['won'] for r in rows[:3]], [False, True, False])
        self.assertEqual([r['partner'] for r in rows[:3]], ['private-A2', 'private-B2', 'private-A1'])
        self.assertEqual(rows[0]['opponent'], 'private-B1+private-B2')
        self.assertEqual(set(rows[0]['positions']), {'A1', 'A2', 'B1', 'B2'})
        for s in rows:
            np.testing.assert_allclose(s['positions'][s['player']], s['feet'], atol=0.01)
        self.assertNotIn('receiver', rows[0])
        self.assertEqual(saved['teams'], dict(A1='A', A2='A', B1='B', B2='B'))
        layout = Layout(p, d, None)
        self.assertEqual(layout.players['A2'], 'Display A2')
        self.assertEqual(layout.background(p['clips'][0], d['record']['shots'][2]).size, (1920, 1080))

    def test_reject_unknown_ambiguous_and_self_positions(self):
        p, d = sample()
        for case in (
            'extra',
            'missing',
            'dup',
            'side',
            'team',
            'label',
            'opponent',
            'self',
            'identity',
            'bounds',
            'sticks',
            'server',
            'reply',
            'ends',
            'winner',
            'profile',
            'lesson',
        ):
            with self.subTest(case=case):
                r = copy.deepcopy(d['record'])
                pair = r['lineup']
                a, b, c = r['shots'][:3]
                if case == 'extra':
                    pair.append(dict(id='A3', team='A', name='Third'))
                if case == 'missing':
                    pair.pop()
                if case == 'dup':
                    pair[0]['id'] = pair[1]['id']
                if case == 'side':
                    pair[1]['id'] = 'B'
                if case == 'team':
                    pair[0]['team'] = 'B'
                if case == 'label':
                    pair[2]['name'] = ' '
                if case == 'opponent':
                    a['opponent'] = [20, 40]
                if case == 'self':
                    a['positions']['A1'] = [1, 2]
                if case == 'identity':
                    a['positions']['other'] = [1, 2]
                if case == 'bounds':
                    a['positions']['B1'] = [2, -1]
                if case == 'sticks':
                    r['views'][0]['supports'] = 'singles'
                if case == 'server':
                    a['player'] = 'B2'
                    a.pop('positions')
                if case == 'reply':
                    b['player'] = 'A2'
                    b.pop('positions')
                if case == 'ends':
                    b['end'] = 'near'
                if case == 'winner':
                    c.pop('miss')
                    c['result'] = 'winner'
                if case == 'profile':
                    r['profiles']['B'] = r['profiles'].pop('B1')
                if case == 'lesson':
                    r['lessons'] = [dict(id='test', player='B')]
                with self.assertRaises(ValueError):
                    validate(r, p)
        r = d['record']
        s = r['shots'][0]
        s['positions']['A2'] = s['positions']['B2']
        out = derive(r, validate(r, p), d['derived'])[s['id']]
        self.assertEqual(out['positionIssues'], {'A2': 'conflict'})
        self.assertNotIn('A2', out['positions'])

    def test_doubles_alley_only_applies_after_serve(self):
        shot = dict(end='near', phase='rally', result='in')
        self.assertEqual(landing_status(shot, [5, 5], 0.1, True), 'mapped')
        self.assertEqual(landing_status(shot, [5.41, 5], 0.1, True), 'edge')
        self.assertEqual(landing_status(shot, [5.6, 5], 0.1, True), 'conflict')
        self.assertEqual(landing_status(shot, [5, 5], 0.1, False), 'conflict')
        self.assertEqual(landing_status(dict(shot, phase='serve'), [5, 5], 0.1, True), 'conflict')
        self.assertEqual(landing_status(dict(shot, phase='serve', side='ad'), [-3, 5], 0.1, True), 'conflict')

    def test_private_library_and_portable_pair_aliases(self):
        p, d = sample()
        other, second = sample(1)
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / 'pair.db'
            incomplete = copy.deepcopy(d)
            del incomplete['record']['profiles']['A2']
            with self.assertRaisesRegex(ValueError, 'all player IDs'):
                library(db, p, incomplete, True)
            library(db, p, d, True)
            library(db, p, d, True)
            stored, roster = library(db, other, second)
            self.assertEqual(len(stored), 1)
            self.assertEqual(len(roster), 4)
            self.assertNotIn('synthetic.mp4', json.dumps(stored))
            with sqlite3.connect(db) as conn:
                self.assertEqual(conn.execute('SELECT count(*) FROM participants').fetchone(), (4,))
        sessions = [portable(p, d, [p['clips'][0]]), portable(other, second, [other['clips'][1]])]
        share = json.dumps(sessions)
        self.assertNotIn('private-', share)
        self.assertNotIn('Member ', share)
        self.assertIn('Display A2', share)
        self.assertNotIn('partner', sessions[0]['data']['current']['rows'][0])
        self.assertEqual(len(sessions[0]['data']['current']['rows']), 3)
        self.assertIn('A2', sessions[0]['data']['derived']['P001-1']['positions'])
        link_players(sessions, [d['record'], second['record']])
        self.assertNotIn('private-', json.dumps(sessions))
        first, other = [s['data']['current'] for s in sessions]
        self.assertEqual(first['rows'][0]['profile'], other['profiles']['A1']['id'])
        self.assertEqual(first['rows'][0]['partner'], other['profiles']['A2']['id'])
        self.assertEqual(first['rows'][0]['opponent'], 'p3+p4')
