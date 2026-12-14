"""Try to leak the future, artificial IDs and notes into observation rows."""

import json
import math
import subprocess
import sys
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

sys.path.insert(
    0,
    str(
        Path(__file__).resolve().parents[1] / "skills/tennis-point-edit-review/scripts"
    ),
)
import coach
import coach_inputs as study

from tools.test_coach import binding, build, example
from tools.test_coach_doubles import sample
from tools.test_coach_steps import attach, mark, start


def dataset(p, r, gap=0.12, origin="0"):
    data = {"stale": False, "record": r}
    p["assets"][0]["sourceMapping"] = {"originSeconds": origin}
    r["binding"] = binding(p)
    return study.compile_rows(p, data, gap, lambda _: None)


class Prefix(unittest.TestCase):
    def test_two_predecessors_and_proof_for_every_event(self):
        p, r = example()
        s = attach(r, marks=[mark(0.8), mark(1.30), mark(1.38)])
        s["responseMove"] = start()
        q, key, chart, points, audit = dataset(p, r, origin="101/4")
        self.assertEqual(len(points), 2)
        self.assertEqual([len(v["prior"]) for v in q], [0, 1, 2] * 2)
        self.assertEqual(audit["priorContacts"], {"0": 2, "1": 2, "2": 2})
        self.assertAlmostEqual(chart[0]["sourceSeconds"], 25.65)
        self.assertIn("responseMove", chart[0])
        self.assertEqual(chart[0]["observed"]["feet"], s["feet"])
        self.assertEqual(
            {v["event"] for v in q[1]["prior"][0]}, {"hit", "support", "ball", "bounce"}
        )
        self.assertEqual([z["shotId"] for z in key[2]["prior"]], ["P001-1", "P001-2"])
        allowed = {"ageMs", "errorMs", "event", "player", "image", "courtBoundsM"}
        for n, (item, answer) in enumerate(zip(q, key, strict=True), 1):
            self.assertEqual(set(item), {"prior"})
            self.assertEqual(answer["line"], n)
            self.assertAlmostEqual(
                answer["contactEarliest"] - answer["sourceCutoff"], 0.12
            )
            for marks, proof in zip(item["prior"], answer["prior"], strict=True):
                self.assertEqual(marks[0]["event"], "hit")
                self.assertNotIn("courtBoundsM", marks[0])
                for a, b in zip(marks, proof["events"], strict=True):
                    self.assertLessEqual(a.keys(), allowed)
                    self.assertGreater(a["ageMs"], a["errorMs"])
                    self.assertLess(
                        b["sourceSeconds"] + b["errorSeconds"], answer["sourceCutoff"]
                    )
                    self.assertGreaterEqual(
                        b["sourceSeconds"] - b["errorSeconds"], answer["sourceStart"]
                    )
                    self.assertIn(a.get("player"), (None, "near", "far"))
                    self.assertEqual(a["event"], b["event"])
                    self.assertAlmostEqual(
                        (answer["sourceCutoff"] - b["sourceSeconds"]) * 1000,
                        a["ageMs"],
                        delta=1.00001,
                    )
        # Withhold the two steps straddling or after this cutoff.
        self.assertEqual(sum(k["event"] == "support" for k in q[1]["prior"][0]), 3)
        self.assertEqual(sum(k["event"] == "support" for k in q[2]["prior"][0]), 5)
        self.assertTrue(any("courtBoundsM" in k for k in q[1]["prior"][0]))
        self.assertNotIn("player-sky", json.dumps([q, key, chart]))
        self.assertNotIn("Visible drive", json.dumps([q, key, chart]))
        self.assertNotIn("synthetic.mp4", json.dumps([q, key, chart]))

    def test_mutate_current_and_later_and_prior_labels(self):
        p, r = example()
        q, key, *_ = dataset(p, r)
        previous, current, final = r["shots"][:3]
        current.update(
            stroke="backhand",
            form="drop",
            spin="slice",
            contactPx=[33, 33],
            feet=[12, 19],
            opponent=[14, 80],
            evidence="secret",
            pressure="defending",
        )
        current["track"][0][1] = 4
        final.update(
            stroke="overhead", form="smash", pressure="attacking", confidence="low"
        )
        final.pop("bounce")
        final.pop("track")
        previous.update(
            spin="slice",
            spinBasis="tentative",
            note="secret",
            confidence="low",
            pressure="attacking",
            responseMove=start(t=1.39),
            movementEvidence="private",
        )
        previous["afterBounce"][-1][1:] = [39, 39]
        self.assertGreater(previous["afterBounce"][-1][0], key[1]["sourceCutoff"])
        changed, answer, *_ = dataset(p, r)
        self.assertNotEqual(key[1]["targets"], answer[1]["targets"])
        self.assertEqual(q[1], changed[1])
        self.assertNotEqual(q[2], changed[2])
        self.assertNotIn("private", json.dumps(changed))
        self.assertNotIn("secret", json.dumps(changed))

    def test_overlap_gaps_and_missing_clocks_break_links(self):
        p, r = example()
        r["shots"][1]["timingError"] = 0.25
        rows, key, chart, _, audit = dataset(p, r, gap=0.55)
        self.assertEqual(len(rows), 3)
        self.assertNotIn("P001-2", [k["shotId"] for k in key])
        self.assertEqual(chart[1]["preImpactExcluded"], "wideContactWindow")
        self.assertEqual(audit["skipped"]["edge"], 2)
        del r["shots"][1]["clock"]
        rows, key, chart, _, audit = dataset(p, r)
        self.assertEqual(rows[1]["prior"], [])
        self.assertEqual(chart[1]["preImpactExcluded"], "clock")
        self.assertEqual(audit["skipped"], {"clock": 1})
        for gap in [0.119, 1.1, math.nan, True, "0.4", None]:
            with self.subTest(gap=gap), self.assertRaises(ValueError):
                dataset(p, r, gap)
        p, r = example()
        r["shots"][1].pop("replyTo")
        r["shots"][1]["gap"] = "Camera moved before the return."
        rows, _, _, _, _ = dataset(p, r)
        self.assertEqual([len(v["prior"]) for v in rows[:3]], [0, 0, 1])
        r["views"][0]["confirmed"] = False
        self.assertNotIn("courtBoundsM", json.dumps(dataset(p, r)[0]))
        p, r = example()
        r["shots"][0]["status"] = "candidate"
        rows, key, _, _, _ = dataset(p, r)
        self.assertEqual(rows[0]["prior"], [])
        self.assertEqual(key[0]["shotId"], "P001-2")

    def test_doubles_prior_does_not_name_receiver(self):
        p, d = sample()
        r = d["record"]
        attach(r, marks=[mark(0.63, player="B2")])
        inputs = dataset(p, r)[0]
        body = json.dumps(inputs)
        for phrase in ("A1", "A2", "B1", "B2", "private", "partner", "opponent"):
            self.assertNotIn(phrase, body)
        self.assertEqual(sum(k["event"] == "support" for k in inputs[1]["prior"][0]), 5)

    def test_cli_separate_files_and_no_partial_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = build(root / "app", count=1)
            target = root / "study"
            cmd = [sys.executable, coach.__file__, store.directory, "study", target]
            summary = json.loads(subprocess.check_output(cmd))
            self.assertEqual(summary["reviewed"], 3)
            self.assertEqual(
                {p.name for p in target.iterdir()}, {"inputs.jsonl", "private"}
            )
            private = target / "private"
            info = json.loads((private / "audit.json").read_text())
            self.assertEqual(info["grids"]["source"]["fps"], "30")
            for x, record in info["files"].items():
                path = (target if x == "inputs.jsonl" else private) / x
                self.assertEqual(
                    record["sha256"], sha256(path.read_bytes()).hexdigest()
                )
                self.assertEqual(record["rows"], len(path.read_text().splitlines()))
            for a, b in zip(
                (target / "inputs.jsonl").read_bytes().splitlines(True),
                (private / "key.jsonl").read_text().splitlines(),
                strict=True,
            ):
                self.assertEqual(sha256(a).hexdigest(), json.loads(b)["sha256"])
            with self.assertRaisesRegex(ValueError, "new study"):
                study.write_study(store, target, 0.12)
            before = set(root.iterdir())
            with (
                patch.object(study, "unchanged", side_effect=ValueError("Changed")),
                self.assertRaisesRegex(ValueError, "Changed"),
            ):
                study.write_study(store, root / "broken", 0.32)
            self.assertEqual(before, set(root.iterdir()))
            self.assertFalse((store.directory / ".write-lock").exists())
            source = Path(store.get()["assets"][0]["originalPath"])
            source.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "identity"):
                study.write_study(store, root / "broken", 0.32)
            self.assertFalse((root / "broken").exists())


class ProgressiveReel(unittest.TestCase):
    """Same observation prefix must render to identical pixels."""

    def test_past_unaffected_by_future_and_rewind(self):
        from copy import deepcopy

        import av
        import numpy as np
        from coach_reel import Progressive

        from demo.coach_demo import picture
        from tools.test_coach_steps import bundle

        p, r = example()
        shot = attach(r, marks=[mark(0.7)])
        shot["responseMove"] = start(t=0.73)
        d = bundle(p, r)
        first = Progressive(p, d, None)
        updated = deepcopy(d)
        record = updated["record"]
        record["pointNotes"] = {"P001": "Who wins? Do not show."}
        record["shots"][0].update(
            result="ace",
            spin="slice",
            serveSpeed={"kph": 199, "method": "radar"},
            form="drop",
            responseMove=start(t=0.73, toward="right"),
        )
        record["shots"][0]["bounce"][1:] = [50, 300]
        record["shots"][0]["track"] = [a for a in shot["track"] if a[0] < 0.80]
        record["shots"] = record["shots"][:1]
        key = shot["id"]
        updated["derived"][key]["bounce"] = [5.5, 10]
        updated["derived"][key]["flight"] = {"reason": "off"}
        updated["derived"]["P001-2"]["feet"] = [16.0, 25.0]
        changed = Progressive(dict(p, title="PRIVATE RESULT"), updated, None)
        video = av.VideoFrame.from_image(picture())

        def render(layout, index):
            frame = layout.frame(video, p["assets"][0], p["clips"][0], index / 30)
            return frame.to_ndarray(format="rgb24")

        # Omit future directions, totals, text, plot bounds and reply positions.
        for index in (0, 11, 12, 16, 20):
            np.testing.assert_array_equal(render(first, index), render(changed, index))
        # The action .73 falls in frame 21, and is visible from that frame.
        self.assertTrue(np.any(render(first, 21) != render(changed, 21)))
        original = render(first, 20)
        render(first, 33)
        render(first, 86)
        np.testing.assert_array_equal(render(first, 20), original)
        on_first = render(first, 20)[1001, 33].astype(float)
        on_second = render(first, 45)[1001, 33].astype(float)
        np.testing.assert_allclose(on_first, on_second, atol=3)
        self.assertGreater(on_first[2], on_first[0])
        self.assertEqual(
            first.ink(r["shots"][0]["player"]), first.ink(r["shots"][2]["player"])
        )

    def test_bounce_and_fit_start_on_landing_frame(self):
        from copy import deepcopy

        import av
        import numpy as np
        from coach_reel import Progressive

        from demo.coach_demo import picture, synthetic
        from tools.test_coach_steps import bundle

        p, r = synthetic(0, 1)
        data = bundle(p, r)
        other = deepcopy(data)
        shot = r["shots"][0]
        active = Progressive(p, data, None)
        self.assertIn("path", data["derived"][shot["id"]]["flight"])
        other["derived"][shot["id"]]["flight"] = {"reason": "off"}
        other["derived"][shot["id"]].pop("bounce", None)
        blank = Progressive(p, other, None)
        landing = math.floor(30 * shot["bounce"][0])
        video = av.VideoFrame.from_image(picture())

        def draw(l, index):
            frame = l.frame(video, p["assets"][0], p["clips"][0], index / 30)
            return frame.to_ndarray(format="rgb24")[:, 1480:]

        np.testing.assert_array_equal(
            draw(active, landing - 1), draw(blank, landing - 1)
        )
        self.assertGreater(
            np.abs(draw(active, landing).astype(float) - draw(blank, landing)).sum(),
            5000,
        )

    def test_doubles_and_graphic_suppression_leave_edit_untouched(self):
        from coach_reel import Progressive, reel

        p, d = sample()
        p["overlays"] = [{"image": "secret-final.png"}]
        with tempfile.TemporaryDirectory() as tmp:
            with patch("coach_reel.export_video", return_value={}) as movie:
                reel(p, d, p["clips"], Path(tmp), progressive=True)
            self.assertEqual(movie.call_args.args[0]["overlays"], [])
            self.assertEqual(len(p["overlays"]), 1)
            layout = movie.call_args.kwargs["compositor"]
            self.assertIsInstance(layout, Progressive)
            layout.update(
                p["clips"][0], d["record"]["shots"][:1], d["record"]["shots"][0], 15
            )
            self.assertEqual(layout.cache.size, (1920, 1080))
            self.assertTrue(
                json.loads((Path(tmp) / "presentation.json").read_text())["progressive"]
            )
