"""The client can only report success for this acquisition, render plan and movie."""

import base64
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import subprocess
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from demo.match_exchange import example
from coach_exchange_series import sha
from delivery import SDR, verify_movie
from replay_render import (
    SITE,
    deliver,
    inputs,
    options,
    parser,
    portable_movie,
    receipt,
    render_with_progress,
    trusted,
    verify_plan,
)


class Client(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.body = example()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.output = self.root / "pov.mp4"
        self.analysis = self.root / "analysis.json"
        self.analysis.write_bytes(self.body)
        self.analysis.with_suffix(".sha256").write_text(sha(self.body) + "\n")
        self.args = parser().parse_args(
            [
                str(self.output),
                "--analysis",
                str(self.analysis),
                "--kit",
                str(self.root),
                "--viewer",
                "A",
                "--layout",
                "pov",
            ]
        )

    def test_render_progress_is_private_and_never_a_success_receipt(self):
        from unittest.mock import Mock

        page = Mock()
        job = page.evaluate_handle.return_value
        job.evaluate.side_effect = [
            dict(phase="rendering", fraction=0.315, remaining=15, session="secret", path="/private"),
            dict(phase="fake", fraction=1),
            dict(phase="saving", fraction=4),
            dict(phase="saving", fraction=0.99, remaining=-1),
            None,
        ]
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as log:
            self.assertIs(render_with_progress(page, {}, None, 30), job.evaluate_handle.return_value)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(
            [json.loads(line) for line in log.getvalue().splitlines()],
            [
                dict(status="running", phase="rendering", percent=31.5, estimatedSecondsLeft=15),
                dict(status="running", phase="saving", percent=99),
            ],
        )
        job.dispose.assert_called_once()
        job.evaluate.side_effect = RuntimeError("interrupted")
        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            render_with_progress(page, {}, None, 30)
        self.assertEqual(job.dispose.call_count, 2)

    def test_attached_transport_uses_bounded_chunks_and_detects_short_reads(self):
        from replay_render import attached_movie

        original = b"abc" * (2**20 + 1)
        chunks = []

        class Task:
            def evaluate(self, script, span=None):
                if not span:
                    return len(original)
                a, b = span
                chunks.append(b - a)
                return base64.b64encode(original[a:b]).decode()

        attached_movie(Task(), self.output, len(original))
        self.assertEqual(self.output.read_bytes(), original)
        self.assertEqual(chunks, [2**20, 2**20, 2**20, 3])
        with self.assertRaisesRegex(ValueError, "size"):
            attached_movie(Task(), self.output, len(original) - 1)
        with (
            patch.object(Task, "evaluate", side_effect=[2, "Zg=="]),
            self.assertRaisesRegex(ValueError, "block"),
        ):
            attached_movie(Task(), self.root / "short", 2)

    def test_local_or_exact_production_page_only(self):
        self.assertEqual(trusted(SITE + "/"), SITE)
        self.assertEqual(
            trusted("http://127.0.0.1:4123/match-replay"), "http://127.0.0.1:4123/match-replay"
        )
        for url in (
            "file:///match-replay",
            "http://localhost.evil.test:5000/match-replay",
            "http://fake@localhost:5000/match-replay",
            SITE + "?next=example",
            SITE + "#ym-replay",
            "https://example.org/match-replay",
            "http://[::1]:4222/other",
        ):
            with self.assertRaises(ValueError):
                trusted(url)
        with self.assertRaises(ValueError):
            trusted(SITE, browser=True)

    def test_unverified_files_cannot_reach_the_browser(self):
        self.args.sha256 = "1" * 64
        with (
            patch("replay_render.capture") as browser,
            self.assertRaisesRegex(ValueError, "Wrong analysis"),
        ):
            deliver(self.args)
        browser.assert_not_called()
        self.args.sha256 = None
        self.args.recording = self.root / "other.mp4"
        self.args.recording.write_bytes(b"other bytes")
        self.args.layout = "comparison"
        with (
            patch("replay_render.conformance"),
            patch("replay_render.capture") as browser,
            self.assertRaisesRegex(ValueError, "Wrong recording"),
        ):
            deliver(self.args)
        browser.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_wrong_edition_mismatched_cues_invalid_camera(self):
        self.args.cues = self.root / "replay.json"
        self.args.cues.write_text(
            json.dumps(
                dict(
                    schema="tenmulate-replay-cues/v1",
                    sha256=sha(self.body),
                    revision=2,
                    analysisId="synthetic-review",
                )
            )
        )
        with patch("replay_render.conformance"), self.assertRaisesRegex(ValueError, "another analysis"):
            inputs(self.args)
        self.args.eye_height = float("nan")
        with self.assertRaisesRegex(ValueError, "eye height"):
            options(self.args, 4)
        with self.assertRaises(ValueError):
            receipt(dict(source="demo", revision=1), dict(source="agent", revision=1))

    def test_3d_does_not_silently_substitute_for_pov_or_skip_source_checks(self):
        self.args.orbit = [0, 0, -20, 30, 14]
        with self.assertRaisesRegex(ValueError, "orbit"):
            options(self.args, 4)
        self.args.layout = "court"
        self.assertEqual(options(self.args, 4)["orbit"]["azimuth"], -20)
        self.args.orbit[2] = float("nan")
        with self.assertRaisesRegex(ValueError, "orbit"):
            options(self.args, 4)
        self.args.orbit = None
        self.args.layout = "court-comparison"
        with patch("replay_render.conformance"), self.assertRaisesRegex(ValueError, "original file"):
            inputs(self.args)

    def test_only_reviewed_ranges_with_consistent_coverage(self):
        opts = options(self.args, 4)
        data = json.loads(self.body)
        cov = dict(
            contacts=7,
            tracks=6,
            projected=0,
            missingTrack=1,
            missingView=0,
            playable=6,
            selected=3,
            selectedProjections=0,
            estimatedEyes=0,
            renderedTimingOnly=0,
        )
        clip = dict(point=1, fromMs=0, toMs=4800, firstFrame=0, frames=144)
        plan = dict(frames=144, clips=[clip], coverage=cov, pointNumbers=[1])
        verify_plan(plan, data, opts)
        for values in (
            dict(fromMs=-1),
            dict(point=2),
            dict(firstFrame=1),
            dict(frames=143),
            dict(toMs=4801),
        ):
            with self.assertRaises(ValueError):
                verify_plan(dict(plan, clips=[dict(clip, **values)]), data, opts)
        with self.assertRaisesRegex(ValueError, "intervals"):
            verify_plan(plan, data, opts, dict(points=[dict(cuts=[[0, 2400], [2500, 4800]])]))
        with self.assertRaisesRegex(ValueError, "coverage"):
            verify_plan(dict(plan, coverage=dict(cov, missingTrack=0, projected=1, playable=7)), data, opts)
        for change in (dict(selected=2), dict(tracks=5, playable=5, missingTrack=2)):
            with self.assertRaisesRegex(ValueError, "coverage"):
                verify_plan(dict(plan, coverage=dict(cov, **change)), data, opts)
        with self.assertRaisesRegex(ValueError, "timing-only"):
            verify_plan(dict(plan, clips=[dict(clip, timing=True)]), data, opts)
        editor = dict(
            sha256="7" * 64,
            durationMs=5200,
            clips=[dict(point=1, fromMs=0, toMs=4800, inMs=100, outMs=4900)],
        )
        cues = dict(points=[dict(cuts=[[0, 4800]])], editor=editor)
        bound = dict(plan, editorSha256=editor["sha256"], clips=[dict(clip, editStartMs=100)])
        verify_plan(bound, data, dict(opts, cut="editor"), cues)
        with self.assertRaisesRegex(ValueError, "different source"):
            verify_plan(
                dict(bound, clips=[dict(clip, editStartMs=0)]), data, dict(opts, cut="editor"), cues
            )
        with self.assertRaisesRegex(ValueError, "Unexpected editor"):
            verify_plan(bound, data, opts, cues)
        with self.assertRaisesRegex(ValueError, "Wrong editor"):
            verify_plan(plan, data, dict(opts, cut="editor"), cues)

    def test_timing_diagram_only_for_explicit_comparison(self):
        data = json.loads(self.body)
        self.args.retain_timing = True
        self.args.cut = "full"
        with self.assertRaisesRegex(ValueError, "Timing diagrams"):
            options(self.args, 4)
        self.args.layout = "comparison"
        self.args.first = 4
        opts = options(self.args, 4)
        clip = dict(point=4, fromMs=14400, toMs=19200, firstFrame=0, frames=144, timing=True)
        cov = dict(
            contacts=1,
            tracks=0,
            projected=0,
            missingTrack=1,
            missingView=0,
            playable=0,
            selected=0,
            selectedProjections=0,
            estimatedEyes=0,
            renderedTimingOnly=1,
            timingClips=1,
        )
        plan = dict(frames=144, clips=[clip], coverage=cov, pointNumbers=[4])
        verify_plan(plan, data, opts)
        with self.assertRaisesRegex(ValueError, "coverage"):
            verify_plan(dict(plan, coverage=dict(cov, renderedTimingOnly=0)), data, opts)
        with self.assertRaisesRegex(ValueError, "supported flight"):
            verify_plan(dict(plan, clips=[dict(clip, timing=False)]), data, opts)
        with self.assertRaisesRegex(ValueError, "Full point"):
            verify_plan(dict(plan, clips=[dict(clip, fromMs=14401)]), data, opts)
        self.args.cut = "highlights"
        with self.assertRaisesRegex(ValueError, "Timing diagrams"):
            options(self.args, 4)

    def test_plan_only_has_no_download_or_published_movie(self):
        self.args.plan_only = True
        self.args.output = None
        with (
            patch("replay_render.conformance"),
            patch("replay_render.capture", return_value=(None, {"frames": 2})),
        ):
            value = deliver(self.args)
        self.assertFalse(value["rendered"])
        self.assertFalse(self.output.exists())
        self.args.projections = True
        with self.assertRaisesRegex(ValueError, "cues file"):
            deliver(self.args)

    def test_interactive_handoff_requires_attached_page_and_never_reports_render(self):
        self.args.open = True
        with self.assertRaisesRegex(ValueError, "Omit the MP4"):
            deliver(self.args)
        self.args.output = None
        with self.assertRaisesRegex(ValueError, "requires --attach"):
            deliver(self.args)
        self.args.attach = "http://127.0.0.1:14577"
        with (
            patch("replay_render.conformance"),
            patch("replay_render.capture", return_value=(None, {"frames": 2})),
        ):
            result = deliver(self.args)
        self.assertTrue(result["opened"])
        self.assertFalse(result["rendered"])

    def test_full_range_canvas_and_webm_to_portable_sdr(self):
        for codec, file, args in [
            (
                "avc",
                "canvas.mp4",
                [
                    "-vf",
                    "scale=out_range=pc,format=yuvj420p",
                    "-c:v",
                    "libx264",
                    "-color_range",
                    "pc",
                    "-colorspace",
                    "bt709",
                    "-color_primaries",
                    "bt709",
                    "-color_trc",
                    "iec61966-2-1",
                ],
            ),
            ("vp9", "canvas.webm", ["-c:v", "libvpx-vp9", "-pix_fmt", "yuv420p"]),
        ]:
            folder = self.root / codec
            folder.mkdir()
            raw = folder / file
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-nostdin",
                    "-n",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=size=320x180:rate=30",
                    "-frames:v",
                    "16",
                    *args,
                    str(raw),
                ],
                check=True,
            )
            metadata = dict(codec=codec, width=320, height=180)
            path, report = portable_movie(raw, metadata, False)
            self.assertEqual(report["method"], "canvas-to-sdr")
            if codec == "avc":
                self.assertEqual(report["input"]["color_range"], "pc")
            verify_movie(path, frames=16, fps=30, width=320, height=180, audio=False)
            same, proof = portable_movie(path, dict(metadata, codec="avc"), False)
            self.assertEqual(path, same)
            self.assertEqual(proof, dict(method="original-avc", input=SDR))
            with self.assertRaisesRegex(ValueError, "dimensions"):
                portable_movie(path, dict(metadata, codec="avc", height=190), False)

    def test_failed_probe_or_decode_does_not_leave_a_deliverable(self):
        def capture(args, analysis, expected, tmp):
            video = tmp / "unreadable.mp4"
            video.write_bytes(b"bad encodes fail")
            return video, dict(codec="avc", frames=1, fps=30, width=960, height=540)

        with (
            patch("replay_render.conformance"),
            patch("replay_render.capture", side_effect=capture),
        ):
            with self.assertRaisesRegex(ValueError, "Cannot inspect"):
                deliver(self.args)
            with (
                patch("replay_render.portable_movie", return_value=(self.root / "invalid", {})),
                patch("replay_render.verify_movie", side_effect=ValueError("damaged")),
                self.assertRaisesRegex(ValueError, "damaged"),
            ):
                deliver(self.args)
        self.assertFalse(self.output.exists())
        self.assertFalse(self.output.with_suffix(".replay.json").exists())
