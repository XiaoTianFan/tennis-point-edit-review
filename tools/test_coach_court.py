"""Independent checks on synthetic paint and anonymous observation callbacks."""
import copy
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock
import sys
import unittest
from unittest.mock import patch

import cv2 as cv
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'skills/tennis-point-edit-review/scripts')]

from coach_court import automatic, CameraCorrection, radial, reviewed_camera, to_reference
from coach_stream import observations, pose_tiles, refine_stance, stationary_candidates
from coach_exchange_clock import Clock
from coach_stabilize import stabilize
import coach_stabilize
import cv_stream
from demo.coach_demo import synthetic, picture
import cv_gpu


class Stance(unittest.TestCase):
    def test_optional_detail_uses_padding_and_registered_native_pixels(self):
        raw = np.zeros((540, 960, 3), np.uint8)
        raw[110:210, 350:670] = 230
        tile, transform = pose_tiles(raw, (350, 110, 320, 100))
        self.assertEqual(tile.shape, (640, 640, 3))
        self.assertIsNone(transform(15, 212))
        for label, pt, expected in [('detail', [320, 108], [510, 160]), ('full', [320, 400], [480, 270])]:
            view, scale, offset = transform(*pt)
            self.assertEqual(view, label)
            np.testing.assert_allclose(scale*pt+offset, expected)
        self.assertTrue(np.all(tile[108, 320] == 230))
        with self.assertRaises(ValueError):
            pose_tiles(raw, (350, 110, 601, 491))
        with self.assertRaises(ValueError):
            pose_tiles(raw, (0, 0, 960, 540))
        with self.assertRaises(ValueError):
            pose_tiles(raw[:, :540], (0, 0, 120, 90))

    def test_recurrent_background_is_a_suggestion(self):
        rows = [[(120+(i%3), 75), (i*3, 100)] for i in range(25)]
        self.assertEqual(stationary_candidates(rows, 4), [[121., 75.]])
        self.assertEqual(stationary_candidates([r[:1] for r in rows], 4), [])
        self.assertEqual(stationary_candidates(rows[:3], 4), [])
        self.assertEqual(stationary_candidates(rows+[[]]*24, 4), [])
        self.assertEqual(stationary_candidates([[(100, 100)]*5]+[[]]*20, 4), [])
        with self.assertRaises(ValueError):
            stationary_candidates(rows, 0)

    def test_sparse_vfr_with_a_spectator(self):
        times = np.cumsum(np.resize([.028, .042, .03], 100))
        baseline = np.column_stack([times*.8, times*0+12])
        planted = [0, 47, 99]
        observed = baseline.copy()
        observed[:, 1] += .55*np.sin(np.pi*(times-times[0])/(times[47]-times[0]))
        samples = [(i, observed[i], .85) for i in range(1, 100, 5)]
        estimate = refine_stance(times, baseline, samples, fixed=planted)
        self.assertTrue(np.array_equal(estimate[planted], baseline[planted]))
        self.assertLess(np.mean(abs(estimate-observed)), .04)
        np.testing.assert_allclose(estimate, refine_stance(
            times, baseline, [*samples, (12, [8, 19], 1)], fixed=planted))
        np.testing.assert_array_equal(baseline, refine_stance(times, baseline, []))

    def test_reject_invalid_samples_and_clocks(self):
        for samples in [[(0, [1, 2], 2)], [(-1, [1, 2], .4)], [(1, [0, np.nan], .4)],
                        [(2, [1, 1], .4)]*2]:
            with self.assertRaises(ValueError):
                refine_stance([.2, .4, .5], [[1, 2]]*3, samples)
        with self.assertRaises(ValueError):
            refine_stance([.1, .1], [[1, 2]]*2, [])


class Court(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, record = synthetic(count=1)
        cls.view = dict(record['views'][0], confirmed=True)
        cls.gray = np.array(picture().convert('L'))

    def test_independent_and_manual_disagreement(self):
        blank = automatic(self.gray, dict(marks={}))
        self.assertEqual(blank['comparison'], 'manual_needed')
        self.assertGreaterEqual(len(blank['candidates']), 6)
        view = copy.deepcopy(self.view)
        view['marks']['nearSL'][0] += 60
        result = automatic(self.gray, view)
        self.assertEqual(result['preview'], blank['preview'])
        self.assertEqual(result['status'], 'conflict')
        self.assertEqual(result['candidates'], {})
        with self.assertRaises(ValueError):
            reviewed_camera(self.gray, view)
        with self.assertRaises(ValueError):
            reviewed_camera(self.gray, dict(self.view, confirmed=False))

    def test_projection_and_lens(self):
        original = copy.deepcopy(self.view)
        result = reviewed_camera(self.gray, self.view)
        self.assertIsNotNone(result['camera'])
        self.assertEqual(result['lensK'], 0)
        self.assertEqual(self.view, original)
        marks = np.array(list(self.view['marks'].values()))
        sample = radial(marks, self.gray.shape, -.045)
        np.testing.assert_allclose(radial(sample, self.gray.shape, -.045, inverse=True), marks, atol=.001)
        y, x = np.indices(self.gray.shape)
        source = radial(np.stack([x, y], axis=2), self.gray.shape, -.045, inverse=True)
        distorted = cv.remap(self.gray, source.astype('float32'), None, cv.INTER_LINEAR)
        found = automatic(distorted, dict(marks={}))
        self.assertAlmostEqual(found['lensK'], -.045, delta=.012)

    def test_cut_and_displacement(self):
        blank = np.zeros_like(self.gray)
        self.assertEqual(automatic(blank, self.view)['status'], 'insufficient')
        tracker = CameraCorrection(self.gray, self.view['marks'])
        mat = np.array([[1, 0, 11.3], [0, 1, -5.8]])
        warped = cv.warpAffine(self.gray, mat, self.gray.shape[::-1])
        for _ in range(3):
            r = tracker.estimate(warped)
            np.testing.assert_allclose(to_reference([[211.3, 394.2]], r, self.gray.shape),
                                       [[200, 400]], atol=.55)
        bad = tracker.estimate(blank)
        self.assertIsNone(bad['referenceToFrame'])
        with self.assertRaises(ValueError):
            to_reference([[260, 367]], bad, self.gray.shape)
        self.assertIsNotNone(tracker.estimate(self.gray)['referenceToFrame'])

    def test_export_registration_is_source_timed_and_preserves_the_study(self):
        view = self.view
        name = view['id']
        clock = Clock(dict(size=8, sha256='1'*64), 25, 0, Fraction(1, 1000), 0,
                      (0, 40, 91, 135, 175), Fraction(1, 5))
        maps = {name: dict(H=[1], camera=[[1]], rmsPx=2.)}
        project = dict(assets=[dict(id=view['assetId'])])
        record = dict(views=[view])
        shots = [dict(viewId=name, clock='source', clockEvidence='Seen', t=.089, feet=[211, 395],
                      track=[[.091, 211, 395]], bounce=[.135, 211, 395], pixelError=2.)]
        untouched = copy.deepcopy(shots)
        mat = np.array([[1., 0, 11], [0, 1., -5]])
        warped = cv.warpAffine(self.gray, mat, self.gray.shape[::-1])
        def run(last):
            with patch.object(coach_stabilize, '_images',
                              return_value=[(0, self.gray), (.091, warped), (.135, last)]):
                return stabilize(project, record, shots, maps, clock, [name])
        corrected, new_maps, counts = run(warped)
        self.assertEqual(counts, {name: 3})
        self.assertEqual(corrected[0]['t'], shots[0]['t'])
        np.testing.assert_allclose(corrected[0]['feet'], [200, 400], atol=.55)
        np.testing.assert_allclose(corrected[0]['track'][0], [.091, 200, 400], atol=.55)
        self.assertIsNotNone(new_maps[name]['camera'])
        with self.assertRaisesRegex(ValueError, 'Uncertain'):
            run(np.zeros_like(self.gray))
        self.assertEqual(shots, untouched)
        self.assertEqual(maps[name]['H'], [1])

    def test_synchronized_observations_preserve_pts_and_holes(self):
        frames = [(0, 0), (.038, 1), (.08, 2), (.115, 3), (.2, 4), (1.02, 5)]
        class Tracker:
            def estimate(self, index):
                return dict(referenceToFrame=None if index == 1 else True)
        def stream(frames):
            return list(observations(frames, gray=lambda x:x, correction=Tracker(),
                                     ball=lambda x,g:x, players=lambda x:x, player_interval=.25,
                                     windows=[(0, .2), (1., 2.)]))
        records = stream(frames)
        self.assertEqual([r['players'] for r in records], [0, None, 2, None, 5])
        self.assertEqual([r['ball'] for r in records], [0, None, 2, 3, 5])
        with self.assertRaises(ValueError):
            stream([(0, 0), (0, 1)])


class Pilot(unittest.TestCase):
    def test_native_without_measurement_never_probes(self):
        with patch.object(cv_gpu, 'device', side_effect=AssertionError):
            for config, seconds in (({}, 2), ({'device':'cuda', 'players':{}}, None)):
                self.assertEqual(cv_gpu.pilot(None, None, config, seconds)['route'], 'native')

    def test_device_review_and_speed_gates(self):
        spec = dict(name='synthetic', capability=[8, 6])
        report = dict(device=spec, nativeSeconds=20, wallSeconds=11, peakReservedBytes=100,
                      ballFrames=5, playerFrames=2)
        for args in (({}, 200, 1, True), (spec, 105, 1, True), (spec, 200, None, True),
                     (spec, 200, 10, True), (spec, 200, 1, False), (spec, 200, float('nan'), True)):
            self.assertEqual(cv_gpu.decision(report, *args)['route'], 'native')
        self.assertEqual(cv_gpu.decision(report, spec, 200, 4, True)['route'], 'cuda')
        self.assertEqual(cv_gpu.decision(dict(report, playerFrames=0), spec, 200, 1, True)['route'], 'native')

    def test_local_pilot_reuses_observations_and_checks_configuration(self):
        # Real VFR decode, checkpoint and resume. No accelerator or weights required.
        from test_coach_exchange import real_video
        from test_cv_stream import SyntheticDetector
        from test_cv_players import SyntheticPlayers
        torch = MagicMock()
        torch.cuda.max_memory_reserved.return_value = 100
        with TemporaryDirectory() as tmp, patch.dict(sys.modules, torch=torch), \
                patch.object(cv_gpu, 'device', return_value=({'name': 'synthetic'}, 600)), \
                patch.object(cv_stream, 'WASB', SyntheticDetector), patch.object(cv_stream, 'Players', SyntheticPlayers):
            root = Path(tmp)
            source = root/'test.mp4'
            real_video(source, variable=True)
            config = dict(device='cuda', batch=4, chunkFrames=24, maxFrames=100)
            for name in ('weights', 'modelConfig', 'module'):
                (root/name).write_text('synthetic')
                config[name] = str(root/name)
            for joint in (False, True):
                if joint:
                    config.update(players=dict(device='cuda', weights=config['weights'],
                                               architecture=config['modelConfig'], stride=6))
                directory = root/('both' if joint else 'ball')
                first = cv_gpu.pilot(source, directory, config, 180)
                self.assertEqual(first['route'], 'native')
                self.assertEqual(first['pilot']['frames'], 24)
                self.assertEqual(first['pilot']['playerFrames'], 4 if joint else 0)
                chunk = cv_stream.read(directory/'state.json')['chunks'][0]
                self.assertEqual(cv_gpu.resume(source, directory, config, 1, False)['route'], 'native')
                with self.assertRaisesRegex(ValueError, 'changed'):
                    cv_gpu.resume(source, directory, dict(config, batch=2), 1, True)
                self.assertEqual(cv_gpu.resume(source, directory, config, 1, True)['status'], 'complete')
                result = cv_stream.read(directory/'result.json')
                self.assertEqual(result['chunks'][0], chunk)
                self.assertEqual(result['coverage']['frames'], 40)
