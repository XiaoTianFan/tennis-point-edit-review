"""Physically truncate tennis prompts, keep answers separate, grade independent reads.

Uses the reviewed source clock, never screenshots, proxy video, overlays, or audio.
The first landing is assessed in a deliberately narrow question. No automatic
recommendation to commit to an action follows from a correct prediction.
"""

import argparse
import base64
import hashlib
import json
import math
import secrets
import subprocess
import tempfile
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path

from coach import facts
from coach_geometry import HALF
from coach_measure import _frames
from coach_record import check, digest, identifier, keyed, label, load, number, validate
from local_model import Store, check_export_request
from local_pages import WEB, page_template
from source_binding import unchanged, verify_original

VERSION = "courtside-occlusion/v1"
LABELS = {
    "depth": ("deep", "other"),
    "lane": ("left", "centre", "right"),
    "serve": ("T", "middle", "wide"),
}
ACTIONS = ("wait", "step", "advance", "retreat", "coverLeft", "coverRight", "?")
# "before" precedes even the early edge of contact. "release" gives
# roughly 120 ms after the marked contact. "net" needs an estimated crossing.
STAGES = ("before", "release", "net")
FPS = 30


def classify(row, doubles, question):
    """Use accepted in-play landings, withhold a category that could change under perturbation."""
    if row.get("netTouch") in ("cord", "possibleCord"):
        return None, "net"
    if row["result"] not in ("in", "winner", "ace"):
        return None, "result"
    if row.get("confidence") not in ("high", "medium"):
        return None, "confidence"
    if row["placement"] not in ("mapped", "edge") or not row.get("bounce"):
        return None, "placement"
    if not row.get("bounceShift"):
        return None, "sensitivity"
    (x, y), (dx, dy) = row["bounce"], row["bounceShift"]
    if question == "depth":
        low, high = y - dy, y + dy
        if low < 9.14 <= high:
            return None, "boundary"
        return ("deep" if y >= 9.14 else "other"), None
    if question == "serve":

        def zone(v):
            return "T" if abs(v) < HALF / 3 else "wide" if abs(v) > 2 * HALF / 3 else "middle"
    else:
        width = 5.485 if doubles else HALF

        def zone(v):
            return "left" if v < -width / 3 else "right" if v > width / 3 else "centre"

    return (zone(x), None) if zone(x - dx) == zone(x + dx) == zone(x) else (None, "boundary")


def screen(label_, end, task):
    # Match a player's choices in their own coordinates. Translate the key and
    # majority guess together to the filmed near end for the participant.
    if task == "lane" and end == "far":
        return {"left": "right", "right": "left"}.get(label_, label_)
    return label_


def source_set(session):
    ids = {v.get("sourceIdentity", {}).get("sha256") for v in session["assets"].values()}
    check(ids and all(ids), "Bind originals before building a drill")
    return ids


def session(project, data):
    check(not data["stale"], "Reconcile coaching data before making prompts")
    r = data["record"]
    validate(r, project)
    return {
        "record": r,
        "rows": facts(data, project),
        "shots": keyed(r["shots"], "shot"),
        "views": keyed(r["views"], "view"),
        "assets": keyed(project["assets"], "asset"),
        "derived": data["derived"],
        "clips": project["clips"],
        "fps": float(Fraction(str(project["fps"]))),
    }


def _load(directory, requested):
    store = Store(directory)
    with store.locked():
        p = store.get()
        if requested is not None:
            check_export_request(p, requested)
        return session(p, load(store, p))


def _serve_case(m, r):
    if r["phase"] not in ("serve", "return"):
        return ()
    serve = r if r["phase"] == "serve" else m["shots"].get(r.get("replyTo"), {})
    if (
        serve.get("status", "reviewed") != "reviewed"
        or serve.get("phase") != "serve"
        or serve.get("side") not in ("ad", "deuce")
        or not serve.get("attempt")
    ):
        return None
    return serve["side"], serve["attempt"]


def _case(m, r):
    return (
        r.get("profile"),
        r.get("opponent"),
        r.get("partner"),
        r["surface"],
        r["phase"],
        "lineup" in m["record"],
        m["record"]["scope"],
        _serve_case(m, r),
    )


def _historical(train, s, query, task):
    cohort = _case(s, query)
    if (
        not query.get("profile")
        or not query.get("opponent")
        or ("lineup" in s["record"] and not query.get("partner"))
        or query["surface"] in ("", "unknown", "mixed")
        or query["phase"] == "unknown"
        or cohort[-1] is None
    ):
        return {"label": None, "n": 0, "rows": 0, "counts": {}, "matches": 0, "reason": "context"}
    tally = Counter()
    seen = set()
    total = 0
    for m in train:
        for r in m["rows"]:
            if _case(m, r) != cohort:
                continue
            v, _ = classify(r, cohort[5], task)
            total += 1
            if v:
                tally[v] += 1
                seen.add(r["match"])
    top = tally.most_common(2)
    lead = top[0][0] if top and (len(top) == 1 or top[0][1] > top[1][1]) else None
    return {
        "label": lead,
        "n": sum(tally.values()),
        "counts": dict(tally),
        "matches": len(seen),
        "rows": total,
        "reason": None if lead else "tie" if top else "none",
    }


def _rules(test, train, mode):
    ids = [m["record"]["matchId"] for m in test + train]
    check(len(set(ids)) == len(ids), "Use each match once. Keep training and test sessions apart")
    for m in test + train:
        source_set(m)
    for sample in train:
        others = [m for m in train if m is not sample]
        check(
            not any(source_set(sample) & source_set(m) for m in others),
            "Duplicate original in reference sessions",
        )
    if mode == "heldOut":
        check(
            train
            and all(
                m["record"].get("date") and m["record"]["scope"] in ("practice", "full")
                for m in test + train
            ),
            "Use dated full or practice sessions including an earlier reference",
        )
    if train:
        check(
            all(m["record"].get("date") for m in test + train)
            and min(m["record"]["date"] for m in test) > max(m["record"]["date"] for m in train),
            "Every reference session must predate all prompts",
        )
        check(
            not set.union(*(source_set(m) for m in train)).intersection(
                set.union(*(source_set(m) for m in test))
            ),
            "Training and prompts share an original",
        )


def _bounds(m, row, stages, span):
    shot = m["shots"][row["id"]]
    t = shot["t"]
    err = row.get("contactErrorSeconds")
    check(err and err <= 0.10, "Check an original real-time clock and contact uncertainty ≤ 0.10 s")
    frame = 1 / m["fps"]
    stops = {}
    for stage in stages:
        if stage == "before":
            stops[stage] = t - err - 0.32
        elif stage == "release":
            stops[stage] = t + 0.12
            check(err + frame < 0.12, "Release is too close to contact uncertainty")
        else:
            crossing = m["derived"][row["id"]]["flight"].get("crossing")
            check(crossing and crossing > t + err, "Net prompts require a supported flight")
            stops[stage] = crossing + 0.05
    last = max(stops.values())
    if last > t:
        bounce = shot.get("bounce")
        if bounce:
            check(last < bounce[0] - err, "Prompt reaches a possible landing")
        for v in m["shots"].values():
            if (
                v["pointId"] == shot["pointId"]
                and v.get("status") != "excluded"
                and v["t"] > t
                and m["views"][v["viewId"]]["assetId"] == row["assetId"]
            ):
                check(last < v["t"] - v.get("timingError", frame), "Prompt reaches another strike")
    view = m["views"][shot["viewId"]]
    first = min(stops.values()) - span
    check(
        first >= view["start"] and last < view["stop"],
        "Every cutoff needs a complete lead-in in one view",
    )
    check(
        any(
            c.get("pointId") == shot["pointId"]
            and c.get("kind") != "hold"
            and c.get("assetId") == view["assetId"]
            and c["inFrame"] / m["fps"] <= first
            and c["outFrame"] / m["fps"] > last
            for c in m["clips"]
        ),
        "Prompt crosses a cut",
    )
    return stops


def _plan(test, train, mode, task, stages, span, selections, rng):
    check(
        mode in ("heldOut", "familiar") and isinstance(task, str) and task in LABELS,
        "Choose a mode and question",
    )
    check(
        isinstance(stages, list)
        and stages
        and all(x in STAGES for x in stages)
        and len(stages) == len(set(stages)),
        "Choose distinct cutoff stages",
    )
    check(
        number(span) and 0.5 <= span <= 6 and abs(round(span * FPS) - span * FPS) < 1e-6,
        "Use 0.5–6 seconds in whole 30 fps frames",
    )
    _rules(test, train, mode)
    check(
        task != "lane" or len({"lineup" in m["record"] for m in test}) == 1,
        "Use one court width for a lane drill",
    )
    check(isinstance(selections, list) and 1 <= len(selections) <= 100, "Choose 1–100 unique points")
    chosen = set()
    windows = defaultdict(list)
    work = []
    for item in selections:
        check(
            isinstance(item, dict)
            and item.keys() == {"session", "shot"}
            and type(item["session"]) is int
            and 1 <= item["session"] <= len(test)
            and identifier(item["shot"]),
            "Choose a session number and reviewed shot",
        )
        m = test[item["session"] - 1]
        r = next((x for x in m["rows"] if x["id"] == item["shot"]), None)
        check(r, "Select only reviewed live contacts")
        check((r["phase"] == "serve") == (task == "serve"), "Use serve targets for serves only")
        stamp = (r["match"], r["pointId"])
        check(stamp not in chosen, "Use one prompt per point")
        chosen.add(stamp)
        ends = _bounds(m, r, stages, span)
        asset = m["assets"][r["assetId"]]
        check("originSeconds" in asset.get("sourceMapping", {}), "Bind original clock first")
        sha = asset["sourceIdentity"]["sha256"]
        origin = float(Fraction(asset["sourceMapping"]["originSeconds"]))
        intervals = [
            (origin + c["inFrame"] / m["fps"], origin + c["outFrame"] / m["fps"])
            for c in m["clips"]
            if c.get("pointId") == r["pointId"]
            and c.get("kind") != "hold"
            and c.get("assetId") == r["assetId"]
        ]
        check(
            all(b <= start or stop <= a for a, b in windows[sha] for start, stop in intervals),
            "Do not reuse overlapping point intervals from the same original",
        )
        windows[sha].extend(intervals)
        history = _historical(train, m, r, task)
        if mode == "heldOut":
            check(
                history["n"] > 0, "No labelled, comparable earlier evidence for this player and opponent"
            )
        work.append((m, r, ends, history))
    # Assignment has no downstream inputs. Give each point exactly one stage.
    rng.shuffle(work)
    cuts = []
    while len(cuts) < len(work):
        group = stages.copy()
        rng.shuffle(group)
        cuts.extend(group)
    return [(*entry, stage) for entry, stage in zip(work, cuts[: len(work)], strict=True)]


def _mask(frame, boxes):
    for x, y, w, h in boxes:
        W, H = frame.shape[1], frame.shape[0]
        frame[int(y * H) : math.ceil((y + h) * H), int(x * W) : math.ceil((x + w) * W)] = 0


def _clip(asset, stop, span, path, boxes, anchors=None):
    """Take only samples strictly before the boundary on the original PTS clock.

    Always encode a fresh, fixed-duration MP4 with no metadata copied from
    the source. Do not keep a seekable suffix, audio, captions or overlays.
    """
    import av
    import numpy as np

    origin = Fraction(asset["sourceMapping"]["originSeconds"])
    start = stop - span
    count = round(FPS * span)
    factor = min(1, 960 / max(asset["width"], asset["height"]))
    width, height = [max(2, round(asset[k] * factor / 2) * 2) for k in ("width", "height")]
    rate = Fraction(FPS)
    used = []
    with av.open(str(path), "w", format="mp4", options={"movflags": "+faststart"}) as dest:
        video = dest.add_stream("libx264", rate=rate)
        video.width, video.height, video.pix_fmt = width, height, "yuv420p"
        video.codec_context.thread_count = 2
        video.codec_context.time_base = 1 / rate
        video.options = {"preset": "veryfast", "crf": "18"}

        def emit(sample, tick):
            t, f, display = sample
            check(start - 1e-7 <= t < stop and abs(t - tick) < 0.085, "Gap in original timestamps")
            rot = display[0]
            w, h = (height, width) if rot % 2 else (width, height)
            rgb = f.to_ndarray(format="rgb24", width=w, height=h)
            rgb = np.ascontiguousarray(np.rot90(rgb, rot))
            _mask(rgb, boxes)
            frame = av.VideoFrame.from_ndarray(rgb, format="rgb24")
            frame.pts, frame.time_base = len(used), 1 / rate
            for pkt in video.encode(frame):
                dest.mux(pkt)
            used.append(t)

        # Hold the last visible sample at each output tick. End the stream
        # just before the cutoff. No future decoded frame enters the encoder.
        last = None
        for sample in _frames(asset, origin, start, stop - 1e-6):
            if sample[0] >= stop:
                break
            while len(used) < count and (tick := start + (len(used) + 1) / FPS) < sample[0] - 1e-7:
                check(last is not None or sample[0] - start < 0.085, "No lead-in")
                emit(last or sample, tick)
            last = sample
        check(last is not None, "No visible samples")
        while len(used) < count:
            emit(last, start + (len(used) + 1) / FPS)
        for pkt in video.encode():
            dest.mux(pkt)
    check(len(used) == count and max(used) < stop, "Unsafe final frame")
    with av.open(str(path)) as output:
        check(
            len(output.streams) == 1
            and len(output.streams.video) == 1
            and output.streams.video[0].frames == count,
            "Expected exactly one silent stream",
        )
    marks = {}
    for key, target in (anchors or {}).items():
        if target is None:
            continue
        index = min(range(count), key=lambda i: abs(used[i] - target))
        if abs(used[index] - target) <= 0.05:
            # Seek inside this exact display interval, never just at its boundary.
            marks[key] = {"index": index, "seek": (index + 0.35) / FPS, "actual": used[index]}
    return {
        "frames": count,
        "marks": marks,
        "first": used[0],
        "last": used[-1],
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def _masks(spec, n):
    groups = spec.get("masks", {})
    check(
        isinstance(groups, dict) and set(groups) <= {str(x + 1) for x in range(n)},
        "Use session numbers for masks",
    )
    for boxes in groups.values():
        check(isinstance(boxes, list) and len(boxes) <= 10, "Use up to ten masks")
        for b in boxes:
            check(
                isinstance(b, list)
                and len(b) == 4
                and all(number(v) and 0 <= v <= 1 for v in b)
                and min(b[2:]) > 0
                and b[0] + b[2] <= 1
                and b[1] + b[3] <= 1,
                "Use normalized x, y, width, height",
            )
    return groups


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _document(name, payload):
    safe = _json(payload).replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    html = page_template(name)
    if name == "anticipate-results.html":
        shared = (WEB / "anticipate-grade.mjs").read_text(encoding="utf-8")
        html = html.replace("// SHARED GRADE", shared.replace("export function ", "function "))
    return html.replace("__DATA__", safe)


def _embed(doc, path, media):
    head, tail = doc.split("<!-- CLIPS -->", 1)
    with path.open("xb") as f:
        f.write(head.encode("utf-8"))
        for token, src in media.items():
            f.write(f'<script id="m-{token}" type="application/octet-stream">'.encode())
            f.write(base64.b64encode(src.read_bytes()))
            f.write(b"</script>")
        f.write(tail.encode("utf-8"))


def _reveal(m, row, path, last):
    """Show the follow-through, landing and first recovery inside this cut."""
    shot = m["shots"][row["id"]]
    view = m["views"][row["viewId"]]
    t = row["t"]
    asset = m["assets"][row["assetId"]]
    clip = next(
        c
        for c in m["clips"]
        if c.get("pointId") == row["pointId"]
        and c.get("kind") != "hold"
        and c["assetId"] == row["assetId"]
        and c["inFrame"] / m["fps"] <= t < c["outFrame"] / m["fps"]
    )
    start = max(view["start"], clip["inFrame"] / m["fps"], t - 1.1)
    landing = shot.get("bounce", [None])[0]
    stop = min(view["stop"], clip["outFrame"] / m["fps"], (landing or t + 1) + 0.55, t + 4.5)
    span = math.floor((stop - start) * FPS) / FPS
    if span < 0.5 or stop <= t + 0.02:
        return None
    item = _clip(asset, stop, span, path, [], {"hit": t, "cut": last, "bounce": landing})
    item.update(start=stop - span, stop=stop, bounce=landing)
    if landing and "bounce" in item["marks"]:
        _, x, y = shot["bounce"]
        item["px"] = [x / asset["width"], y / asset["height"]]
    return item


def _build(projects, train, spec, folder, requested):
    test = [_load(d, requested) for d in projects]
    earlier = [_load(d, None) for d in train]  # Reference projects contribute counts only.
    required = {"mode", "task", "stages", "span", "prompts"}
    check(
        isinstance(spec, dict)
        and required <= set(spec) <= required | {"language", "masks", "note", "reveal"}
        and type(spec.get("reveal", False)) is bool,
        "Supply mode, task, stages, span and prompts",
    )
    check(
        spec.get("language", "en") in ("en", "zh-CN")
        and ("note" not in spec or label(spec["note"], 500)),
        "Check interface language or private note",
    )
    masks = _masks(spec, len(test))
    rng = secrets.SystemRandom()
    mode, task, span = spec["mode"], spec["task"], spec["span"]
    choices = _plan(test, earlier, mode, task, spec["stages"], span, spec["prompts"], rng)
    rng.shuffle(choices)
    batch = secrets.token_hex(16)
    public = folder / "Questions"
    public.mkdir()
    key = {
        "schema": VERSION,
        "batch": batch,
        "mode": mode,
        "task": task,
        "choices": list(LABELS[task]),
        "actions": list(ACTIONS),
        "plan": spec,
        "items": {},
        "earlier": [
            {
                "match": m["record"]["matchId"],
                "date": m["record"]["date"],
                "evidence": digest([m["record"]["profiles"], m["rows"]]),
            }
            for m in earlier
        ],
    }
    order = []
    proofs = {}
    reveals = {}
    session_numbers = {m["record"]["matchId"]: i + 1 for i, m in enumerate(test)}
    for m, row, bounds, history, stage in choices:
        token = secrets.token_hex(8)
        asset = m["assets"][row["assetId"]]
        tag = (row["match"], row["assetId"])
        if tag not in proofs:
            proofs[tag] = verify_original(asset)
        cutoff = bounds[stage]
        shot = m["shots"][row["id"]]
        sid = session_numbers[row["match"]]
        media = _clip(asset, cutoff, span, public / (token + ".mp4"), masks.get(str(sid), []))
        if stage == "release":
            check(
                media["last"] > row["t"] + row["contactErrorSeconds"],
                "Release interval lacks visible post-contact frames",
            )
        if stage == "net":
            check(media["last"] >= cutoff - 0.05, "No image at estimated crossing")
        value, why = classify(row, "lineup" in m["record"], task)
        order.append(token)
        reveal = None
        if spec.get("reveal"):
            path = folder / (token + ".mp4")
            reveal = _reveal(m, row, path, media["last"])
            if reveal:
                reveals[token] = path
        key["items"][token] = {
            "session": sid,
            "match": row["match"],
            "date": m["record"].get("date"),
            "point": row["pointId"],
            "shot": row["id"],
            "profile": row.get("profile"),
            "opponent": row.get("opponent"),
            "surface": row["surface"],
            "end": shot["end"],
            "asset": row["assetId"],
            "sourceSha": asset["sourceIdentity"]["sha256"],
            "phase": row["phase"],
            "serveCase": _serve_case(m, row),
            "doubles": "lineup" in m["record"],
            "reveal": reveal,
            "bounce": row.get("bounce") if value else None,
            "shift": row.get("bounceShift") if value else None,
            "time": row["t"],
            "error": row["contactErrorSeconds"],
            "cutoff": cutoff,
            "stage": stage,
            "clip": media,
            "truth": screen(value, shot["end"], task),
            "ungraded": why,
            "baseline": screen(history["label"], shot["end"], task),
            "reference": history,
            "scope": m["record"]["scope"],
            "answerBasis": digest(row),
        }
    for proof in proofs.values():
        unchanged(proof)
    public_spec = {
        "schema": VERSION,
        "batch": batch,
        "task": task,
        "language": spec.get("language", "en"),
        "order": order,
        "choices": list(LABELS[task]),
        "actions": list(ACTIONS),
        "doubles": "lineup" in test[0]["record"] if task == "lane" else None,
    }
    # The answer contract and prompt player contain no source times, end labels,
    # grades, selected cutoffs, player names or baseline guesses.
    (public / "Questions.json").write_text(_json(public_spec), encoding="utf-8")
    (folder / "Key.json").write_text(_json(key), encoding="utf-8")
    _embed(
        _document("anticipate.html", public_spec),
        public / "Play.html",
        {k: public / (k + ".mp4") for k in order},
    )
    _embed(_document("anticipate-results.html", key), folder / "Review.html", reveals)
    for path in reveals.values():
        path.unlink()
    return {"prompts": len(order), "batch": batch}


def build(projects, train, spec, output, requested=False):
    """Write an isolated participant folder and a private key. Never overwrite a pack."""
    output = Path(output)
    check(projects and not output.exists(), "Choose at least one session and a new directory")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".court-drill-") as temp:
        folder = Path(temp) / "new"
        folder.mkdir(mode=0o700)
        meta = _build(projects, train, spec, folder, requested)
        check(not output.exists(), "Output already exists")
        folder.rename(output)
    return meta


def grade(key, answers):
    """Use the same scoring and comparison rules in the browser and CLI."""
    code = (
        "import {readFileSync} from 'node:fs';"
        "import {gradeDrill} from './anticipate-grade.mjs';"
        "const [key,answers]=JSON.parse(readFileSync(0,'utf8'));"
        "try{process.stdout.write(JSON.stringify(gradeDrill(key,answers)));}"
        "catch(e){console.error(e.message);process.exitCode=1;}"
    )
    result = subprocess.run(
        ["node", "--input-type=module", "-e", code],
        cwd=WEB,
        check=False,
        input=_json([key, answers]).encode(),
        capture_output=True,
    )
    check(result.returncode == 0, result.stderr.decode("utf-8", "replace"))
    return json.loads(result.stdout)


def _unique(pairs):
    x = dict(pairs)
    check(len(x) == len(pairs), "Repeated JSON field or answer")
    return x


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    create = sub.add_parser(
        "build", help="Generate truncated clips in Questions/ and a separate private key"
    )
    create.add_argument("spec", type=Path)
    create.add_argument("output", type=Path)
    create.add_argument("projects", type=Path, nargs="+")
    create.add_argument("--reference", type=Path, action="append", default=[])
    create.add_argument(
        "--user-requested", action="store_true", help="Explicit user request for this video export"
    )
    result = sub.add_parser("grade", help="Grade only after each response file is frozen")
    result.add_argument("key", type=Path)
    result.add_argument("answers", type=Path, nargs="+")
    result.add_argument("--output", type=Path, help="A new private .json or bilingual .html file")
    args = parser.parse_args()
    if args.action == "build":
        print(
            _json(
                build(args.projects, args.reference, _read(args.spec), args.output, args.user_requested)
            )
        )
        return
    data = grade(_read(args.key), [_read(p) for p in args.answers])
    if args.output:
        check(args.output.suffix.lower() in (".json", ".html"), "Use .json or .html")
        text = (
            _document("anticipate-results.html", data)
            if args.output.suffix.lower() == ".html"
            else _json(data)
        )
        with args.output.open("x", encoding="utf-8") as f:
            f.write(text)
    else:
        print(_json(data))


if __name__ == "__main__":
    main()
