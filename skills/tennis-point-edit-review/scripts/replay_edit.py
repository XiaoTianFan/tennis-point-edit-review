"""Translate an approved editor MP4 into optional, path-free comparison ranges.

The analysis and coach clocks stay on the verified original throughout.
Only the image and sound reader for an explicit editor cut uses the second clock.
"""

from fractions import Fraction

from coach_exchange_clock import ms
from coach_record import check, digest
from job_workspace import safe_path
from local_render import nearest
from media_probe import identity
from play_cut import apply


def verified_cut(project, coach_revision, plan, clock, movie, receipt=None):
    """Only open paths chosen locally. Never follow a filename stored in a report."""
    from coach_exchange_series import parse, read_bytes

    video = safe_path(movie)
    report_path = safe_path(receipt or video.with_name("export.json"))
    snapshot_path = report_path.with_name("project-snapshot.json")
    stamp = identity(video)
    report_body, snapshot_body = read_bytes(report_path), read_bytes(snapshot_path)
    report = parse(report_body)
    check(
        video.suffix.lower() == ".mp4"
        and report.get("state") == "complete"
        and report.get("userRequested") is True
        and report.get("verifiedDecode") is True
        and stamp["sha256"] == report.get("sha256")
        and stamp["size"] == report.get("bytes"),
        "Choose the exact verified editor MP4 and its completed export.json",
    )
    check(
        report["revision"] == project["revision"] and digest(parse(snapshot_body)) == digest(project),
        "The movie belongs to another edit or review revision",
    )
    original = report["originals"]
    check(
        len(original) == 1 and all(original[0][k] == clock.recording[k] for k in ("size", "sha256")),
        "The edited movie uses a different original",
    )
    settings = report["settings"]
    projection = report.get("playCut")
    ids = settings["clipIds"]
    check(
        isinstance(ids, list)
        and ids
        and len(ids) == len(set(ids))
        and set(ids) <= {c["id"] for c in project["clips"]}
        and (settings.get("cut") == "play") == bool(projection),
        "Invalid editor selection",
    )
    if projection:
        unsigned = {k: v for k, v in projection.items() if k != "key"}
        check(
            projection["coachRevision"] == coach_revision
            and projection["key"] == digest([project["revision"], ids, coach_revision, unsigned]),
            "The play cut has changed. Recheck the approved version",
        )
    edited, ranges, frames, master = apply(project, set(ids), projection)
    rate = clock.fps
    out = Fraction(str(settings["fps"]))
    check(
        1 <= out <= 240
        and len(ranges) <= 20000
        and ranges == report["ranges"]
        and frames == report["timelineFrames"]
        and master == report["fullTimelineFrames"]
        and report["frames"] == max(1, nearest(frames * out / rate)),
        "The editor movie clock does not match the approved ranges",
    )
    # Stay on the normalized edit grid inside a clip. The original PTS
    # brackets may differ by a fraction of a picture for VFR footage.
    duration = ms(report["frames"] / out)
    check(
        0 < duration <= 86400000 and abs(report["durationSeconds"] * 1000 - duration) <= 1,
        "Check the editor movie duration",
    )
    selected = {cid: i for i, row in enumerate(plan["points"]) for cid in row["clips"]}
    mapped = []
    last = last_frame = 0
    for c, r in zip(edited["clips"], ranges, strict=True):
        i = selected.get(c["id"])
        if i is None or c.get("kind") == "hold":
            continue
        left, right = c["inFrame"], c["outFrame"]
        actual = (clock.boundary(left), clock.boundary(right))
        nominal = (ms(clock.offset + left / rate), ms(clock.offset + right / rate))
        check(
            max(abs(x - y) for x, y in zip(actual, nominal)) <= min(80, 2 + 1000 / rate),
            "A source timestamp gap crosses the editor cut. Use the original video",
        )
        a, b = max(actual[0], nominal[0]), min(actual[1], nominal[1])
        start = ms(r["exportStartFrame"] / rate) + a - nominal[0]
        stop = min(duration, ms(r["exportEndFrame"] / rate) - (nominal[1] - b))
        length = min(stop - start, b - a)
        check(
            a >= last and length > 0 and 0 <= start < stop <= duration,
            "Use a chronological edit with positive live intervals",
        )
        # The encoder chooses the last input whose rounded output timestamp
        # is <= the output tick. Reproduce that boundary on the exact edit
        # grid. Milliseconds alone can put the prior scoreboard on a new shot.
        first = nearest((r["exportStartFrame"] / rate + Fraction(a - nominal[0], 1000)) * out)
        end = nearest((r["exportEndFrame"] / rate - Fraction(nominal[1] - b, 1000)) * out)
        check(
            last_frame <= first < end <= report["frames"],
            "No editor picture in this interval. Review the cut or use a higher output frame rate",
        )
        last, last_frame = a + length, end
        mapped.append(dict(
            point=i + 1, fromMs=a, toMs=last, inMs=start, outMs=start + length,
            inFrame=first, outFrame=end,
        ))
    check(mapped, "The verified edit contains no selected live intervals")
    grid = dict(fps=[out.numerator, out.denominator], frames=report["frames"])
    return (
        dict(sha256=stamp["sha256"], size=stamp["size"], durationMs=duration, clips=mapped, frameClock=grid),
        stamp,
        [(report_path, report_body), (snapshot_path, snapshot_body)],
    )
