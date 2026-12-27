"""The client can only report success for this acquisition, render plan and movie."""

import base64
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import subprocess
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from demo.match_exchange import example
from coach_exchange_series import sha
from delivery import SDR, verify_movie
from replay_render import (
    ENGINE_SHA256,
    SITE,
    approved_audio,
    complete_edit,
    deliver,
    engine_request,
    inputs,
    options,
    parser,
    portable_movie,
    read_engine,
    receipt,
    render_with_progress,
    run_page,
    verify_open_tab,
    trusted,
    verify_index,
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

    def test_estimates_and_gaps_stay_in_the_same_reviewed_interval(self):
        from replay_render import check_gaps, check_repair, repair_rows
        opts = dict(layout='pov')
        point = dict(startMs=100, endMs=3200, nearId='A')
        shot = dict(shotId='s1', playerId='A', tMs=500, result='in', stroke='forehand')
        reply = dict(shotId='s2', playerId='B', tMs=1400, result='unknown', stroke='backhand')
        row = dict(shots=[{}, dict(linked=True)])
        mark = dict(point=1, shot=1, tMs=500, fromMs=500, toMs=1400, kind='reply', recovered=True)
        plan = dict(review=[], repairs=[mark])
        self.assertEqual(repair_rows(plan, opts), {(1, 1): mark})
        for wrong in [dict(layout='diagram'), dict(opts, continuity=False)]:
            with self.assertRaises(ValueError):
                repair_rows(plan, wrong)
        with self.assertRaises(ValueError):
            repair_rows(dict(plan, repairs=[mark, mark]), opts)
        def verify(m=mark, end=reply, cues=row, measured=False, cue=None):
            check_repair(m, point, [shot, end], 1, cues, cue or {}, None, measured)
        verify()
        for wrong in [dict(end=dict(reply, playerId='A')), dict(end=dict(reply, stroke='serve')),
                      dict(cue=dict(secondBounceMs=1200)), dict(m=dict(mark, tMs=499)),
                      dict(cues=dict(row, cuts=[[100, 900], [1200, 3200]])),
                      dict(cues=dict(shots=[{}, dict(linked=False)])), dict(measured=True),
                      dict(m=dict(mark, kind='zone')), dict(m=dict(mark, kind='image')),
                      dict(m=dict(mark, toMs=1401))]:
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                verify(**wrong)
        gap = dict(point=1, shot=1, tMs=500, fromMs=710, toMs=1050)
        clips = [dict(point=1, fromMs=200, toMs=1100)]
        def validate(*gaps):
            check_gaps(dict(gaps=list(gaps), clips=clips), {1: [(500,), (1400,)]}, opts)
        validate(gap)
        for wrong in [[dict(gap, point=2)], [dict(gap, toMs=1101)], [dict(gap, fromMs=498)], [gap, gap]]:
            with self.assertRaises(ValueError):
                validate(*wrong)

    def test_venue_is_optional_and_only_applies_to_rendered_courts(self):
        self.assertNotIn("venue", options(self.args, 3))
        for name in ("practice-hall-1", "practice-hall-2"):
            with patch.object(self.args, "venue", name):
                self.assertEqual(options(self.args, 3)["venue"], name)
                for key, value in (("layout", "diagram"), ("engine", self.root / "legacy.tgz")):
                    with patch.object(self.args, key, value), self.assertRaises(ValueError):
                        options(self.args, 3)

    def test_attention_movement_and_stack_settings_are_optional_and_bounded(self):
        before = options(self.args, 3)
        self.assertNotIn("videoBelow", before)
        self.assertEqual(before["camera"]["splitStep"], 0.25)
        self.assertEqual(before["camera"]["footwork"], 0.25)
        with patch.object(self.args, "split_step", 0):
            self.assertEqual(options(self.args, 3)["camera"], dict(before["camera"], splitStep=0))
        with patch.object(self.args, "layout", "comparison"), patch.object(self.args, "footwork", 0):
            self.assertEqual(options(self.args, 3)["camera"], dict(before["camera"], footwork=0))
        for name, value in (("layout", "court"), ("layout", "diagram"), ("engine", self.root / "legacy.tgz")):
            with patch.object(self.args, name, value):
                self.assertEqual(set(options(self.args, 3)["camera"]), {"height", "setback", "fov", "tracking"})
        self.args.video_below = True
        with self.assertRaises(ValueError):
            options(self.args, 3)
        self.args.layout, self.args.tracking = "comparison", 1.25
        self.args.ball_focus, self.args.opponent_focus, self.args.target_focus = 1.7, 0, 2
        self.args.split_step, self.args.footwork = 0.25, 0.45
        plan = options(self.args, 3)
        self.assertTrue(plan["videoBelow"])
        self.assertEqual(plan["camera"], dict(before["camera"], tracking=1.25, ballFocus=1.7,
                         opponentFocus=0, targetFocus=2, splitStep=0.25, footwork=0.45))
        for name, bad in (("tracking", 1.26), ("ball_focus", -1), ("target_focus", 2.1),
                          ("split_step", 1.1), ("footwork", float("nan"))):
            with patch.object(self.args, name, bad), self.assertRaises(ValueError):
                options(self.args, 3)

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

    def test_open_tab_confirms_the_displayed_file_not_the_internal_analysis(self):
        from unittest.mock import Mock

        page = Mock()
        for identity, prefix in [({"sha256": "a" * 64}, "a"), ({"sha256": "a" * 64, "matchSha256": "b" * 64}, "b")]:
            verify_open_tab(page, identity)
            args, kwargs = page.wait_for_function.call_args
            self.assertEqual(kwargs["arg"], prefix * 10)
            self.assertIn("manual", args[0])
            self.assertIn(".replay-id", args[0])

    def test_incompatible_site_and_expired_jobs_cannot_publish_a_result(self):
        from unittest.mock import Mock

        page = Mock(url=SITE)
        page.wait_for_function.side_effect = TimeoutError()
        with self.assertRaisesRegex(ValueError, "No files were sent"):
            run_page(page, Mock(site=SITE), self.root / "never.json", {}, None)
        page.evaluate.assert_not_called()
        page.evaluate_handle.assert_not_called()
        for handoff in (False, True):
            job = Mock()
            page.evaluate_handle.return_value = job
            job.evaluate.return_value = {"expired": True}
            with self.assertRaisesRegex(ValueError, r"timed out after 3 s.*No MP4.*--timeout"):
                render_with_progress(page, {}, None, 3, handoff=handoff)
            self.assertEqual(page.evaluate_handle.call_args.args[1][-2:], [3000, handoff])
            job.dispose.assert_called_once()
            job.evaluate_handle.assert_not_called()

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

    def test_offline_engine_checks_precede_project_access(self):
        self.args.engine = self.root / "website.tgz"
        self.args.engine.write_bytes(b"incorrect")
        with patch("replay_render.inputs") as match, patch("replay_render.capture") as browser:
            with self.assertRaisesRegex(ValueError, "archive size"):
                deliver(self.args)
            with (
                patch("replay_render.ENGINE_BYTES", 9),
                patch("replay_render.tarfile.open") as unpack,
                self.assertRaisesRegex(ValueError, "engine SHA-256"),
            ):
                deliver(self.args)
            unpack.assert_not_called()
            self.args.attach = "http://127.0.0.1:9222"
            with self.assertRaisesRegex(ValueError, "isolated browser"):
                deliver(self.args)
            self.args.attach = None
            self.args.open = True
            with self.assertRaisesRegex(ValueError, "isolated browser"):
                deliver(self.args)
        match.assert_not_called()
        browser.assert_not_called()
        self.assertFalse(self.output.exists())
        with redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
            parser().parse_args(["--site", SITE, "--engine", "web.tgz"])
        self.assertIn("not allowed with argument", err.getvalue())

    def test_offline_assets_are_read_in_memory_and_deny_foreign_requests(self):
        from unittest.mock import Mock

        archive = self.root / "app.tgz"
        with tarfile.open(archive, "w:gz") as bundle:
            for name in ("./index.html", "./assets/view.js"):
                entry = tarfile.TarInfo(name)
                entry.size = 4
                bundle.addfile(entry, io.BytesIO(b"test"))
        with (
            patch("replay_render.ENGINE_BYTES", archive.stat().st_size),
            patch("replay_render.ENGINE_SHA256", sha(archive.read_bytes())),
        ):
            assets = read_engine(archive)
        self.assertFalse((self.root / "index.html").exists())
        origin = "http://127.0.0.1:4173/"
        for path, mime in (("match-replay", "text/html"), ("assets/view.js?v=1", "text/javascript")):
            route = Mock()
            route.request.method, route.request.url = "GET", origin + path
            engine_request(route, origin, assets)
            route.fulfill.assert_called_once_with(body=b"test", content_type=mime)
            route.continue_.assert_not_called()
        for method, url in (
            ("POST", origin + "match-replay"),
            ("GET", origin + "private.mp4"),
            ("GET", "http://127.0.0.1:41730/match-replay"),
            ("GET", "https://example.org/assets/view.js"),
        ):
            route = Mock()
            route.request.method, route.request.url = method, url
            engine_request(route, origin, assets)
            route.abort.assert_called_once()
            route.fulfill.assert_not_called()
            route.continue_.assert_not_called()

    def test_offline_plan_identifies_the_checked_build(self):
        self.args.plan_only = True
        self.args.output = None
        self.args.engine = self.root / "pinned.tgz"
        with (
            patch("replay_render.read_engine", return_value={"index.html": b"checked"}),
            patch("replay_render.conformance"),
            patch("replay_render.capture", return_value=(None, {"frames": 2})),
        ):
            result = deliver(self.args)
        self.assertEqual(result["engineSha256"], ENGINE_SHA256)
        self.assertFalse(result["rendered"])
        self.assertFalse(self.output.exists())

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

    def test_court_lens_is_independent_of_the_first_person_lens_and_optional(self):
        self.args.layout = "court-comparison"
        self.args.court_fov = 98.5
        with self.assertRaisesRegex(ValueError, "court-fov"):
            options(self.args, 4)
        self.args.orbit = [0, -7.6, -2, 24, 15.5]
        self.args.fov = 72
        for lens in (35, 98.5, 135):
            self.args.court_fov = lens
            spec = options(self.args, 4)
            self.assertEqual(spec["orbit"]["fov"], lens)
            self.assertEqual(spec["camera"]["fov"], 72)
        for lens in (34.99, 135.1, float("nan"), float("inf")):
            self.args.court_fov = lens
            with self.assertRaisesRegex(ValueError, "court-fov"):
                options(self.args, 4)
        self.args.court_fov = None
        self.assertNotIn("fov", options(self.args, 4)["orbit"])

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
        editor.update(frameClock=dict(fps=[30, 1], frames=156))
        editor["clips"][0].update(inFrame=3, outFrame=147)
        current = dict(bound, clips=[dict(clip, editStartMs=100, editFrames=[3, 147])])
        verify_plan(current, data, dict(opts, cut="editor"), cues)
        for pair in (None, [3, 146], [3.0, 147], [3, 147, 150]):
            bad = dict(bound, clips=[dict(clip, editStartMs=100, editFrames=pair)])
            with self.assertRaisesRegex(ValueError, "different pictures"):
                verify_plan(bad, data, dict(opts, cut="editor"), cues)
        for change in (dict(fps=[30, 0]), dict(frames=157), dict(fps=[30, True])):
            broken = dict(editor, frameClock=dict(editor["frameClock"], **change))
            with self.assertRaisesRegex(ValueError, "frame clock"):
                verify_plan(current, data, dict(opts, cut="editor"), dict(cues, editor=broken))
        editor["clips"][0].update(inFrame=2)
        with self.assertRaisesRegex(ValueError, "frame interval"):
            verify_plan(current, data, dict(opts, cut="editor"), cues)

    def test_continuous_diagram_keeps_tracks_but_never_claims_3d_output(self):
        data = json.loads(self.body)
        self.args.layout = "diagram"
        self.args.last = 1
        self.args.cut = "full"
        opts = options(self.args, 4)
        self.assertTrue(opts["retainTiming"])
        shots = data["points"][0]["shots"]
        rows = [
            dict(point=1, shot=i, tMs=s["tMs"], retained=True, reason="diagram")
            for i, s in enumerate(shots, 1)
        ]
        cov = dict(
            contacts=3, tracks=3, projected=0, missingTrack=0, missingView=0, playable=3,
            selected=0, selectedProjections=0, estimatedEyes=0, renderedTimingOnly=3, timingClips=1,
        )
        clip = dict(point=1, fromMs=0, toMs=4800, firstFrame=0, frames=144, timing=True)
        plan = dict(frames=144, clips=[clip], coverage=cov, pointNumbers=[1], review=rows)
        verify_plan(plan, data, opts)
        with self.assertRaisesRegex(ValueError, "3D clip"):
            verify_plan(dict(plan, clips=[dict(clip, timing=False)]), data, opts)
        with self.assertRaisesRegex(ValueError, "coverage"):
            verify_plan(plan, data, dict(opts, layout="comparison"))
        self.args.projections = True
        with self.assertRaisesRegex(ValueError, "projections"):
            options(self.args, 4)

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
        row = dict(
            point=4,
            pointId=data["points"][3]["pointId"],
            shot=1,
            shotId=data["points"][3]["shots"][0]["shotId"],
            tMs=14800,
            clip=1,
            frame=12,
            origin="analysis",
        )
        verify_plan(dict(plan, contactIndex=[row]), data, opts)
        for change in (dict(clip=True), dict(frame=11), dict(shotId="other"), dict(origin="opening")):
            with self.assertRaisesRegex(ValueError, "Contact index"):
                verify_plan(dict(plan, contactIndex=[dict(row, **change)]), data, opts)
        with self.assertRaisesRegex(ValueError, "coverage"):
            verify_plan(dict(plan, coverage=dict(cov, renderedTimingOnly=0)), data, opts)
        with self.assertRaisesRegex(ValueError, "supported flight"):
            verify_plan(dict(plan, clips=[dict(clip, timing=False)]), data, opts)
        with self.assertRaisesRegex(ValueError, "Full point"):
            verify_plan(dict(plan, clips=[dict(clip, fromMs=14401)]), data, opts)
        self.args.cut = "highlights"
        self.assertTrue(options(self.args, 4)["retainTiming"])
        self.args.layout = "court"
        with self.assertRaisesRegex(ValueError, "Timing diagrams"):
            options(self.args, 4)

    def test_contact_index_distinguishes_a_cut_a_short_tail_and_a_local_serve(self):
        def source():
            return [
                dict(
                    point=1,
                    pointId="P",
                    shot=i,
                    shotId=s,
                    tMs=t,
                    clip=None,
                    frame=None,
                    origin="opening" if i == 1 else "analysis",
                )
                for i, (s, t) in enumerate([("P-serve", 10), ("P-1", 1020), ("P-2", 4999)], 1)
            ]

        clips = [dict(point=1, fromMs=1000, toMs=5000, firstFrame=0, frames=160)]
        rows = source()
        rows[1].update(clip=1, frame=1)
        rows[2].update(clip=1)
        verify_index(rows, source(), clips, 30, 0.75)
        for i, change in [(0, dict(clip=1)), (1, dict(shot=1)), (1, dict(frame=True)), (2, dict(frame=159))]:
            invalid = list(rows)
            invalid[i] = dict(rows[i], **change)
            with self.assertRaisesRegex(ValueError, "Contact index"):
                verify_index(invalid, source(), clips, 30, 0.75)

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

    def test_inspection_explains_empty_view_and_never_validates_it_as_a_movie(self):
        data = json.loads(self.body)
        self.args.first = 4
        opts = options(self.args, 4)
        missing = dict(point=4, shot=1, tMs=14800, reason="noFlight", retained=False)
        coverage = dict(
            contacts=1,
            tracks=0,
            projected=0,
            missingTrack=1,
            missingView=0,
            playable=0,
            selected=0,
            selectedProjections=0,
            estimatedEyes=0,
            renderedTimingOnly=0,
        )
        empty = dict(frames=0, clips=[], pointNumbers=[], coverage=coverage, review=[missing])
        verify_plan(empty, data, opts, inspect=True)
        with self.assertRaisesRegex(ValueError, "No clip"):
            verify_plan(empty, data, opts)
        for row in (
            dict(missing, tMs=14801),
            dict(missing, retained=True),
            dict(missing, shot=2),
            dict(missing, reason="noView"),
            dict(missing, reason="other"),
            dict(missing, reason="filter"),
            dict(missing, source="irrelevant"),
        ):
            with self.assertRaisesRegex(ValueError, "[Cc]overage"):
                verify_plan(dict(empty, review=[row]), data, opts, inspect=True)
        for rows in ([], [missing, missing]):
            with self.assertRaisesRegex(ValueError, "[Cc]overage"):
                verify_plan(dict(empty, review=rows), data, opts, inspect=True)
        gap = dict(point=2, shot=None, tMs=None, reason="gap", retained=False)
        empty.update(coverage=dict(coverage, contacts=0, missingTrack=0), review=[gap])
        opts.update(first=2, last=2)
        verify_plan(empty, data, opts, inspect=True)
        with self.assertRaisesRegex(ValueError, "coverage gap"):
            verify_plan(dict(empty, review=[dict(gap, tMs=4800)]), data, opts, inspect=True)

    def test_inspection_keeps_real_contact_indices_and_rejects_forged_retention(self):
        data = json.loads(self.body)
        opts = dict(options(self.args, 4), layout="comparison", cut="full", retainTiming=True)
        clips = [
            dict(point=1, fromMs=0, toMs=4800, firstFrame=0, frames=144),
            dict(point=3, fromMs=9600, toMs=14400, firstFrame=144, frames=144),
            dict(point=4, fromMs=14400, toMs=19200, firstFrame=288, frames=144, timing=True),
        ]
        coverage = dict(
            contacts=7,
            tracks=6,
            projected=0,
            missingTrack=1,
            missingView=0,
            playable=6,
            selected=6,
            selectedProjections=0,
            estimatedEyes=0,
            renderedTimingOnly=1,
            timingClips=1,
        )
        gap = dict(point=2, shot=None, tMs=None, reason="gap", retained=False)
        timed = dict(point=4, shot=1, tMs=14800, reason="noFlight", retained=True)
        plan = dict(frames=432, clips=clips, pointNumbers=[1, 3, 4], coverage=coverage, review=[gap, timed])
        verify_plan(plan, data, opts)
        for rows in ([timed], [timed, gap], [gap, dict(timed, retained=False)]):
            with self.assertRaisesRegex(ValueError, "[Cc]overage"):
                verify_plan(dict(plan, review=rows), data, opts)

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

    def test_audio_passthrough_requires_an_exact_continuous_editor_movie(self):
        editor = dict(
            durationMs=9400, frameClock=dict(fps=[30, 1], frames=282),
            clips=[
                dict(inMs=0, outMs=4691, inFrame=0, outFrame=141),
                dict(inMs=4692, outMs=9400, inFrame=141, outFrame=282),
            ],
        )
        full = dict(
            frames=282, fps=30, options=dict(speed=1),
            clips=[dict(editFrames=[0, 141]), dict(editFrames=[141, 282])],
        )
        self.assertTrue(complete_edit(editor, full))
        self.assertTrue(complete_edit(editor, dict(full, frames=564, fps=60)))
        for change in (dict(frames=281), dict(options=dict(speed=.5)), dict(clips=full["clips"][:1])):
            self.assertFalse(complete_edit(editor, dict(full, **change)))
        self.assertFalse(complete_edit(dict(editor, frameClock=None), full))
        self.assertFalse(complete_edit(dict(editor, durationMs=9405), full))
        for change in (dict(inFrame=142), dict(inMs=4694)):
            clips = [editor["clips"][0], dict(editor["clips"][1], **change)]
            self.assertFalse(complete_edit(dict(editor, clips=clips), full))
        self.args.audio = True
        self.args.cut = "editor"
        self.args.cues = self.root / "cues.json"
        self.args.recording = self.root / "old.mp4"
        self.args.recording.write_bytes(b"changed")
        self.args.cues.write_text(json.dumps(dict(editor=dict(editor, sha256="b" * 64))))
        receipt = dict(full, verifiedEdit=True, cuesSha256=sha(self.args.cues.read_bytes()), editorSha256="b"*64)
        with self.assertRaisesRegex(ValueError, "Editor MP4 changed"):
            approved_audio(self.args, receipt)
        self.args.cues.write_text("{}")
        with self.assertRaisesRegex(ValueError, "Editor cues changed"):
            approved_audio(self.args, receipt)
        self.assertIsNone(approved_audio(self.args, dict(receipt, verifiedEdit=False)))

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
