"""Timed review aids cannot edit observations or substitute proxy frame indices."""
import base64
from fractions import Fraction
import shutil
import sys
from pathlib import Path
import tempfile
import unittest

import av
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills/tennis-point-edit-review/scripts'))

from coach_streak import GAP, THRESHOLDS, bounded, pixels, project_changes, streak, window
from source_binding import mapping
from media_probe import metadata, identity


def tiny_frame(i):
    image = np.full((120, 240, 3), (23, 48, 63), np.uint8)
    image[:, 212:216] = [220, 240, 231]
    image[58:65, 12*i+18:12*i+24] = [198, 247, 45]
    return image


class StreakTests(unittest.TestCase):
    def test_changes_are_source_ordinals_and_edges_are_unavailable(self):
        frames = list(map(tiny_frame, range(15)))
        times = [dict(t=i/30) for i in range(15)]
        when, energy = project_changes(frames, times)
        for i in range(15):
            y, x = 61, 12*i+20
            if GAP <= i < 15-GAP:
                self.assertEqual(int(when[y, x]), i)
                self.assertGreater(energy[y, x], THRESHOLDS[0])
            else:
                self.assertEqual(energy[y, x], 0)
        self.assertFalse(energy[:, 213].any())
        self.assertFalse(project_changes([frames[0]]*15, times)[1].any())
        self.assertFalse(project_changes(frames, [dict(t=i*.3) for i in range(15)])[1].any())
        with self.assertRaises(ValueError):
            project_changes(frames[:6], times)
        with self.assertRaises(ValueError):
            project_changes(frames[:5]+[frames[-1][::2]], times)
        with self.assertRaises(ValueError):
            project_changes([frames[0]]*251, [dict(t=i/200) for i in range(251)])

    def test_budget_and_orientation(self):
        self.assertEqual(bounded(dict(width=1080, height=1920)), (720, 1280))
        self.assertEqual(bounded(dict(width=1280, height=960)), (960, 720))
        for k in range(4):
            size = (120, 240) if k % 2 else (240, 120)
            frame = av.VideoFrame.from_ndarray(tiny_frame(1), format='rgb24')
            np.testing.assert_array_equal(pixels(frame, k, size), np.rot90(tiny_frame(1), k))

    def test_cut_and_duration_guards(self):
        p = dict(fps='30', assets=[dict(id='v')], clips=[
            dict(assetId='v', pointId='p', inFrame=30, outFrame=180),
            dict(assetId='v', pointId='p', inFrame=180, outFrame=240),
            dict(assetId='v', pointId='p', inFrame=0, outFrame=500, kind='hold')])
        r = dict(views=[dict(id='court', assetId='v', start=0, stop=7)])
        q = dict(viewId='court', pointId='p', start=1, stop=4)
        self.assertEqual(window(p, r, q)[1:], (1, 4))
        for first, stop in [(False, 4), (1, None), (.999, 2), (2, 2), (2, 5.01), (5.5, 6.2), (6.1, 7.1)]:
            with self.assertRaises(ValueError):
                window(p, r, dict(q, start=first, stop=stop))
        with self.assertRaises(ValueError):
            window(p, r, dict(q, pointId='other'))


    @unittest.skipUnless(shutil.which('ffprobe'), 'ffprobe required')
    def test_vfr_original_preserves_times_not_a_fictitious_proxy_grid(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'sample.mp4'
            base = Fraction(1, 600)
            ticks = [0, 22, 44, 70, 90, 105, 118, 129, 146, 163, 176, 213, 246, 267, 301]
            with av.open(str(path), mode='w') as dst:
                stream = dst.add_stream('libx264', rate=30)
                stream.width = 240
                stream.height = 120
                stream.pix_fmt = 'yuv420p'
                stream.codec_context.time_base = base
                for i, pts in enumerate(ticks):
                    f = av.VideoFrame.from_ndarray(tiny_frame(i), format='rgb24')
                    f.pts, f.time_base = pts, base
                    dst.mux(stream.encode(f))
                dst.mux(stream.encode())
            asset = dict(id='v', width=240, height=120, originalPath=str(path),
                         sourceStartSeconds=.03, sourceIdentity=identity(path), sourceMapping=mapping(metadata(path), .03))
            p = dict(fps='30', assets=[asset], clips=[dict(assetId='v', pointId='p', inFrame=0, outFrame=15)])
            r = dict(views=[dict(id='c', assetId='v', start=0, stop=.5)])
            request = dict(viewId='c', pointId='p', start=0, stop=.45)
            v = streak(p, r, request)
            self.assertEqual(v['status'], 'seek_only')
            self.assertEqual(sorted(Path(folder).iterdir()), [path])
            self.assertEqual(len(v['samples']), len(ticks) - 2)
            for a, pts in zip(v['samples'], ticks[1:-1]):
                self.assertAlmostEqual(a['t'], float(pts*base) - .03)
                self.assertEqual(Fraction(a['timeBase']) * a['pts'], pts * base)
            t, value = np.frombuffer(base64.b64decode(v['map']), np.uint8).reshape(120, 240, 2)[61, 104]
            self.assertEqual(t, 6)
            self.assertGreater(value, v['thresholds'][0])
            self.assertAlmostEqual(v['samples'][t]['t'], 129/600-.03)
            png = path.with_suffix('.png')
            meta = streak(p, r, request, png)
            with Image.open(png) as image:
                self.assertEqual(image.size, (240, 120))
                self.assertEqual(image.getpixel((213, 52)), (17, 21, 23))
            self.assertEqual(meta['samples'], v['samples'])
            self.assertNotIn('map', meta)
            with self.assertRaises(FileExistsError):
                streak(p, r, request, png)
            asset['sourceIdentity']['sha256'] = 'x'*64
            with self.assertRaises(ValueError):
                streak(p, r, request)
