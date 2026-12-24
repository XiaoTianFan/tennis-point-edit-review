"""The client can only report success for this acquisition, render plan and movie."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from demo.match_exchange import example
from coach_exchange_series import sha
from replay_render import SITE, deliver, inputs, options, parser, receipt, trusted


class Client(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.body = example()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.output = self.root / 'pov.mp4'
        self.analysis = self.root / 'analysis.json'
        self.analysis.write_bytes(self.body)
        self.analysis.with_suffix('.sha256').write_text(sha(self.body) + '\n')
        self.args = parser().parse_args(
            [
                str(self.output),
                '--analysis',
                str(self.analysis),
                '--kit',
                str(self.root),
                '--viewer',
                'A',
                '--layout',
                'pov',
            ]
        )

    def test_local_or_exact_production_page_only(self):
        self.assertEqual(trusted(SITE + '/'), SITE)
        self.assertEqual(trusted('http://127.0.0.1:4123/match-replay'), 'http://127.0.0.1:4123/match-replay')
        for url in (
            'file:///match-replay',
            'http://localhost.evil.test:5000/match-replay',
            'http://fake@localhost:5000/match-replay',
            SITE + '?next=example',
            SITE + '#ym-replay',
            'https://example.org/match-replay',
            'http://[::1]:4222/other',
        ):
            with self.assertRaises(ValueError):
                trusted(url)
        with self.assertRaises(ValueError):
            trusted(SITE, browser=True)

    def test_unverified_files_cannot_reach_the_browser(self):
        self.args.sha256 = '1' * 64
        with patch('replay_render.capture') as browser, self.assertRaisesRegex(ValueError, 'Wrong analysis'):
            deliver(self.args)
        browser.assert_not_called()
        self.args.sha256 = None
        self.args.recording = self.root / 'other.mp4'
        self.args.recording.write_bytes(b'other bytes')
        self.args.layout = 'comparison'
        with (
            patch('replay_render.conformance'),
            patch('replay_render.capture') as browser,
            self.assertRaisesRegex(ValueError, 'Wrong recording'),
        ):
            deliver(self.args)
        browser.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_wrong_edition_mismatched_cues_invalid_camera(self):
        self.args.cues = self.root / 'replay.json'
        self.args.cues.write_text(
            json.dumps(
                dict(
                    schema='tenmulate-replay-cues/v1',
                    sha256=sha(self.body),
                    revision=2,
                    analysisId='synthetic-review',
                )
            )
        )
        with patch('replay_render.conformance'), self.assertRaisesRegex(ValueError, 'another analysis'):
            inputs(self.args)
        self.args.eye_height = float('nan')
        with self.assertRaisesRegex(ValueError, 'eye height'):
            options(self.args, 4)
        with self.assertRaises(ValueError):
            receipt(dict(source='demo', revision=1), dict(source='agent', revision=1))

    def test_failed_decode_does_not_leave_a_deliverable(self):
        def capture(args, analysis, expected, tmp):
            video = tmp / 'unreadable.mp4'
            video.write_bytes(b'bad encodes fail')
            return video, dict(codec='avc', frames=1, fps=30, width=960, height=540)

        with (
            patch('replay_render.conformance'),
            patch('replay_render.capture', side_effect=capture),
            patch('replay_render.verify_movie', side_effect=ValueError('damaged')),
        ):
            with self.assertRaisesRegex(ValueError, 'damaged'):
                deliver(self.args)
        self.assertFalse(self.output.exists())
        self.assertFalse(self.output.with_suffix('.replay.json').exists())
