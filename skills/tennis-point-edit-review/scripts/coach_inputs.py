"""Private chart, independent pre-impact inputs and a separate answer and timing audit.

Eligibility follows the recorded contact and source clock, never the target
label or how much useful prior information there is. Not a live detector.
"""

import json
import math
import secrets
import tempfile
from collections import Counter, defaultdict
from fractions import Fraction
from hashlib import sha256
from pathlib import Path

from coach import facts, point_facts
from coach_anticipation import classify
from coach_record import (
    check,
    derive,
    event_error,
    event_map,
    keyed,
    load,
    number,
    validate,
)
from coach_zones import floor_box
from source_binding import unchanged, verify_original

VERSION = "courtside-study/v1"


def _observed(shot, err, view, bounds, source, scale, teams):
    first, cut, period = bounds
    start = shot["t"]
    marks = []
    log = []

    def add(
        kind, t, error, xy=None, pixel_error=None, floor=False, actor=None, side=None
    ):
        if not error or t - error < first or t + error >= cut - 1e-9:
            return
        # The input clock only runs backwards from the observation cutoff.
        # Round ages down and error outwards. Keep exact clocks in the key.
        entry = {
            "event": kind,
            "ageMs": math.floor(1000 * (cut - t)),
            "errorMs": math.ceil(1000 * error),
        }
        # Keep a positive separation even on the published millisecond scale.
        if entry["ageMs"] <= entry["errorMs"]:
            return
        if actor is not None:
            entry["player"] = actor
        if xy is not None:
            entry["image"] = [round(v / d, 6) for v, d in zip(xy, scale)]
            if floor and pixel_error:
                who = side or actor
                box = floor_box(event_map(view, t), xy, pixel_error)
                if box and (
                    (who == "near" and box[1][1] < 0)
                    or (who == "far" and box[1][0] > 0)
                ):
                    entry["courtBoundsM"] = [
                        [math.floor(a * 1000) / 1000, math.ceil(b * 1000) / 1000]
                        for a, b in box
                    ]
        marks.append(entry)
        log.append({"event": kind, "sourceSeconds": source(t), "errorSeconds": error})

    near = shot["end"]
    far = "far" if near == "near" else "near"

    def held_end(person):
        hitter = shot["player"]
        return near if teams.get(person, person) == teams.get(hitter, hitter) else far

    px = shot.get("pixelError")
    add("hit", start, err, shot.get("contactPx"), actor=near)
    for field, who in (("feet", near), ("opponent", far)):
        if shot.get(field):
            add("support", start, err, shot[field], px, True, who)
    # In doubles, the support locations are already in one camera frame.
    # No name, slot or indication of which partner will strike next.
    for person, xy in sorted(
        shot.get("positions", {}).items(), key=lambda pair: pair[1]
    ):
        add("support", start, err, xy, px, True, side=held_end(person))
    for mark in shot.get("footwork", []):
        if mark.get("timingError"):
            add(
                "support",
                mark["t"],
                max(mark["timingError"], period),
                mark["xy"],
                mark.get("pixelError"),
                True,
                side=held_end(mark["player"]),
            )
    for field in ("track", "afterBounce"):
        for t, x, y in shot.get(field, []):
            add("ball", t, err, (x, y))
    for field in ("bounce", "secondBounce"):
        if shot.get(field):
            t, x, y = shot[field]
            add(
                "bounce",
                t,
                err,
                (x, y),
                px,
                True,
                side=far if field == "bounce" else None,
            )
    order = sorted(range(len(log)), key=lambda i: log[i]["sourceSeconds"])
    events = [marks[i] for i in order]
    return events, {"shotId": shot["id"], "events": [log[i] for i in order]}


def _prefix(previous, view, bounds, source, scale, teams):
    """Allow only directly marked events fully observed inside this interval.

    Reproject floor observations independently. Even an earlier flight fit,
    a spin label or a judgment of a bounce in/out can use later evidence.
    """
    first, cut, period = bounds
    history = []
    proof = []
    for shot in previous:
        err = event_error(shot, period)
        if not err or shot["t"] - err < first or shot["t"] + err >= cut:
            break
        marks, audit = _observed(shot, err, view, bounds, source, scale, teams)
        if not marks:
            break
        history.append(marks)
        proof.append(audit)
    return {"prior": history[::-1]}, proof[::-1]


def cutoff(shot, view, clips, fps, gap):
    period = 1 / fps
    err = event_error(shot, period)
    if err is None:
        return None, "clock"
    if err > 0.10:
        return None, "wideContactWindow"
    t = shot["t"]
    cut = t - err - gap
    # Source may have multiple edited clips showing the same point. Use
    # their common interior if overlapping. Never cross a cut or viewpoint.
    covering = [c for c in clips if c["inFrame"] / fps <= t < c["outFrame"] / fps]
    if not covering:
        return None, "clip"
    first = max(view["start"], max(c["inFrame"] / fps for c in covering))
    last = min(view["stop"], min(c["outFrame"] / fps for c in covering))
    if cut < first + period or t + err >= last:
        return None, "edge"
    return (first, cut, period), None


def _lines(values):
    return "".join(
        json.dumps(
            row,
            allow_nan=False,
            separators=(",", ":"),
            sort_keys=True,
            ensure_ascii=False,
        )
        + "\n"
        for row in values
    ).encode("utf-8")


def _digest(body):
    return sha256(body).hexdigest()


def answers(row, doubles):
    labels = {}
    for task in ("lane", "depth", "serve"):
        if (task == "serve") != (row["phase"] == "serve"):
            continue
        label, why = classify(row, doubles, task)
        labels[task] = {"value": label, "reason": why}
    for field in ("phase", "stroke", "form", "spin", "result"):
        labels[field] = row.get(field, "unknown")
    return labels


def compile_rows(project, data, gap=0.12, shuffle=None):
    """Return one input per eligible contact, including empty histories. No media IO."""
    check(
        number(gap) and 0.12 <= gap <= 1,
        "Choose a pre-impact gap from 0.12 to 1 second",
    )
    check(
        not data["stale"], "Reconcile clips and decisions before compiling study data"
    )
    record = data["record"]
    teams = {p["id"]: p["team"] for p in record.get("lineup", [])}
    maps = validate(record, project)
    shots = keyed(record["shots"], "shot")
    assets = keyed(project["assets"], "video")
    views = keyed(record["views"], "view")
    clips = defaultdict(list)
    for clip in project["clips"]:
        if clip.get("kind") != "hold":
            clips[clip.get("pointId"), clip["assetId"]].append(clip)
    fps = float(Fraction(str(project["fps"])))
    rows = facts(
        dict(data, maps=maps, derived=derive(record, maps, data.get("derived"))),
        project,
    )
    check(rows, "Review a live contact before building a study")
    points = point_facts(record, project, rows)
    point_map = {p["pointId"]: p for p in points}
    chart = []
    pairs = []
    totals = Counter()
    for row in rows:
        shot = shots[row["id"]]
        v = views[shot["viewId"]]
        asset = assets[row["assetId"]]
        origin = float(Fraction(asset["sourceMapping"]["originSeconds"]))

        def source(t, origin=origin):
            return t + origin

        key = shot["pointId"], row["assetId"]
        item = {
            k: v for k, v in row.items() if k not in ("opponent", "profile", "partner")
        }
        item["sourceSeconds"] = source(shot["t"])
        item["end"] = shot["end"]
        # This private chart keeps the original source markers. Do not include
        # arbitrary notes, profile data, raw paths or machine-specific metadata.
        item["observed"] = {
            k: shot[k]
            for k in (
                "timingError",
                "pixelError",
                "contactPx",
                "feet",
                "opponent",
                "positions",
                "bounce",
                "track",
                "afterBounce",
                "secondBounce",
            )
            if k in shot
        }
        if shot.get("footwork"):
            item["observed"]["footwork"] = shot["footwork"]
        item["pointDisputed"] = bool(point_map[shot["pointId"]].get("disputed"))
        chart.append(item)
        bounds, reason = cutoff(shot, v, clips[key], fps, gap)
        if reason:
            totals[reason] += 1
            item["preImpactExcluded"] = reason
            continue
        previous = []
        cursor = row
        while len(previous) < 2 and cursor.get("replyTo"):
            prior = shots[cursor["replyTo"]]
            if (
                prior["viewId"] != v["id"]
                or prior["status"] != "reviewed"
                or prior["pointId"] != key[0]
            ):
                break
            previous.append(prior)
            cursor = prior
        inputs, proof = _prefix(
            previous,
            maps[v["id"]],
            bounds,
            source,
            (asset["width"], asset["height"]),
            teams,
        )
        entry = {
            "shotId": shot["id"],
            "pointId": key[0],
            "assetId": key[1],
            "match": record["matchId"],
            "sourceStart": source(bounds[0]),
            "sourceCutoff": source(bounds[1]),
            "contactEarliest": source(shot["t"] - event_error(shot, 1 / fps)),
            "contactSourceSeconds": item["sourceSeconds"],
            "prior": proof,
            "targets": answers(row, "lineup" in record),
        }
        pairs.append((inputs, entry))
    (shuffle or secrets.SystemRandom().shuffle)(pairs)
    questions = []
    audit = []
    for index, (question, key) in enumerate(pairs, 1):
        questions.append(question)
        audit.append(dict(key, line=index, sha256=_digest(_lines([question]))))
    counts = Counter(str(len(q["prior"])) for q in questions)
    status = {
        "schema": VERSION,
        "gapSeconds": gap,
        "reviewed": len(rows),
        "points": len(points),
        "eligible": len(questions),
        "priorContacts": dict(counts),
        "skipped": dict(totals),
        "scope": record["scope"],
        "match": record["matchId"],
        "recordRevision": data.get("revision"),
        "projectRevision": project["revision"],
    }
    return questions, audit, chart, points, status


def write_study(store, directory, gap):
    """Verify the bound video clocks, write to a private staging area and never replace an existing study."""
    target = Path(directory)
    check(
        not target.exists() and not target.is_symlink(), "Choose a new study directory"
    )
    with store.locked():
        p = store.get()
        data = load(store, p)
        check(not data["stale"], "Reconcile this project first")
        identities = {asset["id"]: verify_original(asset) for asset in p["assets"]}
        questions, audit, chart, points, status = compile_rows(p, data, gap)
        streams = {
            "inputs.jsonl": questions,
            "key.jsonl": audit,
            "shots.jsonl": chart,
            "points.jsonl": points,
        }
        status["sources"] = {key: info["sha256"] for key, info in identities.items()}
        status["grids"] = {
            a["id"]: {
                "fps": str(p["fps"]),
                "width": a["width"],
                "height": a["height"],
                "originSeconds": a["sourceMapping"]["originSeconds"],
            }
            for a in p["assets"]
        }
        status["files"] = {}
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as staging:
            folder = Path(staging)
            private = folder / "private"
            private.mkdir(mode=0o700)
            for name, values in streams.items():
                section = folder if name == "inputs.jsonl" else private
                body = _lines(values)
                (section / name).write_bytes(body)
                status["files"][name] = {"sha256": _digest(body), "rows": len(values)}
            (private / "audit.json").write_text(
                json.dumps(status, ensure_ascii=False, indent=2, allow_nan=False)
                + "\n",
                encoding="utf-8",
            )
            for fingerprint in identities.values():
                unchanged(fingerprint)
            check(
                not target.exists() and not target.is_symlink(),
                "Choose a new study directory",
            )
            folder.rename(target)
        return status
