"""Source-bound edits, tennis notation, verified SDR and never-overwrite delivery."""

import copy
import errno
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools.test_local_editor import sample, bind_fixture
from tools.test_coach_exchange import simple
from coach_record import binding, blank, save
from delivery import publish_movie, tone_map, verify_sdr, verify_movie
from local_media import export_video, prepare_media, run
from local_model import Conflict, Store, write
from play_cut import apply, plan, prepare
from score_cards import build_cards, check_cards, score_values, verify_graphics
from source_binding import verify_original


class Fixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.p = sample(self.root)
        self.p.update(projectId="courtside-test", outputLanguage="en", approval={"ledgerRevision": "v1"})
        self.p["assets"][0].update(id="source", width=320, height=180)
        for c in self.p["clips"]:
            c["assetId"] = "source"


class Score(Fixture):
    def ledger(self, sequence="AB"):
        return dict(
            ledgerRevision="v1",
            config=dict(nextServer="A", mode="timed", advantage=True),
            points=[dict(pointId=f"P{i + 1:03}", winner=w) for i, w in enumerate(sequence)],
        )

    def test_normal_and_tiebreak_have_distinct_domains(self):
        for a, b in [("1", "15"), ("0", "2"), ("AD", "AD"), ("AD", "0"), ("3", "2"), (1, 2), ("30", "45")]:
            with self.assertRaises(ValueError):
                score_values(dict(pointsA=a, pointsB=b))
        score_values(dict(pointsA="AD", pointsB="40"))
        score_values(dict(pointsA="12", pointsB="13"), "tiebreak")
        with self.assertRaises(ValueError):
            score_values(dict(pointsA="AD", pointsB="40"), "tiebreak")
        ledger = self.ledger()
        ledger["config"]["mode"] = "tiebreak"
        out = build_cards(self.p, ledger)
        self.assertEqual(out["overlays"][1]["props"]["pointsA"], "1")
        self.assertEqual(out["overlays"][1]["scoreMode"], "tiebreak")
        self.assertEqual(check_cards(out), 2)

    def test_advantage_deuce_and_preserve_design(self):
        p = self.p
        p["clips"].extend([dict(p["clips"][0], id=f"c{i}", pointId=f"P{i:03}") for i in range(3, 11)])
        p["overlays"] = [
            dict(
                id="design",
                clipId="first",
                component="scoreboard",
                startFrame=1,
                endFrame=20,
                props=dict(font="Noto Sans", accent="#FFA300", pointsA="1", pointsB="15"),
            )
        ]
        ledger = self.ledger("ABABABABAA")
        old = copy.deepcopy(p)
        out = build_cards(p, ledger)
        self.assertEqual(p, old)
        self.assertEqual(
            [out["overlays"][i]["props"]["pointsA"] for i in (6, 7, 8, 9)], ["40", "AD", "40", "AD"]
        )
        self.assertEqual([o["props"]["font"] for o in out["overlays"]], ["Noto Sans"] * 10)
        self.assertEqual(out["overlays"][0]["props"]["accent"], "#FFA300")
        self.assertEqual(out["overlays"][0]["startFrame"], 1)
        self.assertEqual(out["overlays"][1]["props"]["pointsA"], "15")
        out["overlays"][1]["props"]["pointsA"] = "40"
        with self.assertRaisesRegex(ValueError, "disagrees"):
            check_cards(out)

    def test_review_must_agree_and_graphics_must_match(self):
        p = self.p
        ledger = self.ledger()
        with self.assertRaisesRegex(ValueError, "revision"):
            build_cards(p, dict(ledger, ledgerRevision="old"))
        p["answers"]["P001"] = dict(scoringPlayerId="B", deadBallType="winner", reviewConfirmed=True)
        with self.assertRaisesRegex(ValueError, "conflicts"):
            build_cards(p, ledger)
        ledger["points"][0]["winner"] = "B"
        out = build_cards(p, ledger)
        out["answers"]["P001"]["scoringPlayerId"] = "A"
        with self.assertRaisesRegex(ValueError, "Review changed"):
            check_cards(out)
        with self.assertRaisesRegex(ValueError, "audited"):
            verify_graphics(out)
        with self.assertRaisesRegex(ValueError, "style"):
            build_cards(p, dict(ledger, style={"pointsB": "15"}))


class PlayCut(Fixture):
    def setUp(self):
        super().setUp()
        self.p["clips"] = [
            dict(id="a", inFrame=0, outFrame=15, pointId="P001", assetId="source"),
            dict(id="b", inFrame=15, outFrame=90, pointId="P001", assetId="source"),
            dict(id="h", kind="hold", inFrame=88, durationFrames=30, assetId="source"),
            dict(id="c", inFrame=90, outFrame=120, pointId="P002", assetId="source"),
        ]
        self.p["overlays"] = [
            dict(id="f", clipId="a", component="serveLabel", startFrame=0, endFrame=15),
            dict(id="l", clipId="b", component="serveLabel", startFrame=0, endFrame=9),
            dict(id="b", clipId="b", component="serveLabel", startFrame=42, endFrame=63),
            dict(id="s", clipId="b", component="serveSpeed", anchor="source", startFrame=61, endFrame=80),
        ]
        self.r = blank(self.p)
        timing = dict(clock="source", clockEvidence="Synthetic impact clock")
        self.r["shots"] = [
            simple("P001", "let", 0.2, result="let", **timing),
            simple("P001", "fault", 0.8, result="fault", **timing),
            simple("P001", "second", 2, attempt=2, result="fault", **timing),
        ]
        self.selected = set("abhc")

    def test_distinct_master_and_output_clocks_with_hold(self):
        initial = copy.deepcopy([self.p, self.r])
        cuts = plan(self.p, self.r, self.selected, 300, 600)
        self.assertEqual(cuts["omittedAttempts"], ["let", "fault"])
        self.assertEqual(cuts["keptUnchanged"], ["P002"])
        self.assertEqual(cuts["windows"], {"a": None, "b": [51, 90]})
        view, ranges, frames, total = apply(self.p, self.selected, cuts)
        self.assertEqual((frames, total), (99, 150))
        self.assertEqual([c["id"] for c in view["clips"]], ["b", "h", "c"])
        self.assertEqual([(o["id"], o["startFrame"]) for o in view["overlays"]], [("b", 6), ("s", 61)])
        self.assertEqual([r["masterStartFrame"] for r in ranges], [51, 90, 120])
        self.assertEqual([r["exportStartFrame"] for r in ranges], [0, 39, 69])
        self.assertEqual([self.p, self.r], initial)

    def test_point_end_trim_protects_retained_reaction_and_second_fault(self):
        endpoint = dict(
            binding={"originSeconds": "10"}, retainThroughSeconds="12.75", endWindowSeconds=["12.1", "12.2"]
        )
        c = plan(self.p, self.r, self.selected, 300, 100, {"b": endpoint})
        self.assertEqual(c["windows"]["b"], [51, 83])
        self.assertEqual(plan(self.p, self.r, self.selected, 300, 0)["windows"]["b"], [51, 90])
        self.r["shots"][-1]["result"] = "let"
        with self.assertRaisesRegex(ValueError, "No complete"):
            plan(self.p, self.r, self.selected, 300, 0)

    def test_preparation_only_for_linked_live_serve_with_unknown_number(self):
        hits = self.r["shots"]
        timing = dict(clock="source", clockEvidence="Source impact")
        hits[:] = [
            simple("P001", "hit", 1, attempt=None, **timing),
            dict(
                simple("P001", "return", 1.6, who="B", attempt=None, **timing),
                stroke="backhand",
                phase="return",
                replyTo="hit",
            ),
        ]
        result = plan(self.p, self.r, self.selected, 100, 100, {"c": {"unused": True}})
        self.assertEqual(result["windows"], {"a": None, "b": [27, 90]})
        self.assertEqual(result["verifiedTails"], 0)
        self.assertEqual(result["omittedAttempts"], [])
        self.assertEqual(result["unnumberedServes"], ["hit"])
        self.assertIsNone(hits[0]["attempt"])
        for changes in [dict(replyTo=None), dict(confidence="low"), dict(status="candidate")]:
            with self.assertRaises(ValueError):
                plan(
                    self.p, dict(self.r, shots=[hits[0], dict(hits[1], **changes)]), self.selected, 100, 100
                )

    def test_veto_ambiguous_partial_and_stale_evidence(self):
        for field, value in [
            ("status", "candidate"),
            ("confidence", "low"),
            ("attempt", 1),
            ("clockEvidence", ""),
        ]:
            r = copy.deepcopy(self.r)
            r["shots"][-1][field] = value
            with self.assertRaises(ValueError):
                plan(self.p, r, self.selected, 300, 0)
        with self.assertRaisesRegex(ValueError, "No complete"):
            plan(self.p, self.r, {"b"}, 300, 0)
        with self.assertRaises(ValueError):
            plan(self.p, self.r, self.selected, -1, 0)
        self.p["clips"][0]["inFrame"] += 1
        with self.assertRaises(Conflict):
            plan(self.p, self.r, self.selected, 300, 0)

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg required")
    def test_real_delivery_matches_plan_and_never_mutates_master(self):
        p = self.p
        run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=s=320x180:r=30",
                "-frames:v",
                "120",
                "-c:v",
                "libx264",
                p["assets"][0]["path"],
            ]
        )
        bind_fixture(p)
        p["overlays"] = []
        store = Store(self.root)
        write(store.path, p)
        self.r["binding"] = binding(p)
        save(store, self.r, 0)
        opt = dict(cut="play", leadMs=300, tailMs=600, clipIds=list("abhc"))
        cuts = prepare(store, p, opt)
        result = export_video(p, self.root / "export", options=opt, projection=cuts, user_requested=True)
        self.assertEqual(result["playCut"]["frames"], result["frames"])
        self.assertEqual(result["frames"], 99)
        self.assertTrue(result["verifiedDecode"])
        self.assertEqual(store.get(), p)
        self.assertEqual(result["bytes"], Path(result["path"]).stat().st_size)
        self.assertEqual(json.loads((self.root / "export/project-snapshot.json").read_text()), p)


class Color(Fixture):
    def test_ambiguous_wide_gamut_and_noncompatible_dovi(self):
        for bad in [
            dict(color_transfer="smpte2084"),
            dict(color_space="bt2020nc"),
            dict(side_data_list=[{"dv_profile": 5, "dv_bl_signal_compatibility_id": 0}]),
        ]:
            with self.assertRaises(ValueError):
                tone_map(bad)
        self.assertIsNone(tone_map({"color_space": "bt709"}))

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg required")
    def test_both_hdr_transfers_get_matching_original_and_proxy_conversion(self):
        if "zscale" not in run(["ffmpeg", "-hide_banner", "-filters"]):
            self.skipTest("zscale required")
        for trc in ("smpte2084", "arib-std-b67"):
            src = self.root / (trc + ".mp4")
            run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=s=320x180:r=30",
                    "-frames:v",
                    "36",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p10le",
                    "-vf",
                    "setparams=range=limited:color_trc="
                    + trc
                    + ":color_primaries=bt2020:colorspace=bt2020nc",
                    "-x264-params",
                    "colorprim=bt2020:transfer=" + trc + ":colormatrix=bt2020nc",
                    "-threads",
                    "1",
                    src,
                ]
            )
            asset = prepare_media(src, self.root / (trc + "-proxy.mp4"))
            asset["id"] = "source"
            self.p.update(assets=[asset], clips=[dict(id="cut", inFrame=0, outFrame=36, assetId="source")])
            self.assertEqual(asset["colorTransform"]["transfer"], trc)
            with self.assertRaisesRegex(ValueError, "transform"):
                verify_original(dict(asset, colorTransform=None))
            result = export_video(self.p, self.root / trc, user_requested=True)
            verify_sdr(result["probe"]["streams"][0])
            self.assertEqual(result["colorTransforms"]["source"], asset["colorTransform"])
            self.assertEqual(result["frames"], 36)

            def luma(path):
                return subprocess.check_output(
                    [
                        "ffmpeg",
                        "-v",
                        "error",
                        "-i",
                        str(path),
                        "-frames:v",
                        "1",
                        "-pix_fmt",
                        "gray",
                        "-f",
                        "rawvideo",
                        "pipe:1",
                    ]
                )

            original, proxy, final = [luma(x) for x in (src, asset["path"], result["path"])]
            diff = lambda x, y: sum(abs(a - b) for a, b in zip(x, y)) / len(x)
            self.assertLess(diff(proxy, final), 5)
            self.assertGreater(diff(original, final), 10)
            with self.assertRaisesRegex(ValueError, "frame count"):
                verify_movie(result["path"], frames=35, fps=30, width=320, height=180, audio=True)

    def test_cross_volume_interruption_keeps_only_the_diagnostics(self):
        source = self.root / "complete"
        target = self.root / "final"
        source.write_bytes(b"video")
        with patch("os.link", side_effect=OSError(errno.EXDEV, "other volume")):
            with patch("shutil.copyfileobj", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    publish_movie(source, target)
            self.assertFalse(target.exists())
            publish_movie(source, target)
            self.assertEqual(target.read_bytes(), source.read_bytes())
            with self.assertRaises(FileExistsError):
                publish_movie(source, target)
        self.assertTrue(source.exists())
