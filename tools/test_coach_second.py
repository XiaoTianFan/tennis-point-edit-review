"""One response endpoint and one observed second bounce remain distinct."""
import copy
import unittest

import av
import numpy as np

from tools.test_coach_steps import bundle, example, px, coach, Layout, picture, portable, setup_pan, validate
from coach_geometry import rebound_fit


def second(r, t=1.3, xy=(1., 12.8)):
    s, reply = r['shots'][:2]
    s['afterBounce'] = [p for p in s['afterBounce'] if p[0] < t]
    s['secondBounce'] = [t, *px([*xy, 0])]
    reply['twoBounceEvidence'] = 'Synthetic two-bounce format, the receiver is allowed a second bounce.'
    return s


class SecondBounce(unittest.TestCase):
    def test_live_event_order_footage_and_exception(self):
        p, r = example()
        s = second(r)
        validate(r, p)
        reply = r['shots'][1]
        prior = reply.pop('twoBounceEvidence')
        with self.assertRaisesRegex(ValueError, 'two-bounce rule'):
            validate(r, p)
        reply['twoBounceEvidence'] = prior
        self.assertEqual(rebound_fit(s, reply, None, None), {'reason': 'reply'})
        for patch in (dict(secondBounce=[.9, 1, 1]),
                      dict(secondBounce=[1.469, 1, 1]), dict(secondBounce=[1.49, 1, 1]),
                      dict(secondBounce=[1.3, 0, -2]), dict(secondBounce=[1.3, 20200, 30]),
                      dict(secondBounce=[1.3, 5, 'no']), dict(secondBounce=[float('nan'), 1, 1]),
                      dict(afterBounce=[[1.301, 1, 1]]), dict(secondBounce=[1.22, 1, 1]),
                      dict(result='fault'), dict(result='let'), dict(secondBounce=[]),
                      dict(secondBounce=[.931, 1, 1], afterBounce=[])):
            temp = copy.deepcopy(r)
            temp['shots'][0].update(patch)
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                validate(temp, p)
        del s['bounce']
        s.pop('afterBounce')
        with self.assertRaises(ValueError):
            validate(r, p)

    def test_measured_timing_resists_bad_clocks_bad_geometry_and_overlap(self):
        p, r = example()
        s = second(r)

        def read():
            data = bundle(p, r)
            q = data['derived'][s['id']]
            self.assertNotIn('rise', q)
            return coach.facts(data, p)[0]
        f = read()
        np.testing.assert_allclose(f['secondBounce'], [1., 12.8], atol=.002)
        self.assertEqual(f['secondPosition'], 'mapped')
        self.assertAlmostEqual(f['secondSeconds'], .9)
        self.assertAlmostEqual(f['secondPostSeconds'], .37)
        self.assertAlmostEqual(f['secondPreSeconds'], .53)
        self.assertAlmostEqual(f['secondErrorSeconds'], 2/30)
        self.assertEqual(f['secondPostErrorSeconds'], f['secondErrorSeconds'])
        self.assertEqual(f['placement'], 'mapped')
        s['bounce'][1:] = px([0, 10., 0])
        self.assertNotIn('secondSeconds', read())
        s['pixelError'] = 50
        self.assertNotIn('secondBounce', read())
        s.pop('pixelError')
        self.assertEqual(read()['secondPosition'], 'noError')
        r['views'][0]['confirmed'] = False
        f = read()
        self.assertEqual(f['secondPosition'], 'unmapped')
        self.assertAlmostEqual(f['secondSeconds'], .9)
        s['timingError'] = .2
        self.assertNotIn('secondSeconds', read())
        s['timingError'] = .03
        del s['clock']
        f = read()
        self.assertNotIn('secondErrorSeconds', f)
        self.assertAlmostEqual(f['secondOffset'], .9)

    def test_moving_camera_invalidation(self):
        p, r = example()
        s = second(r)
        frames = setup_pan(r)
        before = bundle(p, r)
        self.assertEqual(before['derived'][s['id']]['secondBounceStatus'], 'unmapped')
        frames.append(dict(copy.deepcopy(frames[0]), frame=39))
        after = bundle(p, r, before['derived'])
        self.assertEqual(after['derived'][s['id']]['secondBounceStatus'], 'mapped')
        frames[-1]['confirmed'] = False
        new = bundle(p, r, after['derived'])
        self.assertNotIn('secondBounce', new['derived'][s['id']])

    def test_terminal_without_reply_and_replay_mapping(self):
        p, r = example(count=3)
        s = r['shots'][-1]
        s['secondBounce'] = [14.25, *px([2., -13.5, 0])]
        data = bundle(p, r)
        edited = portable(p, data, p['clips'][2:])['data']
        self.assertEqual(s['result'], 'winner')
        ex = edited['current']['rows'][-1]
        self.assertAlmostEqual(ex['secondOffset'], 1.74)
        self.assertAlmostEqual(ex['secondSeconds'], 1.74)
        self.assertAlmostEqual(ex['t']+ex['secondOffset'], 4.65)
        np.testing.assert_allclose(ex['secondBounce'], [-2., 13.5], atol=.001)
        self.assertAlmostEqual(edited['record']['shots'][-1]['secondBounce'][0], 4.65)
        self.assertAlmostEqual(edited['derived'][s['id']]['secondTime'], 4.65)
        s['secondBounce'][0] = 14.4
        with self.assertRaises(ValueError):
            validate(r, p)

    def test_baked_ring_appears_for_the_second_contact_with_ground(self):
        p, r = example()
        s = second(r)
        data = bundle(p, r)
        style = Layout(p, data, None)
        image = av.VideoFrame.from_image(picture())
        x, y = map(round, style.plan(data['derived'][s['id']]['secondBounce']))

        def crop(i):
            frame = style.frame(image, p['assets'][0], p['clips'][0], i/30)
            return frame.to_ndarray(format='rgb24')[y-11:y+11, x-11:x+11].astype(float)
        self.assertGreater(abs(crop(39)-crop(38)).mean(), 12.)
