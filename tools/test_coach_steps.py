"""Pauses and sparse supports across a change of ends, a pan and a cut."""
import copy
import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import av
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from demo.coach_demo import build, px, picture
from tools.test_coach import example
from tools.test_coach_doubles import sample
from tools.test_coach_pan import setup_pan
import coach
from coach_export import portable
from coach_record import derive, save, validate
from coach_reel import Layout


def mark(t=.65, player='B', xy=(-1., 11.8), kind='split'):
    return dict(t=t, player=player, kind=kind, xy=px([*xy, 0]), pixelError=2, timingError=.01)


def attach(r, index=0, marks=None):
    shot = r['shots'][index]
    shot.update(footwork=marks or [mark(shot['t']+.25)], movementEvidence='Scripted foot contact.')
    return shot


def bundle(p, r, old=None):
    maps = validate(r, p)
    return dict(record=r, maps=maps, derived=derive(r, maps, old), stale=False, revision=1, outdated=[])


class Footwork(unittest.TestCase):
    def test_chronological_one_player_per_image_inside_cut(self):
        p, r = example()
        shot = attach(r, marks=[mark(), mark(player='A', xy=(2., -12.), kind='push')])
        validate(r, p)
        for steps in [[mark(.41)], [mark(.399)], [mark(), mark(.666)], [mark(t=1.469)],
                      [mark(2.2)], [mark(player='C')], [dict(mark(), xy=[-1, 4])], [mark(kind='jump')],
                      [dict(mark(), timingError=0)], [dict(mark(), pixelError=True)], [mark(), mark(.61)],
                      [dict(mark(), private='text')], [mark(t=8.)], [dict(mark(), t=float('nan'))], {}]:
            with self.subTest(steps=steps), self.assertRaises(ValueError):
                shot['footwork'] = steps
                validate(r, p)
        shot['footwork'] = [mark()]
        del shot['movementEvidence']
        with self.assertRaisesRegex(ValueError, 'visible supports'):
            validate(r, p)
        last = attach(r, 2, [mark(4.8)])
        shot['footwork'] = []
        with self.assertRaisesRegex(ValueError, 'continuous source interval'):
            validate(r, p)
        last['status'] = 'candidate'
        with self.assertRaises(ValueError):
            validate(r, p)

    def test_support_keeps_clock_and_map_independent(self):
        p, r = example()
        s = attach(r, marks=[mark(.445), mark(), mark(.8, kind='push')])
        steps = lambda: bundle(p, r)['derived'][s['id']]['footwork']
        q, split, other = steps()
        self.assertAlmostEqual(q['bound'], 1/30+.015)
        self.assertNotIn('elapsed', q)
        self.assertEqual(split['elapsed'], .25)
        np.testing.assert_allclose(split['xy'], [-1, 11.8], atol=.001)
        del s['footwork'][1]['pixelError']
        del s['footwork'][2]['timingError']
        q, split, other = steps()
        self.assertEqual(split['status'], 'noError')
        self.assertNotIn('xy', split)
        self.assertIn('elapsed', split)
        self.assertIn('xy', other)
        self.assertNotIn('elapsed', other)
        r['views'][0]['confirmed'] = False
        self.assertEqual(steps()[0]['status'], 'unmapped')
        self.assertIn('elapsed', steps()[1])
        del s['clock']
        self.assertNotIn('elapsed', steps()[1])

    def test_unsafe_ground_points_do_not_reach_maps(self):
        p, r = example()
        s = attach(r, marks=[mark(xy=(1., -10.)), mark(.8, xy=(.1, .02)),
                             dict(mark(.9), pixelError=100)])
        data = bundle(p, r)
        seq = data['derived'][s['id']]['footwork']
        self.assertEqual([q['status'] for q in seq], ['conflict', 'unstable', 'unstable'])
        self.assertFalse(any('xy' in q for q in coach.facts(data, p)[0]['footwork']))
        s['status'] = 'candidate'
        self.assertNotIn('footwork', bundle(p, r)['derived'][s['id']])

    def test_moving_view_needs_exact_reviewed_map_and_cache_invalidation(self):
        p, r = example()
        s = attach(r)
        frames = setup_pan(r)
        first = bundle(p, r)
        measure = lambda data: data['derived'][s['id']]['footwork'][0]
        self.assertEqual(measure(first)['status'], 'unmapped')
        self.assertIn('elapsed', measure(first))
        frames.insert(1, dict(copy.deepcopy(frames[0]), frame=19))
        second = bundle(p, r, first['derived'])
        np.testing.assert_allclose(measure(second)['xy'], [-1, 11.8], atol=.001)
        frames[1]['confirmed'] = False
        third = bundle(p, r, second['derived'])
        self.assertEqual(measure(third)['status'], 'unmapped')

    def test_doubles_timing_and_positions_belong_to_individuals(self):
        p, data = sample()
        r = data['record']
        attach(r, marks=[mark(player='B1'), mark(player='B2', xy=(1, 4), kind='brake'),
                         mark(player='A2', xy=(-2, -4), kind='support')])
        out = coach.facts(bundle(p, r), p)[0]['footwork']
        self.assertEqual([q['player'] for q in out], ['B1', 'B2', 'A2'])
        self.assertEqual([q['sameTeam'] for q in out], [False, False, True])
        self.assertTrue(all('xy' in q for q in out))

    def test_edited_clock_private_fields_and_end_flip(self):
        p, r = example(count=3)
        s = r['shots'][6]
        t = s['t']+.25
        attach(r, 6, [mark(t, xy=(1., -11.8))])
        data = bundle(p, r)
        source = copy.deepcopy(data['derived'])
        edited = portable(p, data, p['clips'][2:])['data']
        self.assertEqual(source, data['derived'])
        new = edited['derived'][s['id']]['footwork'][0]
        np.testing.assert_allclose(new['xy'], [1., -11.8], atol=.001)
        self.assertAlmostEqual(new['t'], .65)
        mark_out = edited['record']['shots'][0]['footwork'][0]
        self.assertAlmostEqual(mark_out['t'], .65)
        self.assertEqual(set(mark_out), {'xy', 't', 'kind', 'player'})
        compact = edited['current']['rows'][0]['footwork'][0]
        np.testing.assert_allclose(compact['xy'], [-1., 11.8], atol=.001)
        self.assertEqual(compact['offset'], .25)
        self.assertNotIn('t', compact)
        self.assertNotIn('Scripted foot contact.', json.dumps(edited['current']))

    def test_baked_steps_start_on_marked_frame(self):
        p, r = example()
        s = attach(r)
        data = bundle(p, r)
        style = Layout(p, data, None)
        marker = data['derived'][s['id']]['footwork'][0]
        image = av.VideoFrame.from_image(picture())
        x, y = map(round, style.plan(marker['xy']))
        def crop(i):
            frame = style.frame(image, p['assets'][0], p['clips'][0], i/30)
            return frame.to_ndarray(format='rgb24')[y-10:y+10, x-10:x+10].astype(float)
        before = crop(18)
        with_step = crop(19)
        self.assertGreater(abs(with_step - before).mean(), 20.)
        np.testing.assert_equal(crop(18), before)

    def test_cli_supports_all_marks_without_a_reply(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = build(root/'demo', count=1)
            state = coach.bundle(store)
            r = state['record']
            attach(r, 2, [mark(3.05), mark(3.14, kind='push')])
            save(store, r, state['revision'])
            result = subprocess.check_output([sys.executable, coach.__file__, store.directory, 'report',
                                              '--player', 'A', '--format', 'steps-csv'])
            rows = list(csv.DictReader(result.decode('utf-8-sig').splitlines()))
            self.assertEqual([r['event'] for r in rows], ['split', 'push'])
            self.assertEqual(rows[0]['supportPlayer'], 'opponent')
            self.assertEqual(float(rows[0]['stepSeconds']), 3.05)
            self.assertEqual(float(rows[0]['verifiedOffsetSeconds']), .14)
            self.assertNotIn(b'Scripted foot', result)


def start(player='B', t=.71, **kw):
    return dict(dict(player=player, state='adjusting', action='starts', toward='forward',
                     t=t, timingError=.08, evidence='Visible drive from an adjusting base.'), **kw)


class Motion(unittest.TestCase):
    def test_distinguish_preparation_from_timed_action(self):
        p, r = example()
        shot = r['shots'][0]
        ready = dict(player='B', state='waiting', evidence='Only the base is visible.')
        shot['responseMove'] = ready
        validate(r, p)
        shot['responseMove'] = dict(ready, state='travelling')
        validate(r, p)
        shot['responseMove'] = start(state='travelling', action='turns', direction='right')
        validate(r, p)
        shot['responseMove'] = dict(ready, state='travelling', action='brakes', t=.75)
        validate(r, p)
        for value in (None, {}, start('A'), start([]), start('C'), start(private='No'), start(evidence=' '),
                      start(state='unknown'), start(state='splitAir'), start(direction='left'),
                      start(state='travelling'), start(action='continues'), start(toward='side'),
                      start(t=.4), start(t=1.47), start(t=1.4668), start(t=5), start(t=True),
                      start(timingError=-.1), start(timingError=0), start(timingError=2),
                      dict(ready, toward='right'), dict(ready, action='starts', t=.9), dict(ready, t=.7),
                      start(state='travelling', action='turns', direction='forward'),
                      start(state='travelling', action='continues', direction='left'),
                      start(state='travelling', action='brakes')):
            shot['responseMove'] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate(r, p)
        del shot['opponent']
        shot['responseMove'] = start(state='splitAir')
        validate(r, p)

    def test_motion_in_doubles(self):
        p, data = sample()
        r = data['record']
        s = r['shots'][0]
        for person in ('A1', 'A2', 'B'):
            s['responseMove'] = start(person)
            with self.assertRaisesRegex(ValueError, 'identify an opponent'):
                validate(r, p)
        s['responseMove'] = start('B2')
        row = coach.facts(bundle(p, r), p)[0]['responseMove']
        self.assertEqual(row['player'], 'B2')
        self.assertNotIn('evidence', row)
        s['responseMove']['state'] = 'splitAir'
        with self.assertRaisesRegex(ValueError, 'airborne'):
            validate(r, p)
        del s['positions']['B2']
        validate(r, p)

    def test_continuous_play_clock_and_brackets(self):
        p, r = example()
        last = r['shots'][2]
        last['responseMove'] = start(t=4.801)
        with self.assertRaisesRegex(ValueError, 'continuous source interval'):
            validate(r, p)
        last['responseMove'] = start(t=3.3)
        s = r['shots'][0]
        m = s['responseMove'] = start()
        facts = lambda: coach.facts(bundle(p, r), p)
        self.assertAlmostEqual(facts()[2]['responseMove']['elapsed'], .39)
        self.assertAlmostEqual(facts()[0]['responseMove']['offset'], .31)
        self.assertAlmostEqual(facts()[0]['responseMove']['bound'], .08+1/30)
        m['t'] = .48
        self.assertNotIn('elapsed', facts()[0]['responseMove'])
        m['t'] = .71
        del m['timingError']
        self.assertNotIn('elapsed', facts()[0]['responseMove'])
        m['timingError'] = .1
        del s['clock']
        self.assertNotIn('elapsed', facts()[0]['responseMove'])
        self.assertIn('offset', facts()[0]['responseMove'])

    def test_edited_marks_and_csv_do_not_expose_private_evidence(self):
        p, r = example()
        r['shots'][3]['responseMove'] = start(t=5.51)
        edited = portable(p, bundle(p, r), p['clips'][1:])['data']
        self.assertAlmostEqual(edited['record']['shots'][0]['responseMove']['t'], .71)
        self.assertAlmostEqual(edited['current']['rows'][0]['responseMove']['offset'], .31)
        self.assertNotIn('Visible drive', json.dumps(edited['current']))
        with tempfile.TemporaryDirectory() as tmp:
            store = build(Path(tmp)/'demo', count=1)
            data = coach.bundle(store)
            data['record']['shots'][0]['responseMove'] = start()
            save(store, data['record'], data['revision'])
            self.assertEqual(coach.bundle(store)['record']['shots'][0]['responseMove'], start())
            out = subprocess.check_output([sys.executable, coach.__file__, store.directory, 'report',
                                           '--player', 'A', '--format', 'csv'])
            self.assertNotIn(b'Visible drive', out)
            first = next(csv.DictReader(out.decode('utf-8-sig').splitlines()))
            self.assertEqual(first['observedOpponentSlot'], 'B')
            self.assertEqual(first['opponentAction'], 'starts')
            self.assertEqual(float(first['actionSeconds']), .31)
