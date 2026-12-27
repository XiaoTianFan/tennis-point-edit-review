"""Deliver a verified Tenmulate replay from reviewed evidence, without a manual upload."""

import argparse
import base64
import io
import json
import math
import mimetypes
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import urlsplit

from coach_exchange import SHA, SCHEMA, check
from coach_exchange_series import conformance, export, parse, read_bytes, read_packet, sha
from delivery import SDR, publish_movie, verify_movie
from job_workspace import safe_path
from local_model import Store
from media_probe import identity, metadata
from replay_cues import LIMIT, SCHEMA as CUES

SITE = "https://tenmulate.xiaotianfanx.com/match-replay"
ENGINE_SHA256 = "f870364b0bc5b4881c2adf167f53f03e3be2713cdb5d5284a33522640244ef61"
ENGINE_BYTES = 29_689_873
VIRTUAL_SITE = "http://127.0.0.1:4173/match-replay"
LOCAL = ("localhost", "127.0.0.1", "::1")
STACKED = ("comparison", "court-comparison", "diagram")
COURT = ("court", "court-comparison")
VENUES = (
    "practice-hall-1", "practice-hall-2", "hard-open-arena", "clay-sunset-arena",
    "grass-center-court", "timber-hall", "clay-stadium", "covered-grass-arena",
)


def trusted(url, *, browser=False):
    value = urlsplit(url)
    local = (
        value.hostname in LOCAL
        and value.scheme in ("http", "https")
        and value.port
        and value.netloc == ("[::1]" if value.hostname == "::1" else value.hostname) + ":" + str(value.port)
        and value.path.rstrip("/") == ("" if browser else "/match-replay")
        and not value.query
        and not value.fragment
        and not any(ord(c) <= 32 for c in url)
    )
    check(
        bool(local or not browser and url.rstrip("/") == SITE),
        "Use the official match page or an explicit loopback port",
    )
    return url.rstrip("/")


def read_engine(source):
    """Check the pinned website before parsing. No extraction, server or user files in the map."""
    path = safe_path(source)
    check(path.is_file() and path.stat().st_size == ENGINE_BYTES, "Wrong replay engine archive size")
    with path.open("rb") as handle:
        body = handle.read(ENGINE_BYTES + 1)
    check(sha(body) == ENGINE_SHA256, "Wrong replay engine SHA-256")
    assets = {}
    with tarfile.open(fileobj=io.BytesIO(body), mode="r:gz") as archive:
        for item in archive:
            if item.isdir():
                continue
            name = item.name.removeprefix("./")
            check(
                item.isfile() and not name.startswith("/") and ".." not in name.split("/") and name not in assets,
                "Invalid replay engine asset",
            )
            with archive.extractfile(item) as asset:
                assets[name] = asset.read()
    check("index.html" in assets, "Missing replay application")
    return assets


def engine_request(route, origin, assets):
    """Fulfil only a known asset on the virtual origin, even if a server exists on that port."""
    url = route.request.url
    if route.request.method != "GET" or not url.startswith(origin):
        return route.abort()
    name = urlsplit(url).path.removeprefix("/")
    if name == "match-replay":
        name = "index.html"
    if name not in assets:
        return route.abort()
    types = {".js": "text/javascript", ".css": "text/css", ".wasm": "application/wasm", ".html": "text/html"}
    mime = types.get(Path(name).suffix) or mimetypes.guess_type(name)[0] or "application/octet-stream"
    return route.fulfill(body=assets[name], content_type=mime)


def inputs(args):
    """Check all local bytes before giving the browser any file handles."""
    check(not args.replay_file or args.project, "Use --match-file with --project")
    check(not args.projections or args.cues, "Lower-confidence projections require a local cues file")
    use_edit = args.cut == "editor"
    check(not use_edit or args.cues, "Editor cut requires local replay cues")
    check(
        not (args.edited_video or args.edit_receipt) or (args.project and use_edit),
        "Use --edited-video and --edit-receipt with --project --cut editor",
    )
    if args.layout in STACKED and use_edit and not args.recording:
        args.recording = args.edited_video
    check(
        not (args.edited_video and args.recording)
        or safe_path(args.edited_video) == safe_path(args.recording),
        "Choose just one verified editor MP4",
    )
    if args.project:
        check(
            args.sha256 is None and args.cues_sha256 is None,
            "Use the generated digests for project renders",
        )
        from coach_exchange_series import default_series
        store = Store(args.project)
        movie = (args.edited_video or args.recording) if use_edit else None
        check(not use_edit or movie, "Choose --edited-video for this editor cut")
        result = export(
            store,
            args.series or default_series(store),
            args.selection,
            args.kit,
            previous=args.previous,
            replay_cues=args.cues,
            match_file=args.replay_file,
            default_match=not args.replay_file,
            edited_video=movie,
            edit_receipt=args.edit_receipt,
        )
        if args.layout in STACKED and not args.recording:
            asset = store.get()["assets"][0]
            args.recording = Path(asset["originalPath"]) if asset.get("originalPath") else None
        args.match_input = Path(result["matchFile"])
        args.match_digest = result["matchSha256"]
        args.source_review = result["review"]
        analysis = Path(result["file"])
        expected = result["sha256"]
        expected_cues = result["cuesSha256"]
    else:
        check(
            not (args.series or args.selection or args.previous), "Use project options with --project only"
        )
        analysis = safe_path(args.analysis)
        expected = args.sha256 or read_bytes(analysis.with_suffix(".sha256")).decode("ascii").strip()
        expected_cues = args.cues_sha256
    body = read_bytes(analysis, analysis=True)
    checksum = sha(body)
    check(SHA.fullmatch(expected) and checksum == expected, "Wrong analysis file or SHA-256")
    data = parse(body)
    check(
        data.get("schema") == SCHEMA
        and data.get("analysisId") != "paris-practice-demo"
        and data["recording"]["sha256"]
        != "65be17ba5ac2bbdc722d7d513d129626e71784289732d06cbdbb2285ee731d93",
        "Use a reviewed match analysis. The built-in demo cannot be delivered as a user render.",
    )
    conformance(args.kit, analysis)
    check(args.viewer in data["players"], "Select a viewer in this analysis")
    if args.layout not in STACKED:
        check(
            not args.recording and not args.audio, "Only comparison takes a recording or its original audio"
        )
    cues_hash = None
    cues = {}
    check(not args.cues_sha256 or args.cues, "Select the cues file for the supplied checksum")
    if args.cues:
        extra = read_bytes(args.cues)
        check(len(extra) <= LIMIT, "Replay cues exceed 8 MiB")
        cues = parse(extra)
        cues_hash = sha(extra)
        check(not expected_cues or expected_cues == cues_hash, "Replay cues checksum mismatch")
        check(
            cues.get("schema") == CUES
            and cues.get("sha256") == checksum
            and all(cues.get(k) == data[k] for k in ("analysisId", "revision")),
            "Replay cues belong to another analysis or revision",
        )
    if use_edit:
        check(
            isinstance(cues.get("editor"), dict) and cues["editor"].get("clips"),
            "This analysis has no approved editor cut",
        )
    if args.layout in STACKED:
        file = cues["editor"] if use_edit else data["recording"]
        check(
            args.recording,
            "Choose the linked editor MP4" if use_edit else "Choose the original file for comparison",
        )
        info = identity(safe_path(args.recording))
        check(
            all(info[k] == file[k] for k in ("sha256", "size")),
            "Wrong editor movie. Choose the exact approved MP4."
            if use_edit
            else "Wrong recording. Select the exact original bytes, before cuts and proxy conversion.",
        )
    check(
        1 <= args.first <= (args.last or len(data["points"])) <= len(data["points"]) and args.last != 0,
        "Use a one-based point range in this analysis",
    )
    return analysis, dict(
        sha256=checksum,
        analysisId=data["analysisId"],
        revision=data["revision"],
        pointCount=len(data["points"]),
        recordingSha256=data["recording"]["sha256"],
        cuesSha256=cues_hash,
        source="agent",
    )


def options(args, count):
    check(
        args.layout != "diagram" or not args.projections,
        "A continuous diagram uses recorded evidence only. Omit --projections.",
    )
    check(
        not args.retain_timing or args.layout in STACKED,
        "Timing diagrams require a comparison with verified footage",
    )
    check(
        0.25 <= args.speed <= 2
        and 0 <= args.lead_ms <= 10000
        and 0 <= args.tail_ms <= 10000
        and 1 <= args.min_shots <= 512,
        "Check pace (0.25 to 2), lead, tail and stroke count",
    )
    check(
        1.1 <= args.eye_height <= 2.3
        and 0 <= args.setback <= 2.5
        and (args.fov == 0 or 50 <= args.fov <= 135)
        and 0 <= args.tracking <= 1.25,
        "Check eye height, setback, field of view and tracking",
    )
    check(
        args.cut == "highlights" or (args.actor == "both" and args.stroke == "all"),
        "Use --cut highlights to select a stroke or actor",
    )
    extra = {}
    if args.no_continuity and not args.engine:
        extra["continuity"] = False
    if args.venue is not None:
        check(not args.engine and args.layout != "diagram" and args.venue in VENUES,
              "Use --venue with a 3D or first-person layout on the current site")
        extra["venue"] = args.venue
    if args.video_below:
        check(args.layout in STACKED, "Use --video-below with a comparison")
        extra["videoBelow"] = True
    camera = dict(height=args.eye_height, setback=args.setback, fov=args.fov, tracking=args.tracking)
    # Record the effective first-person defaults in the receipt. The pinned
    # legacy engine accepts only the original four camera fields.
    if args.layout in ("pov", "comparison") and not args.engine:
        camera.update(splitStep=0.25, footwork=0.25)
    for key, gain, limit in (("ballFocus", args.ball_focus, 2), ("opponentFocus", args.opponent_focus, 2),
                             ("targetFocus", args.target_focus, 2), ("splitStep", args.split_step, 1),
                             ("footwork", args.footwork, 1)):
        if gain is not None:
            check(args.layout in ("pov", "comparison"), "Use first-person view for head movement")
            check(0 <= gain <= limit, f"Use {key} from 0 to {limit}")
            camera[key] = gain
    check(
        args.court_fov is None or (args.orbit and 35 <= args.court_fov <= 135),
        "Use --court-fov 35 to 135 with --orbit for a fixed 3D lens",
    )
    if args.orbit:
        x, z, azimuth, elevation, radius = args.orbit
        check(
            args.layout in COURT
            and -9 <= x <= 9
            and -18 <= z <= 18
            and -180 <= azimuth <= 180
            and 1 <= elevation <= 86
            and 1.5 <= radius <= 29,
            "Use a valid orbit with a 3D court layout",
        )
        extra["orbit"] = dict(x=x, z=z, azimuth=azimuth, elevation=elevation, radius=radius)
        if args.court_fov is not None:
            extra["orbit"]["fov"] = args.court_fov
    return dict(
        **extra,
        viewer=args.viewer,
        layout=args.layout,
        width=args.width,
        fps=args.fps,
        first=args.first,
        last=args.last or count,
        guide=not args.no_guide,
        audio=args.audio,
        cut=args.cut,
        speed=args.speed,
        leadMs=args.lead_ms,
        tailMs=args.tail_ms,
        minShots=args.min_shots,
        actor=args.actor,
        stroke=args.stroke,
        retainTiming=args.retain_timing or args.layout == "diagram",
        projections=args.projections,
        camera=camera,
    )


def receipt(value, expected):
    check(
        isinstance(value, dict) and all(k in value and value[k] == v for k, v in expected.items()),
        "The browser receipt does not match the selected analysis, options or render plan",
    )


def file_handle(page, path):
    # A native File, never a URL, private path in a query or whole recording in base64.
    if path is None:
        return None
    node = page.evaluate_handle("""() => {
      const input = document.createElement('input');
      input.type = 'file'; input.hidden = true; document.body.append(input); return input;
    }""")
    try:
        node.as_element().set_input_files(str(safe_path(path)))
        return node.evaluate_handle("input => input.files[0]")
    finally:
        node.evaluate("input => input.remove()")
        node.dispose()


def verify_review(rows, data, observations, included, counts, opts):
    """Bind the omission list to original contact times, even for an empty plan."""
    check(isinstance(rows, list), "Missing coverage details")
    reasons = {"gap", "noFlight", "unknownEnd", "noView", "tooShort", "outsideCut", "reset", "filter", "diagram"}
    previous = (0, 0)
    gaps = {n for n, shots in observations.items() if not shots}
    retained = omitted = 0
    for row in rows:
        check(
            type(row) is dict and set(row) == {"point", "shot", "tMs", "retained", "reason"},
            "Invalid coverage entry",
        )
        n, j, ms = row["point"], row["shot"], row["tMs"]
        reason, keep = row["reason"], row["retained"]
        check(
            type(n) is int
            and n in observations
            and (j is None or type(j) is int and 1 <= j <= len(observations[n]))
            and (ms is None or type(ms) is int)
            and (n, j or 0) > previous
            and type(keep) is bool
            and isinstance(reason, str)
            and reason in reasons,
            "Invalid coverage order or reason",
        )
        previous = (n, j or 0)
        point = data["points"][n - 1]
        if j is None:
            check(
                n in gaps and reason == "gap" and not keep and ms == point["startMs"],
                "Invalid coverage gap",
            )
            gaps.remove(n)
            continue
        t, track, projection, recovered = observations[n][j - 1]
        evidence = track or projection or recovered
        check(
            ms == t
            and keep == ((n, t) in included)
            and (not keep or reason in ("noFlight", "unknownEnd", "noView", "diagram"))
            and (reason != "diagram" or keep and opts["layout"] == "diagram" and evidence and point["nearId"])
            and reason != "gap"
            and (reason != "noFlight" or not evidence)
            and (reason != "noView" or evidence and point["nearId"] and opts["layout"] not in COURT)
            and (reason != "unknownEnd" or evidence and point["nearId"] is None)
            and (reason != "filter" or opts["cut"] == "highlights")
            and (reason != "tooShort" or opts["minShots"] > 1)
            and (reason != "reset" or opts["cut"] in ("compact", "highlights")),
            "Coverage details disagree with the source or cut",
        )
        retained += keep
        omitted += 1
    check(
        not gaps
        and omitted + counts["selected"] == counts["contacts"]
        and retained == counts["renderedTimingOnly"],
        "Incomplete coverage details",
    )


def verify_index(rows, provenance, clips, fps, speed):
    """Rebuild shot IDs and seek frames from source evidence and verified intervals."""
    check(type(rows) is list and len(rows) == len(provenance), "Incomplete contact index")
    index = 0
    occupied = {}
    for ref in provenance:
        t = ref["tMs"]
        while index < len(clips) and clips[index]["toMs"] <= t:
            index += 1
        if index == len(clips) or t < clips[index]["fromMs"]:
            continue
        cut = clips[index]
        check(cut["point"] == ref["point"], "Wrong point in contact index")
        ref["clip"] = index + 1
        tick = (t - cut["fromMs"]) * fps / (1000 * speed)
        nearest = min(cut["frames"] - 1, math.floor(tick + 0.5))
        if abs(nearest - tick) <= 0.500001:
            frame = cut["firstFrame"] + nearest
            # At coarse rates only the final contact on a tick owns the pose.
            if frame in occupied:
                occupied[frame]["frame"] = None
            ref["frame"] = frame
            occupied[frame] = ref
    # Avoid equating True with frame 1 or an integer with a float.
    for row, ref in zip(rows, provenance):
        check(
            type(row) is dict and row == ref and all(type(row[k]) is type(v) for k, v in ref.items()),
            "Contact index does not match the recording, shot IDs or movie clock",
        )


def check_gaps(plan, observations, opts):
    """Only retained intervals on this source clock are relevant to delivery."""
    gaps = plan.get("gaps", [])
    check(isinstance(gaps, list) and (not gaps or opts["layout"] != "diagram"), "Invalid missing ball report")
    end = None
    clips = {}
    for c in plan.get("clips", []):
        if not c.get("timing"):
            clips.setdefault(c["point"], []).append((c["fromMs"], c["toMs"]))
    for gap in gaps:
        check(type(gap) is dict and set(gap) == {"point", "shot", "tMs", "fromMs", "toMs"} and
              all(type(v) is int for v in gap.values()), "Invalid missing ball interval")
        n, j, t = gap["point"], gap["shot"], gap["tMs"]
        a, b = gap["fromMs"], gap["toMs"]
        hits = observations.get(n, [])
        check(1 <= j <= len(hits) and t == hits[j-1][0] and t <= a < b
              and (j == len(hits) or b <= hits[j][0]) and (end is None or a >= end)
              and any(x <= a and b <= y for x, y in clips.get(n, [])), "Missing ball outside the clip")
        end = b


def repair_rows(plan, opts):
    """A render estimate can never be counted as a recovered observation."""
    marks = plan.get("repairs", [])
    check(isinstance(marks, list) and (not marks or
          (opts.get("continuity", True) and opts["layout"] != "diagram" and "review" in plan)),
          "Unexpected ball path estimates")
    result, prev = {}, (0, 0)
    for mark in marks:
        check(type(mark) is dict and set(mark) == {"point", "shot", "tMs", "fromMs", "toMs", "kind", "recovered"}
              and all(type(mark[k]) is int for k in ("point", "shot", "tMs", "fromMs", "toMs"))
              and mark["kind"] in ("span", "reply", "net", "stance", "zone", "image", "finish")
              and type(mark["recovered"]) is bool, "Invalid ball path estimate")
        key = (mark["point"], mark["shot"])
        check(key > prev and mark["shot"] > 0, "Unordered ball path estimates")
        result[key], prev = mark, key
    return result


def check_repair(mark, point, shots, j, row, cue, chart, measured):
    shot, t = shots[j - 1], mark["tMs"]
    start, end = mark["fromMs"], mark["toMs"]
    following = shots[j] if j < len(shots) else None
    bounds = row.get("cuts", [[point["startMs"], point["endMs"]]])
    stop = next((b for a, b in bounds if a <= t < b), 0)
    check(point.get("nearId") and shot["tMs"] == t and t <= start < end < stop
          and (not following or end <= following["tMs"])
          and (not cue.get("secondBounceMs") or end < cue["secondBounceMs"])
          and (not mark["recovered"] or (not measured and start == t)),
          "Estimated flight outside source shot")
    if mark["kind"] in ("net", "finish"):
        fact = next((s for s in chart["points"][mark["point"] - 1]["shots"]
                     if s["shotId"] == shot["shotId"]), {}) if chart else {}
        if mark["kind"] == "net":
            check(shot["result"] == "net" or shot["result"] == "fault" and fact.get("miss") == "net",
                  "Unexpected net estimate")
        else:
            check(not following and shot["result"] == "out" and fact.get("miss") == "long"
                  and not shot.get("bounce"), "Unexpected estimated finish")
    if mark["kind"] == "image":
        rows = row.get("shots", [])
        if "opening" in row:
            rows = [row["opening"]["cue"], *rows]
        check(any(c.get("sourceClock") and len(c.get("imageMarks", {}).get("marks", [])) >= 3
                  for c in rows[j-1:j+1]), "No contact image for estimate")
    if mark["kind"] == "zone":
        detail = chart and chart["points"][mark["point"] - 1]
        check(detail and any(s.get("regions") for s in [*detail["shots"], detail.get("opening", {})]
                            if s and s["shotId"] in (shot["shotId"], following and following["shotId"])),
              "No matching court zone for estimate")
    if following and end == following["tMs"]:
        link = (row.get("shots") or [])[j - int("opening" in row)].get("linked") if row else None
        if "opening" in row and j == 1:
            link = True
        check(shot["playerId"] != following["playerId"] and following["stroke"] != "serve"
              and shot["result"] in ("in", "unknown") and link is not False
              and 90 <= end - t <= 3200 and not cue.get("secondBounceMs"), "Estimate crosses a break")


def verify_plan(plan, data, opts, cues=None, *, inspect=False, chart=None):
    """Check the original and output clocks before committing to a long render."""
    frames, fps = plan["frames"], opts["fps"]
    clips = plan.get("clips")
    empty = inspect and frames == 0 and plan.get("pointNumbers") == [] and "review" in plan
    check(
        isinstance(clips, list) and bool(clips) != empty,
        "No clip manifest. Update the Tenmulate replay page.",
    )
    total = prior = duration = edited_frames = 0
    grid = None
    edited = opts["cut"] == "editor"
    diagram = opts["layout"] == "diagram"
    approved = {}
    if edited:
        reference = cues["editor"]
        check(plan.get("editorSha256") == reference["sha256"], "Wrong editor cut")
        if "frameClock" in reference:
            grid = reference["frameClock"]
            check(
                type(grid) is dict and set(grid) == {"fps", "frames"}
                and type(grid["fps"]) is list and len(grid["fps"]) == 2
                and all(type(x) is int and 1 <= x <= 2**53 - 1 for x in [*grid["fps"], grid["frames"]]),
                "Invalid editor frame clock",
            )
            num, den = grid["fps"]
            tick_ms = 1000 * den / num
            check(
                1 <= num / den <= 240 and abs(grid["frames"] * tick_ms - reference["durationMs"]) <= .500001,
                "Invalid editor frame clock",
            )
        last_frame = last_ms = 0
        for item in reference["clips"]:
            key = (item["point"], item["fromMs"], item["toMs"])
            check(
                key not in approved
                and last_ms <= item["inMs"] < item["outMs"] <= reference["durationMs"]
                and item["outMs"] - item["inMs"] == key[2] - key[1],
                "Invalid editor interval",
            )
            last_ms = item["outMs"]
            if grid:
                start, stop = item.get("inFrame"), item.get("outFrame")
                check(
                    type(start) is int and type(stop) is int and last_frame <= start < stop <= grid["frames"]
                    and abs(start * tick_ms - item["inMs"]) <= tick_ms / 2 + 1
                    and abs(stop * tick_ms - item["outMs"]) <= tick_ms / 2 + 2,
                    "Invalid editor frame interval",
                )
                last_frame = stop
            else:
                check("inFrame" not in item and "outFrame" not in item, "Unexpected editor frames")
            approved[key] = item
    else:
        check(plan.get("editorSha256") is None, "Unexpected editor movie")
    # Count contact events separately from the browser's totals. Neither a
    # missing camera nor an optional projection counts as an observed track.
    observations = {}
    marks = repair_rows(plan, opts)
    recovered = 0
    provenance = []
    unnumbered = tracks = projected = contacts = 0
    for n in range(opts["first"], opts["last"] + 1):
        point = data["points"][n - 1]
        row = cues["points"][n - 1] if cues and n <= len(cues["points"]) else {}
        cues_by_id = {s["shotId"]: s for s in row.get("shots", [])}
        shots = point["shots"]
        if "opening" in row:
            unnumbered += 1
            opening = row["opening"]
            shots = [opening["shot"], *shots]
            cues_by_id[opening["shot"]["shotId"]] = opening["cue"]
        observations[n] = []
        for j, shot in enumerate(shots, 1):
            if "contactIndex" in plan:
                provenance.append(
                    dict(
                        point=n,
                        pointId=point["pointId"],
                        shot=j,
                        shotId=shot["shotId"],
                        tMs=shot["tMs"],
                        origin="opening" if j == 1 and "opening" in row else "analysis",
                        clip=None,
                        frame=None,
                    )
                )
            contacts += 1
            samples = (shot.get("track") or {}).get("samples", [])
            arc = (cues_by_id.get(shot["shotId"], {}).get("projection") or {}).get("arc")
            track = len(samples) >= 2 and samples[1][0] - samples[0][0] <= 400
            projection = bool(opts["projections"] and arc and not shot.get("track"))
            tracks += track
            projected += projection
            repair = marks.get((n, j))
            if repair:
                check_repair(repair, point, shots, j, row, cues_by_id.get(shot["shotId"], {}),
                             chart, track or projection)
            added = bool(repair and repair["recovered"])
            recovered += added
            observations[n].append((shot["tMs"], track, projection, added))
    check(all(n in observations and 1 <= j <= len(observations[n]) for n, j in marks),
          "Ball path estimate does not match a shot")
    numbers = []
    in_movie = set()
    timing_clips = included = included_tracks = included_arcs = included_added = timing_hits = 0
    for clip in clips:
        check(isinstance(clip, dict), "Missing clip details")
        n, a, b, offset, count = (clip.get(k) for k in ("point", "fromMs", "toMs", "firstFrame", "frames"))
        check(
            all(type(x) is int for x in (n, a, b, offset, count))
            and opts["first"] <= n <= opts["last"]
            and prior <= a < b
            and offset == total
            and count > 0,
            "Invalid clip order or frame count",
        )
        point = data["points"][n - 1]
        if edited:
            check(
                (n, a, b) in approved and type(clip.get("editStartMs")) is int
                and clip["editStartMs"] == approved[n, a, b]["inMs"],
                "Edited comparison uses a different source interval",
            )
        else:
            check("editStartMs" not in clip, "Unexpected editor clock")
        if grid:
            item = approved[n, a, b]
            check(
                clip.get("editFrames") == [item["inFrame"], item["outFrame"]]
                and all(type(x) is int for x in clip["editFrames"]),
                "Edited comparison uses different pictures",
            )
            edited_frames += item["outFrame"] - item["inFrame"]
        else:
            check("editFrames" not in clip, "Unexpected editor frames")
        extra = cues["points"][n - 1] if cues else {}
        bounds = extra.get("cuts", [[point["startMs"], point["endMs"]]])
        hits = [h for h in observations[n] if a <= h[0] < b]
        timing = clip.get("timing", False)
        check(not diagram or timing is True, "Continuous diagram unexpectedly includes a 3D clip")
        check(
            type(timing) is bool and (not timing or opts.get("retainTiming")), "Unexpected timing-only clip"
        )
        check(
            (point["nearId"] or timing)
            and point["coverage"] != "gap"
            and any(start <= a < b <= stop for start, stop in bounds)
            and hits,
            "Clip outside the chosen source intervals",
        )
        if opts["cut"] == "full":
            check([a, b] in bounds, "Full point changed its source interval")
        included += len(hits)
        in_movie.update((n, h[0]) for h in hits)
        if timing:
            timing_clips += 1
            timing_hits += len(hits)
        else:
            check(any(track or arc or added for _, track, arc, added in hits), "Clip has no supported flight")
            included_tracks += sum(h[1] for h in hits)
            included_arcs += sum(h[2] for h in hits)
            included_added += sum(h[3] for h in hits)
        if grid:
            duration = edited_frames * den * 1000 / (num * opts["speed"])
        else:
            duration += (b - a) / opts["speed"]
        expected = max(1, math.floor(duration * fps / 1000 + 0.5) - total)
        check(count == expected, "Clip clock mismatch")
        prior, total = b, total + count
        if not numbers or numbers[-1] != n:
            numbers.append(n)
    check(total == frames and numbers == plan["pointNumbers"], "Clip manifest disagrees with point plan")
    c = plan.get("coverage")
    fields = (
        "contacts",
        "tracks",
        "projected",
        "missingTrack",
        "missingView",
        "playable",
        "selected",
        "selectedProjections",
        "estimatedEyes",
        "renderedTimingOnly",
    )
    check(
        isinstance(c, dict)
        and all(type(c.get(k)) is int and 0 <= c[k] <= contacts for k in fields)
        and c.get("unnumberedServes", 0) == unnumbered
        and type(c.get("courtOnly", 0)) is int
        and 0 <= c.get("courtOnly", 0) <= c["selected"]
        and (c["estimatedEyes"] == 0 if opts["layout"] in COURT else c.get("courtOnly", 0) == 0)
        and c["contacts"] == contacts == c["tracks"] + c["projected"] + recovered + c["missingTrack"]
        and type(c.get("recovered", 0)) is int and c.get("recovered", 0) == recovered
        and type(c.get("selectedRecovered", 0)) is int and type(c.get("selectedRepairs", 0)) is int
        and 0 <= c.get("selectedRecovered", 0) <= min(recovered, included_added)
        and c.get("selectedRecovered", 0) <= c.get("selectedRepairs", 0) <= min(c["selected"], len(marks))
        and c["tracks"] == tracks
        and c["projected"] == projected
        and c["selected"] + c["renderedTimingOnly"] == included
        and timing_hits <= c["renderedTimingOnly"]
        and (c["renderedTimingOnly"] == included and c["selected"] == 0 if diagram
             else c["renderedTimingOnly"] <= c["missingTrack"] + c["missingView"])
        and c["selectedProjections"] <= included_arcs
        and 0 <= c["selected"] - c["selectedProjections"] - c.get("selectedRecovered", 0) <= included_tracks
        and c["tracks"] + c["projected"] + recovered == c["playable"] + c["missingView"]
        and c.get("timingClips", 0) == timing_clips
        and (
            (empty and c["selected"] == 0)
            or 0 < c["selected"] <= c["playable"]
            or (
                c["selected"] == 0
                and timing_clips > 0
                and timing_clips == len(clips)
                and c["renderedTimingOnly"] >= timing_clips
            )
        )
        and c["estimatedEyes"] <= c["selected"]
        and c["selectedProjections"] <= min(c["selected"], c["projected"])
        and (opts["projections"] or not c["projected"]),
        "Missing or inconsistent replay coverage",
    )
    check_gaps(plan, observations, opts)
    if "review" in plan:
        verify_review(plan["review"], data, observations, in_movie, c, opts)
        excluded = {(r["point"], r["shot"]) for r in plan["review"]}
        visible = [m for key, m in marks.items() if key not in excluded]
        check(len(visible) == c.get("selectedRepairs", 0)
              and sum(m["recovered"] for m in visible) == c.get("selectedRecovered", 0)
              and all((m["point"], m["tMs"]) in in_movie for m in visible), "Inconsistent estimated paths")
    if "contactIndex" in plan:
        verify_index(plan["contactIndex"], provenance, clips, fps, opts["speed"])


def attached_movie(task, local, size):
    """Copy the finished Blob without changing the user's download manager.

    A CDP attachment may share Chromium with another automation client. Its
    download events can belong to that other client. Keep memory bounded
    regardless of movie length, then verify the complete byte digest.
    """
    check(
        type(size) is int
        and size > 0
        and task.evaluate("x => x.file instanceof Blob ? x.file.size : -1") == size,
        "Invalid attached movie size",
    )
    chunk = 2**20
    with local.open("xb") as handle:
        for a in range(0, size, chunk):
            b = min(a + chunk, size)
            fragment = task.evaluate(
                """(x, [a,b]) => new Promise((resolve, reject) => {
              const reader = new FileReader();
              reader.onerror = () => reject(reader.error);
              reader.onload = () => resolve(reader.result.split(',')[1]);
              reader.readAsDataURL(x.file.slice(a,b));
            })""",
                [a, b],
            )
            data = base64.b64decode(fragment, validate=True)
            check(len(data) == b - a, "Incomplete attached movie block")
            handle.write(data)


def isolated_movie(page, task, local):
    with page.expect_download(timeout=60000) as pending:
        link = task.evaluate("""x => {
          const a = document.createElement('a');
          a.href = URL.createObjectURL(x.file); a.download = 'replay.'+(x.receipt.codec==='avc'?'mp4':'webm');
          a.click(); return a.href;
        }""")
    try:
        pending.value.save_as(str(local))
    finally:
        page.evaluate("url => URL.revokeObjectURL(url)", link)


def progress(phase, **values):
    """Keep the single machine-readable success receipt on stdout."""
    print(json.dumps(dict(status="running", phase=phase, **values)), file=sys.stderr, flush=True)


def render_with_progress(page, auth, recording, timeout, *, handoff=False):
    """Observe a render or file verification without leaving globals on a shared tab."""
    job = page.evaluate_handle(
        """([auth, recording, limit, handoff]) => {
          const api = window.tenmulateReplay;
          let expired = false;
          const timer = setTimeout(() => {
            expired = true;
            // A user closing the match may already have discarded this session.
            try { api.cancel(auth); } catch { /* Do not address another session. */ }
          }, limit);
          const operation = handoff ? api.open(auth, recording) : api.render(auth, recording);
          const result = operation.finally(() => clearTimeout(timer));
          // Handle rejection immediately, then rethrow the original browser
          // exception only when the client requests the result.
          let settled = false, wake;
          const finish = () => { settled = true; wake?.(); };
          result.then(finish, finish);
          const poll = async () => {
            if (!settled) await new Promise(resolve => {
              const id = setTimeout(() => { wake = undefined; resolve(); }, 10000);
              wake = () => { clearTimeout(id); resolve(); };
            });
            if (settled) return expired ? {expired: true} : null;
            return api.status().progress ?? {};
          };
          return { result, poll };
        }""",
        [auth, recording, timeout * 1000, handoff],
    )
    try:
        while True:
            update = job.evaluate("job => job.poll()")
            if update is None:
                return job.evaluate_handle("job => job.result")
            if update.get("expired") is True:
                step = "Comparison verification" if handoff else "Replay rendering"
                raise ValueError(
                    f"{step} timed out after {timeout} s. No MP4 was delivered. "
                    "Check available disk space and retry with a longer --timeout, "
                    "or use --first and --last for a shorter test."
                )
            phase = update.get("phase")
            value = update.get("fraction")
            # Only known, non-sensitive fields cross into the local job log.
            if (
                phase in ("opening", "verifying", "rendering", "finalizing", "saving")
                and type(value) in (int, float)
                and 0 <= value <= 1
            ):
                details = {"percent": round(100 * value, 1)}
                pending = update.get("remaining")
                if type(pending) is int and pending >= 0:
                    details["estimatedSecondsLeft"] = pending
                progress(phase, **details)
    finally:
        job.dispose()


def verify_open_tab(page, expected):
    # The header identifies the actual file. A packed match and its
    # internal analysis have distinct digests, both checked at load time.
    digest = expected.get("matchSha256") or expected["sha256"]
    page.wait_for_function(
        """prefix => window.tenmulateReplay?.status().state === 'manual' &&
         document.querySelector('.replay-id')?.textContent.includes(prefix)""",
        arg=digest[:10],
        timeout=20000,
    )


def run_page(page, args, analysis, expected, temp):
    check(trusted(page.url) == trusted(args.site), "Unexpected replay page or redirect")
    try:
        page.wait_for_function("window.tenmulateReplay?.version === 1", timeout=30000)
    except Exception as exc:
        if type(exc).__name__ != "TimeoutError":
            raise
        raise ValueError(
            "This page did not expose the Tenmulate replay API v1. No files were sent. "
            "Use the checked --engine archive or a compatible local build on --site."
        ) from exc
    check(trusted(page.url) == trusted(args.site), "Replay page changed before import")
    check(
        page.evaluate("window.tenmulateReplay.status().state") == "empty",
        "Use the empty match page. Close the previous match or choose an isolated browser.",
    )
    auth = None
    try:
        packed = getattr(args, "match_input", None)
        # New sites verify the same single file as the manual picker. The
        # pinned offline renderer only accepts its two original documents.
        chart = None
        if packed and not args.engine:
            check(page.evaluate("window.tenmulateReplay.describe?.().schema") == "tenmulate-match/v1",
                  "Open the updated Tenmulate match replay page to use match.json")
            _, _, chart, stamp = read_packet(packed)
            check(stamp == args.match_digest, "The match file changed before import")
            request = dict(match=file_handle(page, packed), sha256=stamp)
            expected = dict(expected, matchSha256=stamp, coachingRevision=chart and chart["revision"])
        else:
            request = dict(analysis=file_handle(page, analysis), sha256=expected["sha256"],
                           cues=file_handle(page, args.cues), cuesSha256=expected["cuesSha256"])
        loaded = page.evaluate("request => window.tenmulateReplay.load(request)", request)
        check(
            isinstance(loaded.get("session"), str) and loaded["session"],
            "No browser receipt for the imported file",
        )
        auth = dict(session=loaded["session"], sha256=expected["sha256"])
        receipt(loaded, expected)
        opts = options(args, expected["pointCount"])
        plan = page.evaluate(
            """([auth, opts, inspect]) => {
              const api = window.tenmulateReplay;
              return inspect && typeof api.inspect === 'function' ? api.inspect(auth, opts) : api.configure(auth, opts);
            }""",
            [auth, opts, args.plan_only],
        )
        receipt(
            plan,
            dict(
                **expected,
                session=auth["session"],
                options=opts,
                width=args.width,
                height=args.width * 9 // 16 * (2 if args.layout in STACKED else 1),
                fps=args.fps,
            ),
        )
        check(
            type(plan.get("frames")) is int
            and (
                plan["frames"] > 0 and plan.get("pointNumbers")
                or args.plan_only and plan["frames"] == 0 and plan.get("pointNumbers") == []
            ),
            "No supported points to render for this viewer",
        )
        included = plan["pointNumbers"]
        check(
            isinstance(included, list)
            and included == sorted(set(included))
            and all(type(p) is int and opts["first"] <= p <= opts["last"] for p in included)
            and plan.get("skipped") == opts["last"] - opts["first"] + 1 - len(included),
            "Point range mismatch",
        )
        check(
            math.isclose(plan.get("seconds", 0), plan["frames"] / args.fps, abs_tol=0.00001),
            "Frame plan and output duration disagree",
        )
        body = read_bytes(analysis, analysis=True)
        extra = read_bytes(args.cues) if args.cues else None
        check(
            sha(body) == expected["sha256"] and (not extra or sha(extra) == expected["cuesSha256"]),
            "Local input changed during replay preparation",
        )
        data, cues = parse(body), parse(extra) if extra else None
        if packed and not args.engine:
            receipt(loaded, dict(contactCount=sum(len(p["shots"]) for p in data["points"]) +
                                 sum("opening" in p for p in cues["points"]),
                                 editorSha256=cues.get("editor", {}).get("sha256")))
        verify_plan(plan, data, opts, cues, inspect=args.plan_only, chart=chart)
        if args.require_continuous and not args.plan_only:
            check("gaps" in plan and not plan["gaps"] and not plan["coverage"]["renderedTimingOnly"],
                  "Unverified or missing flight in the selected clips. Check --plan-only gaps and review.")
        if args.open:
            review = render_with_progress(
                page, auth, file_handle(page, args.recording), args.timeout, handoff=True
            )
            try:
                attached = review.json_value()
            finally:
                review.dispose()
            auth = None  # The page now belongs to the person reviewing the match.
            recording_digest = plan.get("editorSha256") or expected["recordingSha256"]
            receipt(
                attached,
                dict(
                    opened=True,
                    rendered=False,
                    sha256=expected["sha256"],
                    attachedSha256=recording_digest if args.layout in STACKED else None,
                ),
            )
            plan["attachedSha256"] = attached["attachedSha256"]
            verify_open_tab(page, expected)
        if args.plan_only or args.open:
            return None, {k: v for k, v in plan.items() if k != "session"}
        print(
            json.dumps(
                dict(
                    points=plan["pointNumbers"],
                    frames=plan["frames"],
                    skipped=plan.get("skipped"),
                    fps=plan["fps"],
                    coverage=plan["coverage"],
                )
            ),
            file=sys.stderr,
            flush=True,
        )
        # Keep the File in the page. Transport only the receipt until the
        # completed job is bound to this plan.
        task = render_with_progress(page, auth, file_handle(page, args.recording), args.timeout)
        done = task.evaluate("x => x.receipt")
        edited = args.cut == "editor"
        receipt(
            done,
            dict(
                **plan,
                verifiedOriginal=args.layout in STACKED and not edited,
                verifiedEdit=args.layout in STACKED and edited,
            ),
        )
        check(
            done.get("codec") in ("avc", "vp9", "vp8")
            and done.get("bytes", 0) > 0
            and SHA.fullmatch(done.get("movieSha256", "")),
            "Missing encoded movie or render checksum",
        )
        local = temp / ("capture.mp4" if done["codec"] == "avc" else "capture.webm")
        progress("transferring", bytes=done["bytes"])
        if args.attach:
            attached_movie(task, local, done["bytes"])
        else:
            isolated_movie(page, task, local)
        check(
            local.is_file()
            and local.stat().st_size == done["bytes"]
            and identity(local)["sha256"] == done["movieSha256"],
            "Download was incomplete or changed",
        )
        return local, {k: v for k, v in done.items() if k != "session"}
    finally:
        if auth and not page.is_closed():
            try:
                page.evaluate("auth => window.tenmulateReplay?.release(auth)", auth)
            except Exception as exc:
                print("Replay cleanup needs attention: " + str(exc)[:140], file=sys.stderr)


def capture(args, analysis, expected, temp):
    from playwright.sync_api import sync_playwright

    site = trusted(args.site)
    with sync_playwright() as pw:
        if args.attach:
            browser = pw.chromium.connect_over_cdp(trusted(args.attach, browser=True), no_defaults=True)
            candidates = [p for c in browser.contexts for p in c.pages if p.url.rstrip("/") == site]
            check(len(candidates) == 1, "Open exactly one empty match page in the designated browser")
            page = candidates[0]
            page.bring_to_front()
            return run_page(page, args, analysis, expected, temp)
        browser = pw.chromium.launch(
            headless=not args.show,
            executable_path=args.chromium,
            # With software WebGL, keep video and diagram compositing on the CPU.
            args=["--enable-unsafe-swiftshader", "--disable-accelerated-2d-canvas"]
            if args.software_gl
            else [],
        )
        try:
            ctx = browser.new_context(
                accept_downloads=True, service_workers="block", viewport={"width": 1440, "height": 900}
            )
            origin = site.rsplit("/", 1)[0] + "/"

            def allow(route):
                if args.engine:
                    return engine_request(route, origin, args.engine_assets)
                url = route.request.url
                if route.request.method == "GET" and url.startswith(origin):
                    return route.continue_()
                return route.abort()

            ctx.route("**/*", allow)
            if args.engine:
                ctx.set_offline(True)
            page = ctx.new_page()
            page.goto(site, wait_until="domcontentloaded")
            return run_page(page, args, analysis, expected, temp)
        finally:
            browser.close()


def complete_edit(editor, result):
    """A full, normal-speed approved movie can keep the exact AAC packets and edit list."""
    grid = editor.get("frameClock")
    clips = result["clips"]
    if not grid or not clips or result["options"]["speed"] != 1 or len(clips) != len(editor["clips"]):
        return False
    num, den = grid["fps"]
    if abs(result["frames"] / result["fps"] - grid["frames"] * den / num) > .001:
        return False
    prior_frame = prior_ms = 0
    for clip, ref in zip(clips, editor["clips"]):
        if (
            clip.get("editFrames") != [ref["inFrame"], ref["outFrame"]]
            or prior_frame != ref["inFrame"]
            or abs(ref["inMs"] - prior_ms) > 1
        ):
            return False
        prior_frame, prior_ms = ref["outFrame"], ref["outMs"]
    return prior_frame == grid["frames"] and abs(prior_ms - editor["durationMs"]) <= 1


def approved_audio(args, result):
    """Read only the local file already bound to this exact cut and receipt."""
    if not args.audio or args.cut != "editor" or not result.get("verifiedEdit"):
        return None
    extra = read_bytes(args.cues)
    check(sha(extra) == result["cuesSha256"], "Editor cues changed during export")
    editor = parse(extra)["editor"]
    if not complete_edit(editor, result):
        return None
    movie = safe_path(args.recording)
    check(identity(movie)["sha256"] == editor["sha256"] == result["editorSha256"], "Editor MP4 changed")
    tracks = [s for s in metadata(movie)["streams"] if s["codec_type"] == "audio"]
    check(len(tracks) == 1 and tracks[0]["codec_name"] == "aac", "Expected approved AAC audio")
    return movie


def portable_movie(path, result, audio, *, approved=None):
    """Normalize canvas output, preserving frame times. Never use this for an original camera file."""
    try:
        streams = metadata(path)["streams"]
    except subprocess.CalledProcessError as exc:
        raise ValueError("Cannot inspect the downloaded replay") from exc
    videos = [s for s in streams if s["codec_type"] == "video"]
    sound = [s for s in streams if s["codec_type"] == "audio"]
    check(len(videos) == 1 and len(sound) == int(audio), "Unexpected browser movie streams")
    v = videos[0]
    check(
        v["codec_name"] == {"avc": "h264", "vp8": "vp8", "vp9": "vp9"}[result["codec"]]
        and v.get("pix_fmt") in ("yuv420p", "yuvj420p")
        and (v["width"], v["height"]) == (result["width"], result["height"]),
        "Browser codec or dimensions disagree with the render receipt",
    )
    tags = {k: v.get(k) for k in SDR}
    ready = tags == SDR and v["pix_fmt"] == "yuv420p" and result["codec"] == "avc"
    if ready and not approved:
        return path, dict(method="original-avc", input=tags)

    # WebCodecs can emit full-range AVC with the canvas sRGB transfer function.
    # Some WebM encoders omit tags. Only assume sRGB on this known canvas path.
    matrix = tags["color_space"] or "bt709"
    transfer = tags["color_transfer"] or "iec61966-2-1"
    primaries = tags["color_primaries"] or "bt709"
    span = tags["color_range"] or ("pc" if v["pix_fmt"] == "yuvj420p" else "tv")
    check(
        matrix in ("bt709", "smpte170m", "bt470bg")
        and transfer in ("bt709", "smpte170m", "iec61966-2-1")
        and primaries in ("bt709", "smpte170m", "bt470bg")
        and span in ("pc", "tv"),
        "Unexpected browser canvas color. Check the renderer before conversion.",
    )
    converted = path.parent / "final.mp4"
    transform = (
        f"zscale=min={matrix}:tin={transfer}:pin={primaries}:rin={span}:"
        "t=bt709:m=bt709:p=bt709:r=limited:d=error_diffusion,format=yuv420p"
    )
    command = ["ffmpeg", "-v", "error", "-nostdin", "-xerror", "-n", "-i", str(path)]
    if approved:
        command.extend(["-i", str(approved)])
    command.extend(["-map", "0:v:0", "-map", "1:a:0" if approved else "0:a:0?", "-map_metadata", "-1",
                    "-map_chapters", "-1"])
    if ready:
        command.extend(["-c:v", "copy"])
        report = dict(method="original-avc", input=tags)
    else:
        report = dict(method="canvas-to-sdr", input=tags, filter=transform)
        command.extend([
            "-vf",
            transform,
            "-fps_mode",
            "passthrough",
            "-c:v",
            "libx264",
            "-crf",
            "17",
            "-preset",
            "veryfast",
            "-color_range",
            "tv",
            "-colorspace",
            "bt709",
            "-color_trc",
            "bt709",
            "-color_primaries",
            "bt709",
        ])
    audio_codec = "copy" if approved or sound and sound[0]["codec_name"] == "aac" else "aac"
    command.extend(["-c:a", audio_codec, "-movflags", "+faststart", str(converted)])
    subprocess.run(command, check=True)
    if approved:
        check(identity(approved)["sha256"] == result["editorSha256"], "Editor MP4 changed")
        report["audio"] = "approved-aac"
    return converted, report


def match_details(args):
    if not getattr(args, "match_input", None):
        return {}
    extra = dict(matchFile=str(args.match_input), matchSha256=args.match_digest)
    if hasattr(args, "source_review"):
        extra["sourceReview"] = args.source_review
    return extra


def deliver(args):
    if args.project and not args.cues:
        with tempfile.TemporaryDirectory() as temp:
            local = argparse.Namespace(**vars(args))
            local.cues = Path(temp) / "cues.json"
            return deliver(local)
    if args.replay:
        check(not any((args.cues, args.cues_sha256, args.sha256, args.replay_file)),
              "The match file already binds analysis and cues. Omit separate files and hashes")
        body, cues, _, stamp = read_packet(args.replay)
        with tempfile.TemporaryDirectory() as temp:
            local = argparse.Namespace(**vars(args))
            local.replay = None
            local.match_input, local.match_digest = args.replay, stamp
            local.analysis, local.cues = Path(temp) / "analysis.json", Path(temp) / "cues.json"
            local.sha256, local.cues_sha256 = sha(body), sha(cues)
            local.analysis.write_bytes(body)
            local.cues.write_bytes(cues)
            # Use the full existing analysis, evidence, movie and receipt checks.
            return deliver(local)
    options(args, args.last or 1)
    if args.engine:
        check(not (args.attach or args.open), "--engine requires an isolated browser")
        check(not args.video_below and args.tracking <= 1 and all(x is None for x in
              (args.ball_focus, args.opponent_focus, args.target_focus, args.split_step, args.footwork)),
              "These camera and stack settings require the current site. Omit the legacy --engine.")
        args.engine_assets = read_engine(args.engine)
        args.site = VIRTUAL_SITE
    trusted(args.site)
    if args.attach:
        trusted(args.attach, browser=True)
    check(1 <= args.timeout <= 86_400, "Use a render timeout from 1 to 86400 seconds")
    check(not args.audio or args.speed == 1, "Keep 1x speed when preserving original audio")
    if args.open or args.plan_only:
        check(not args.output, "Omit the MP4 path for review or planning. No video will be written.")
        check(not args.open or args.attach, "--open requires --attach to keep the interactive page open")
        analysis, expected = inputs(args)
        _, plan = capture(args, analysis, expected, None)
        preview = dict(schema="tenmulate-replay-plan/v1", plan=plan, rendered=False, opened=args.open)
        if args.engine:
            preview["engineSha256"] = ENGINE_SHA256
        return dict(**preview, **match_details(args))
    check(args.output, "Choose a new MP4 output path or use --plan-only")
    output = safe_path(args.output)
    # Keep the reusable match JSON unambiguous in the delivery folder.
    # Preserve the old receipt location for clients using standalone analysis.
    bundled = bool(args.project or getattr(args, "match_input", None))
    report = (safe_path(output.parent / ".tenmulate" / (output.name + ".receipt.json"))
              if bundled else output.with_suffix(".replay.json"))
    check(
        output.suffix.lower() == ".mp4" and not output.exists() and not report.exists(),
        "Choose a new MP4 and receipt filename",
    )
    analysis, expected = inputs(args)
    output.parent.mkdir(parents=True, exist_ok=True)
    report.parent.mkdir(mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        folder = Path(tmp)
        path, result = capture(args, analysis, expected, folder)
        progress("preparing-mp4", frames=result["frames"])
        path, conversion = portable_movie(path, result, args.audio, approved=approved_audio(args, result))
        progress("checking-mp4", frames=result["frames"])
        verify_movie(
            path,
            frames=result["frames"],
            fps=result["fps"],
            width=result["width"],
            height=result["height"],
            audio=args.audio,
        )
        file = publish_movie(path, output)
        proof = dict(
            schema="tenmulate-replay-delivery/v1",
            render=result,
            movie=file,
            verifiedDecode=True,
            conversion=conversion,
            outputColor=SDR,
        )
        if args.engine:
            proof["engineSha256"] = ENGINE_SHA256
        with report.open("x", encoding="utf-8") as handle:
            json.dump(proof, handle, indent=2, allow_nan=False)
        return dict(**proof, path=str(output), receipt=str(report), **match_details(args))


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path, nargs="?")
    action = p.add_mutually_exclusive_group()
    action.add_argument(
        "--plan-only", action="store_true", help="Check coverage and source cuts without encoding"
    )
    action.add_argument(
        "--open",
        action="store_true",
        help="Use --attach to hand a verified interactive review to the user. No movie.",
    )
    p.add_argument("--require-continuous", action="store_true",
                   help="Stop before open/render for missing paths in retained play. Inspect --plan-only first")
    p.add_argument(
        "--no-continuity", action="store_true", help="Compare with the original unfilled ball tracks"
    )
    p.add_argument(
        "--projections", action="store_true", help="Opt into labelled, lower-confidence drawing estimates"
    )
    p.add_argument(
        "--retain-timing",
        action="store_true",
        help="Keep timed comparison footage with a diagram when a 3D view is missing",
    )
    origin = p.add_mutually_exclusive_group(required=True)
    origin.add_argument("--project", type=Path)
    origin.add_argument("--analysis", type=Path)
    origin.add_argument("--match", "--replay", dest="replay", type=Path, help="One match.json from coach.py match-export")
    p.add_argument("--match-file", "--replay-file", dest="replay_file", type=Path, help="Path for match.json with --project")
    p.add_argument("--series", type=Path)
    p.add_argument("--selection", type=Path)
    p.add_argument("--previous")
    p.add_argument("--sha256", help="Otherwise read the analysis.sha256 from match-export")
    p.add_argument("--kit", type=Path, default=os.environ.get("TENNIS_MATCH_KIT"),
                   help="Reviewed local Tenmulate collaboration/match folder (or TENNIS_MATCH_KIT)")
    p.add_argument("--cues", type=Path)
    p.add_argument("--cues-sha256")
    p.add_argument("--viewer", required=True)
    p.add_argument("--venue", choices=VENUES, help="Court appearance for this visit or render only")
    p.add_argument("--layout", default="pov", choices=("pov", "comparison", *COURT, "diagram"))
    p.add_argument(
        "--orbit",
        type=float,
        nargs=5,
        metavar=("X", "Z", "AZIMUTH", "ELEVATION", "RADIUS"),
        help="3D court only. Target x/z in metres, angles in degrees, radius in metres",
    )
    p.add_argument(
        "--court-fov",
        type=float,
        help="Fixed horizontal lens in degrees (35 to 135) for --orbit. Omit for venue defaults.",
    )
    p.add_argument(
        "--recording", type=Path, help="Exact original for comparison, or bound MP4 for --cut editor"
    )
    p.add_argument(
        "--edited-video", type=Path, help="With --project --cut editor, bind and use this verified MP4"
    )
    p.add_argument("--edit-receipt", type=Path, help="Editor export.json if outside the MP4 folder")
    p.add_argument("--audio", action="store_true", help="Keep verified recording audio at 1x in comparison")
    p.add_argument("--width", type=int, choices=(640, 960, 1280, 1920), default=960)
    p.add_argument("--fps", type=int, choices=(30, 60), default=30)
    p.add_argument("--first", type=int, default=1)
    p.add_argument("--last", type=int)
    p.add_argument("--no-guide", action="store_true")
    p.add_argument("--cut", choices=("full", "compact", "highlights", "editor"), default="compact")
    p.add_argument("--lead-ms", type=int, default=850)
    p.add_argument("--tail-ms", type=int, default=650)
    p.add_argument("--speed", type=float, default=1)
    p.add_argument("--min-shots", type=int, default=1)
    p.add_argument("--actor", choices=("both", "viewer", "opponent"), default="both")
    p.add_argument(
        "--stroke",
        choices=("all", "serve", "return", "forehand", "backhand", "volley", "overhead"),
        default="all",
    )
    p.add_argument("--eye-height", type=float, default=1.64)
    p.add_argument("--setback", type=float, default=0.86)
    p.add_argument("--fov", type=float, default=0, help="Horizontal degrees. 0 for adaptive.")
    p.add_argument("--tracking", type=float, default=1, help="Head response, 0 to 1.25 (default 1)")
    for name in ("ball-focus", "opponent-focus", "target-focus"):
        p.add_argument("--" + name, type=float, help="Relative first-person attention, 0 to 2 (default 1)")
    for name in ("split-step", "footwork"):
        p.add_argument("--" + name, type=float, help="First-person movement, 0 to 1 (default 0.25, use 0 to disable)")
    p.add_argument("--video-below", action="store_true", help="Stack the match video below the replay")
    engine = p.add_mutually_exclusive_group()
    engine.add_argument("--site", default=SITE)
    engine.add_argument(
        "--engine", type=Path, help="Checked Tenmulate .tgz for offline planning or rendering in isolation"
    )
    p.add_argument("--chromium", default=os.environ.get("TENNIS_CHROMIUM"))
    p.add_argument(
        "--attach", help="Explicit local CDP endpoint for a browser already on the empty match page"
    )
    p.add_argument("--show", action="store_true")
    p.add_argument(
        "--software-gl", action="store_true", help="Use software WebGL in an isolated testing browser"
    )
    p.add_argument("--timeout", type=int, default=7200, help="Browser render or handoff limit in seconds (1–86400)")
    return p


if __name__ == "__main__":
    cli = parser()
    try:
        print(json.dumps(deliver(cli.parse_args()), ensure_ascii=False, allow_nan=False))
    except (ValueError, OSError, KeyError, TypeError, ImportError, subprocess.SubprocessError) as error:
        cli.error(str(error))
    except Exception as error:
        if error.__class__.__module__.startswith("playwright."):
            cli.error(
                "Replay browser did not deliver a verified movie. Check the site version and browser. "
                + str(error)[:500]
            )
        raise
