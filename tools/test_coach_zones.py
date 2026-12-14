"""Broad court regions survive only supported marks, separately on each axis."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.test_coach import example
from tools.test_coach_steps import bundle, px
from coach import facts
from coach_zones import floor_box, impact_box, regions


class Zones(unittest.TestCase):
    def test_end_change_rotates_bounds_and_foot_is_not_ball(self):
        p, r = example()
        data = bundle(p, r)
        first, other, *_ = facts(data, p)
        self.assertGreater(first['regions']['feet'][1][0], first['regions']['contact'][1][0])
        self.assertNotEqual(first['regions']['feet'], first['regions']['contact'])
        self.assertLess(first['regions']['bounce'][0][1], 0)
        for key in ('feet', 'contact', 'bounce'):
            axes = data['derived'][other['id']]['regions'][key]
            self.assertEqual(other['regions'][key], [[-q, -a] for a, q in axes])
        self.assertLess(other['regions']['feet'][1][1], 0)
        self.assertGreater(other['regions']['bounce'][1][0], 0)

    def test_missing_and_conflicting_evidence(self):
        p, r = example()
        s = r['shots'][1]
        s['bounce'][1:] = px([5.3, -7., 0])
        del s['contactPx']
        s.pop('fit', None)
        s.pop('track', None)
        data = bundle(p, r)
        row = facts(data, p)[1]
        self.assertEqual(row['placement'], 'conflict')
        self.assertEqual(list(row['regions']), ['feet'])
        self.assertNotIn('bounce', row)

    def test_clocks_and_calibration_are_separate(self):
        p, r = example()
        data = bundle(p, r)
        s = r['shots'][0]
        good = data['maps'][s['viewId']]
        bad = dict(H=None, camera=None)
        self.assertEqual(set(regions(s, good, bad, 'doubles')), {'feet','contact'})
        self.assertEqual(set(regions(s, bad, good, 'doubles')), {'bounce'})
        self.assertEqual(regions(s, bad, bad, 'doubles'), {})
        self.assertEqual(set(regions(s, dict(good, camera=None), good, 'doubles')), {'feet','bounce'})
        self.assertIsNone(floor_box(good, s['feet'], None))
        self.assertEqual(regions(dict(s, pixelError=None), good, good, 'doubles'), {})
        self.assertEqual(set(regions(dict(s, end='far'), good, good, 'doubles')), set())
        self.assertIsNone(impact_box(good,'doubles',s,None))
        shot = dict(s, serveDepth=dict(m=11.1, range=[10., 12.]))
        self.assertEqual(impact_box(good,'doubles',shot,None)[1], [-12.,-10.])
        far = dict(shot, end='far', contactPx=px([1.,11.1,2.9]))
        self.assertEqual(impact_box(good,'doubles',far,None)[1], [10.,12.])

    def test_reach_and_depth_reject_implausible_contact(self):
        p, r = example()
        data = bundle(p, r)
        s = r['shots'][0]
        cal = data['maps'][s['viewId']]
        for xyz in ([4.5,-12.,1.], [1.,-12.,5.8], [1.,-12.,-.4]):
            test = dict(s, contactPx=px(xyz))
            self.assertNotIn('contact', regions(test, cal, cal, 'doubles'))
        feet = floor_box(cal, s['feet'], 1.)
        self.assertIsNone(impact_box(cal,'doubles',dict(s, serveDepth=dict(m=10.,range=[-1.,11.])), feet))
        self.assertIsNone(impact_box(cal,'doubles',dict(s, serveDepth=dict(m=10.,range=[4.,28.])), feet))

    def test_partial_readings_keep_the_path_and_speed_blank(self):
        from coach_export import portable
        p, r = example()
        s = r['shots'][4]
        s.update(fit=True, track=s['track'][7:-7])
        d = bundle(p, r)
        q = d['derived'][s['id']]
        self.assertEqual(q['flight'], {'reason': 'span'})
        self.assertGreater(q['netInterval']['margin'][0], 0)
        self.assertLess(q['netInterval']['window'][1], s['bounce'][0]-s['t'])
        self.assertLess(q['impactInterval'][1]-q['impactInterval'][0], .85)
        f = facts(d, p)[4]
        self.assertFalse({'contact','height','clearance','flightMeanKph'} & f.keys())
        self.assertEqual(f['netInterval'], q['netInterval']['margin'])
        exported = portable(p, d, p['clips'][1:])['data']
        row = next(x for x in exported['current']['rows'] if x['id'] == s['id'])
        self.assertNotEqual(row['t'], s['t'])
        self.assertEqual(row['netWindow'], q['netInterval']['window'])
        self.assertEqual(exported['derived'][s['id']]['impactInterval'], q['impactInterval'])
        self.assertEqual(exported['derived'][s['id']]['netInterval'], q['netInterval'])
        for update in [dict(fit=False), dict(balance='stretched'), dict(netTouch='possibleCord'),
                       dict(spacing='reaching', movementEvidence='Reach'),
                       dict(status='candidate'), dict(bounce=[s['bounce'][0], *px([5.3, -7., 0])])]:
            trial = dict(r, shots=[dict(x, **update) if x is s else x for x in r['shots']])
            if update.get('status') == 'candidate':
                # A reviewed reply requires a reviewed predecessor.
                trial['shots'] = trial['shots'][:5]
            result = bundle(p, trial, d['derived'])['derived'][s['id']]
            self.assertFalse({'impactInterval','netInterval'} & result.keys())

    def test_local_track_does_not_bridge_rejects_or_resting_marks(self):
        p, r = example()
        s = r['shots'][1]
        s.update(fit=True, track=s['track'][7:-7])
        d = bundle(p, r)
        bounds = d['derived'][s['id']]['netInterval']['window']
        track = s['track']
        for test in [track[:4], [u for u in track if not bounds[0]-.08 <= u[0]-s['t'] <= bounds[1]+.08],
                     [[t, 645, 240] for t, _, _ in track],
                     [[t, x, y+95*(i % 2)] for i, (t,x,y) in enumerate(track)]]:
            s['track'] = test
            self.assertNotIn('netInterval', bundle(p, r, d['derived'])['derived'][s['id']])
        s['track'] = track
        s.pop('contactPx')
        row = bundle(p, r, d['derived'])['derived'][s['id']]
        self.assertIn('netInterval', row)
        self.assertNotIn('impactInterval', row)
