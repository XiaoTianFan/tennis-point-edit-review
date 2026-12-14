"""Synthetic prompts. No person, game outcome or production media is required."""

import copy
import hashlib
import json
import random
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from tools.test_coach import derive, example, validate
import coach_anticipation as drill
from local_pages import WEB, page_template


def trial(index, count=4):
    project, record = example(index, count)
    data = {"record": record, "stale": False, "derived": derive(record, validate(record, project))}
    m = drill.session(project, data)
    m["assets"]["source"].update(
        sourceIdentity={"sha256": hashlib.sha256(str(index).encode()).hexdigest()},
        sourceMapping={"originSeconds": "0"},
    )
    return m


def prompts(*shots, session=1):
    return [{"session": session, "shot": shot} for shot in shots]


def plan(targets, refs, picks, mode="heldOut", task="depth", stages=None, length=1):
    return drill._plan(
        targets, refs, mode, task, stages or ["before", "release"], length, picks, random.Random(120)
    )


class Landing(unittest.TestCase):
    def test_only_stable_reviewed_in_play_with_bound(self):
        stroke = trial(0)["rows"][1]

        def classify(**kwargs):
            return drill.classify({**stroke, **kwargs}, False, "depth")

        self.assertEqual(classify(), ("deep", None))
        self.assertEqual(classify(bounce=[0, 9.14], bounceShift=[0, 0]), ("deep", None))
        self.assertEqual(classify(bounce=[0, 8.99], bounceShift=[0, 0.1]), ("other", None))
        self.assertEqual(classify(bounce=[0, 9.2], bounceShift=[0, 0.1]), (None, "boundary"))
        for update, why in [
            ({"bounce": None}, "placement"),
            ({"placement": "conflict"}, "placement"),
            ({"bounceShift": None}, "sensitivity"),
            ({"result": "let"}, "result"),
            ({"netTouch": "possibleCord"}, "net"),
            ({"netTouch": "cord"}, "net"),
            ({"confidence": "low"}, "confidence"),
            ({"result": "error"}, "result"),
        ]:
            self.assertEqual(classify(**update), (None, why))

    def test_court_thirds_have_player_and_screen_coordinates(self):
        row = trial(0)["rows"][0]

        def label(x, task="lane", pairs=False, dx=0.01):
            return drill.classify(dict(row, bounce=[x, 5.4], bounceShift=[dx, 0.02]), pairs, task)[0]

        self.assertEqual(label(1.7), "right")
        self.assertEqual(label(1.7, pairs=True), "centre")
        self.assertEqual(label(-2), "left")
        self.assertIsNone(label(1.37, dx=0.1))
        self.assertEqual([label(n, "serve", True) for n in (-3.4, -2.5, 1.2)], ["wide", "middle", "T"])
        self.assertIsNone(label(-2.75, "serve", False, 0.1))
        self.assertEqual(drill.screen("left", "far", "lane"), "right")
        self.assertEqual(drill.screen("right", "near", "lane"), "right")
        self.assertEqual(drill.screen("T", "far", "serve"), "T")
        self.assertIsNone(drill.screen(None, "far", "lane"))


class Protocol(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.test, cls.ref = trial(2), trial(0)

    def setUp(self):
        self.later, self.earlier = copy.deepcopy((self.test, self.ref))
        self.selection = prompts("P001-2", "P002-2", "P003-2")

    def test_one_balanced_cut_per_point_and_unusable_outcome_not_screened(self):
        def pick():
            return plan([self.later], [self.earlier], self.selection)

        original = pick()
        self.assertEqual(len(original), 3)
        self.assertEqual({x[-1] for x in original}, {"before", "release"})
        self.later["rows"][1].update(placement="conflict", result="unknown", won=False)
        second = pick()
        self.assertEqual(
            [(x[1]["id"], x[-1], x[3]) for x in original], [(x[1]["id"], x[-1], x[3]) for x in second]
        )
        self.assertEqual(len(second), 3)
        self.selection += prompts("P001-3")
        with self.assertRaisesRegex(ValueError, "one prompt"):
            pick()

    def test_unseen_date_clip_and_identity_gates(self):
        def pick():
            plan([self.later], [self.earlier], self.selection)

        for field, value, reason in [
            ("matchId", "practice-2", "each match once"),
            ("date", "2026-01-15", "predate"),
            ("scope", "sample", "dated"),
            ("date", None, "dated"),
        ]:
            with (
                patch.dict(self.earlier["record"], {field: value}),
                self.assertRaisesRegex(ValueError, reason),
            ):
                pick()
        with self.assertRaisesRegex(ValueError, "dated"):
            plan([self.later], [], self.selection)
        with (
            patch.dict(self.later["assets"], self.earlier["assets"]),
            self.assertRaisesRegex(ValueError, "original"),
        ):
            pick()
        same = copy.deepcopy(self.later)
        same["record"]["matchId"] = "another"
        for r in same["rows"]:
            r["match"] = "another"
        with self.assertRaisesRegex(ValueError, "overlapping"):
            plan(
                [self.later, same],
                [],
                prompts("P001-2") + prompts("P001-3", session=2),
                "familiar",
                stages=["before"],
                length=0.5,
            )
        with (
            patch.dict(self.later["assets"]["source"], {"sourceIdentity": {}}),
            self.assertRaisesRegex(ValueError, "original"),
        ):
            pick()

    def test_only_matching_earlier_serve_side_attempt_and_type(self):
        q = self.later["rows"][1]

        def history():
            return drill._historical([self.earlier], self.later, q, "depth")

        self.assertEqual(
            history(),
            {
                "n": 2,
                "rows": 2,
                "matches": 1,
                "reason": "tie",
                "counts": {"other": 1, "deep": 1},
                "label": None,
            },
        )
        with patch.dict(self.later["shots"]["P001-1"], {"side": "unknown"}):
            self.assertEqual(history()["reason"], "context")
        with patch.dict(self.later["shots"]["P001-1"], {"attempt": 2}):
            self.assertEqual(history()["n"], 0)
        for change in (
            {"opponent": None},
            {"profile": "someone"},
            {"surface": "clay"},
            {"phase": "unknown"},
            {"replyTo": None},
        ):
            with patch.dict(q, change), self.assertRaisesRegex(ValueError, "earlier evidence"):
                plan([self.later], [self.earlier], self.selection)
        self.earlier["rows"][1]["netTouch"] = "possibleCord"
        self.assertEqual(history()["n"], 1)
        self.assertEqual(history()["label"], "other")
        self.assertEqual(history()["rows"], 2)

    def test_later_cut_must_not_leak_an_event_even_when_assigned_earlier(self):
        q = self.later["rows"][1]
        shot = self.later["shots"]["P001-2"]

        def pick():
            return plan([self.later], [self.earlier], self.selection)

        for target, fields, reason in [
            (q, {"contactErrorSeconds": None}, "clock"),
            (q, {"contactErrorSeconds": 0.099}, "uncertainty"),
            (shot, {"bounce": [1.595, 3, 7]}, "possible landing"),
            (self.later["clips"][0], {"inFrame": 9}, "crosses a cut"),
            (self.later["views"]["source"], {"stop": 1.55}, "complete lead"),
            (self.later["shots"]["P001-3"], {"replyTo": None, "t": 1.6}, "another strike"),
        ]:
            with patch.dict(target, fields), self.assertRaisesRegex(ValueError, reason):
                pick()
        with self.assertRaisesRegex(ValueError, "supported flight"):
            plan([self.later], [self.earlier], self.selection, stages=["net"])
        with self.assertRaisesRegex(ValueError, "serve targets"):
            plan([self.later], [self.earlier], self.selection, task="serve")

    def test_masks_real_boundaries_and_no_overwrite(self):
        frame = np.full((40, 80, 3), 255, np.uint8)
        masks = {"1": [[0.25, 0.25, 0.25, 0.5]]}
        boxes = drill._masks({"masks": masks}, 1)
        drill._mask(frame, boxes["1"])
        self.assertTrue((frame[10:30, 20:40] == 0).all())
        self.assertEqual(np.count_nonzero(~frame), 20 * 20 * 3)
        for bad in [{"2": []}, {"1": [[0.8, 0.1, 0.21, 0.1]]}, {"1": [[True, 0, 1, 0.5]]}]:
            with self.assertRaises(ValueError):
                drill._masks({"masks": bad}, 1)
        with tempfile.TemporaryDirectory() as work:
            with self.assertRaisesRegex(ValueError, "new directory"):
                drill.build(["test"], [], {}, Path(work))
            with (
                patch.object(drill, "_build", side_effect=ValueError("need review")),
                self.assertRaises(ValueError),
            ):
                drill.build(["test"], [], {}, Path(work) / "new")
            self.assertEqual(list(Path(work).iterdir()), [])


class Responses(unittest.TestCase):
    def setUp(self):
        self.key = {
            "schema": drill.VERSION,
            "batch": "fake",
            "task": "depth",
            "mode": "familiar",
            "plan": {"language": "en"},
            "choices": list(drill.LABELS["depth"]),
            "actions": list(drill.ACTIONS),
            "items": {
                token: {"truth": truth, "baseline": base, "stage": stage}
                for token, truth, base, stage in [
                    ("q1", "deep", "deep", "before"),
                    ("q2", "other", "other", "before"),
                    ("q3", "other", None, "release"),
                    ("q4", None, "deep", "release"),
                    ("q5", "deep", "other", "net"),
                    ("q6", "deep", "other", "net"),
                ]
            },
        }
        self.a = {
            "schema": drill.VERSION,
            "batch": "fake",
            "reader": "First",
            "kind": "coach",
            "entries": {
                "q1": {"guess": "deep", "action": "step", "confidence": 0.7, "replays": 0},
                "q2": {"guess": "deep", "action": "wait", "confidence": 0.8, "replays": 2},
                "q3": {"guess": "other", "action": "advance", "confidence": None, "replays": 0},
                "q4": {"guess": "deep", "action": "advance", "confidence": 1, "replays": 1},
                "q5": {"guess": "?", "action": "advance", "confidence": None},
                "q6": {"guess": "deep", "action": "advance", "confidence": 0.9, "replays": 0},
            },
        }
        self.b = copy.deepcopy(self.a)
        self.b.update(reader="Second", kind="player")
        self.b["entries"]["q2"]["guess"] = "other"
        self.b["entries"]["q6"].update(guess="?", confidence=None)

    def test_correctness_and_action_keep_different_denominators(self):
        report = drill.grade(self.key, [self.a, self.b])
        first = report["readers"][0]
        counts = first["all"]
        self.assertEqual(
            counts["score"],
            {"correct": 3, "attempted": 4, "graded": 5, "total": 6, "unknown": 1, "withheld": 1},
        )
        self.assertEqual(
            counts["matched"],
            {"matched": 3, "agree": 1, "firstOnly": 1, "secondOnly": 1, "both": 1, "neither": 0},
        )
        self.assertEqual(counts["reference"]["attempted"], 4)
        self.assertEqual(counts["advanceAgainstDeep"], 2)
        self.assertEqual(counts["actions"]["advance"], {"other": 1, "?": 1, "deep": 2})
        self.assertEqual(counts["repeatViews"], 2)
        self.assertEqual(counts["replayKnown"], 5)
        self.assertEqual(counts["singleView"]["correct"], 3)
        self.assertEqual(counts["confidenceN"], 3)
        self.assertEqual(counts["confidenceCorrect"], 2)
        self.assertAlmostEqual(counts["confidenceBrier"], (0.3**2 + 0.8**2 + 0.1**2) / 3)
        self.assertAlmostEqual(counts["confidenceMean"], 0.8)
        self.assertEqual(first["stages"]["before"]["score"]["correct"], 1)
        self.assertEqual(first["stages"]["release"]["reference"]["attempted"], 0)
        self.assertIsNone(first["stages"]["release"]["confidenceBrier"])
        self.assertEqual(
            report["pairs"],
            [
                {
                    "matched": 3,
                    "first": "Second",
                    "second": "First",
                    "agree": 2,
                    "firstOnly": 1,
                    "secondOnly": 0,
                    "both": 2,
                    "neither": 0,
                }
            ],
        )

    def test_invalid_answers_are_loud_and_private_text_cannot_replace_code(self):
        for fields in (
            {"confidence": 2},
            {"action": "guess"},
            {"guess": "left"},
            {"cue": " "},
            {"replays": -1},
            {"guess": "?"},
            {"guess": "constructor"},
            {"truth": "deep"},
        ):
            with patch.dict(self.a["entries"]["q1"], fields), self.assertRaises(ValueError):
                drill.grade(self.key, [self.a])
        for fields in ({"kind": "other"}, {"batch": "wrong"}, {"reader": " "}, {"entries": {}}):
            with patch.dict(self.a, fields), self.assertRaises(ValueError):
                drill.grade(self.key, [self.a])
        with self.assertRaisesRegex(ValueError, "aliases"):
            drill.grade(self.key, [self.a, dict(self.b, reader=" First ")])
        self.a.update(reader="</script><iframe>__COURT__")
        data = drill.grade(self.key, [self.a])
        page = drill._document("anticipate-results.html", data)
        self.assertNotIn("<iframe>", page)
        self.assertIn("__COURT__", page)
        with self.assertRaisesRegex(ValueError, "Repeated"):
            json.loads('{"x":2,"\\u0078":3}', object_pairs_hook=drill._unique)

    def test_standalone_pages_share_editor_styles(self):
        tokens = (WEB / "court.css").read_text()
        self.assertIn("--bg:#111517", tokens)
        self.assertIn("--lime:#d7ef64", tokens)
        for name in (
            "coach-offline.html",
            "practice.html",
            "anticipate.html",
            "anticipate-results.html",
        ):
            page = page_template(name)
            self.assertIn(tokens, page)
            self.assertNotRegex(page, r"__(?:COURT|SHEET|STYLE)__")
            self.assertNotRegex(page, r"border-radius:\s*[1-9]")
        self.assertIn('href="/court.css"', (WEB / "index.html").read_text())
        self.assertNotIn("gradeDrill", drill._document("anticipate.html", {}))
