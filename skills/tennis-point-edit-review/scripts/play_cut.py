"""Output-only cuts. Keep the master timeline, review, ledger and coaching binding intact."""

from collections import defaultdict
from fractions import Fraction
import math
from pathlib import Path

from coach_record import digest, last_observation, load, validate
from endpoint_audit import audit
from local_model import Conflict, duration, read, review_payload
from serve_event_audit import audit_attempts


def prepare(store, project, args, *, endpoints=None):
    """Build a new render projection each time, even when the user has a preview open."""
    record = load(store, project)
    if record["stale"]:
        raise Conflict("Edit or review changed. Reconcile shot evidence before removing serve attempts.")
    if not record["record"]["shots"]:
        raise ValueError("Review the actual serve contacts in Coach first, or choose the original edit")
    selected = set(args["clipIds"])
    evidence = {}
    if endpoints:
        document = read(endpoints)
        result = audit(project, document, Path(endpoints).parent)
        if not result["checksPassed"]:
            raise ValueError("Recheck endpoint evidence: " + str(result["findings"][0]))
        evidence = {r["clipId"]: r for r in document["records"] if r["status"] == "verified"}
    projection = plan(project, record["record"], selected, args["leadMs"], args["tailMs"], evidence)
    projection["coachRevision"] = record["revision"]
    projection["key"] = digest([project["revision"], args["clipIds"], record["revision"], projection])
    return projection


def retained_serve(events):
    serving = [s for s in events if s["stroke"] == "serve"]
    # Common for club footage beginning mid-game. A directly linked,
    # reviewed return can identify a live serve without numbering it.
    # Remove preparation only. Never infer or drop another attempt.
    if (
        len(serving) == 1
        and len(events) > 1
        and serving[0] is events[0]
        and serving[0].get("attempt") is None
    ):
        hit, reply = events[:2]
        if (
            hit["result"] == "in"
            and reply["phase"] == "return"
            and reply.get("replyTo") == hit["id"]
            and reply["player"] != hit["player"]
            and reply["end"] != hit["end"]
            and reply["viewId"] == hit["viewId"]
            and reply.get("clock") == "source"
            and reply.get("clockEvidence")
            and reply["confidence"] in ("high", "medium")
            and last_observation(hit) <= reply["t"]
        ):
            return hit, []
    if (
        not serving
        or serving != events[: len(serving)]
        or len({s["player"] for s in serving}) != 1
        or any(s["result"] == "unknown" or not s.get("attempt") for s in serving)
    ):
        return None
    try:
        audited = audit_attempts(
            [
                dict(
                    eventId=s["id"],
                    kind="serve",
                    outcome="in" if s["result"] in ("ace", "winner") else s["result"],
                )
                for s in serving
            ],
            serving[0]["attempt"],
        )
    except ValueError:
        return None
    if (
        not audited[-1]["serviceSequenceEnded"]
        or any(s["attempt"] != a["serveNumber"] for s, a in zip(serving, audited))
        or (serving[-1]["result"] in ("ace", "winner", "fault") and len(serving) != len(events))
    ):
        return None
    return serving[-1], serving[:-1]


def plan(project, record, selected, lead_ms, tail_ms, endpoints=None):
    validate(record, project)
    if any(type(x) is not int or not 0 <= x <= 10000 for x in (lead_ms, tail_ms)):
        raise ValueError("Lead and tail must be 0 to 10000 milliseconds")
    fps = Fraction(str(project["fps"]))
    views = {v["id"]: v["assetId"] for v in record["views"]}
    calls = {r["pointId"]: r for r in review_payload(project)["rows"]}
    events, groups, windows, review, omitted = defaultdict(list), defaultdict(list), {}, [], []
    tails = 0
    unknown = []
    for clip in project["clips"]:
        if clip.get("kind") != "hold" and clip.get("pointId"):
            groups[clip["pointId"]].append(clip)
    for s in record["shots"]:
        if s["status"] != "excluded":
            events[s["pointId"]].append(s)
    for pid, clips in groups.items():
        if not any(c["id"] in selected for c in clips):
            continue
        shots = sorted(events[pid], key=lambda s: s["t"])
        assets = {c["assetId"] for c in clips}
        call = calls.get(pid, {})
        serve = retained_serve(shots)
        if (
            len(assets) != 1
            or any(c["id"] not in selected for c in clips)
            or any(c["outFrame"] > d["inFrame"] for c, d in zip(clips, clips[1:]))
            or not serve
            or call.get("countsTowardScore") is False
            or any(
                views[s["viewId"]] not in assets or s.get("gap") or s["status"] != "reviewed" for s in shots
            )
            or any(
                s.get("clock") != "source"
                or not s.get("clockEvidence")
                or s.get("confidence") not in ("high", "medium")
                for s in shots
                if s["stroke"] == "serve"
            )
        ):
            review.append(pid)
            continue
        kept, skipped = serve
        if kept.get("attempt") is None:
            if not any(
                c["inFrame"] <= kept["t"] * fps < shots[1]["t"] * fps < c["outFrame"] for c in clips
            ):
                review.append(pid)
                continue
        if (
            call.get("status") == "resolved"
            and kept["result"] == "fault"
            and (call["scoringPlayerId"] == kept["player"] or call.get("doubleFaultConfirmed") is False)
        ):
            raise ValueError("Second fault conflicts with the adopted ledger at " + pid)
        # Protect every frame of the chosen contact's timing bracket. The
        # pre-roll must also start after the last discarded attempt's evidence.
        first = math.floor((Fraction(str(kept["t"])) - Fraction(str(kept.get("timingError", 0)))) * fps)
        after = (
            (
                math.floor(
                    (
                        Fraction(str(last_observation(skipped[-1])))
                        + Fraction(str(skipped[-1].get("timingError", 0)))
                    )
                    * fps
                )
                + 1
            )
            if skipped
            else 0
        )
        if first < after or not any(c["inFrame"] <= first < c["outFrame"] for c in clips):
            review.append(pid)
            continue
        start = max(after, first - math.ceil(fps * lead_ms / 1000))
        if skipped:
            # Never keep a fragment of a discarded attempt in an earlier
            # edit interval merely to make up the requested pre-roll.
            start = max(start, next(c["inFrame"] for c in clips if c["inFrame"] <= first < c["outFrame"]))
        last = clips[-1]["outFrame"]
        proof = (endpoints or {}).get(clips[-1]["id"])
        if proof:
            tails += 1
            # No end shortening without a verified dead-ball window and a
            # checked forward look. A final contact alone says nothing about it.
            origin = Fraction(str(proof["binding"]["originSeconds"]))
            keep = max(
                Fraction(str(proof["retainThroughSeconds"])) - origin,
                Fraction(str(proof["endWindowSeconds"][1])) - origin + Fraction(tail_ms, 1000),
                Fraction(str(last_observation(shots[-1]))) + Fraction(str(shots[-1].get("timingError", 0))),
            )
            last = min(last, math.floor(keep * fps) + 1)
        for c in clips:
            left, right = max(start, c["inFrame"]), min(last, c["outFrame"])
            windows[c["id"]] = [left, right] if left < right else None
        omitted.extend(s["id"] for s in skipped)
        if kept.get("attempt") is None:
            unknown.append(kept["id"])
    if not windows:
        raise ValueError(
            "No complete reviewed serve sequence in this selection. Keep the original edit or review the contacts."
        )
    frames = 0
    for clip in project["clips"]:
        cid = clip["id"]
        if cid in selected:
            if cid not in windows:
                frames += duration(clip)
            elif windows[cid]:
                frames += windows[cid][1] - windows[cid][0]
    removed = sum(duration(c) for c in project["clips"] if c["id"] in selected) - frames
    return dict(
        windows=windows,
        keptUnchanged=review,
        omittedAttempts=omitted,
        frames=frames,
        removedFrames=removed,
        leadMs=lead_ms,
        tailMs=tail_ms,
        verifiedTails=tails,
        **({"unnumberedServes": unknown} if unknown else {}),
    )


def apply(project, selected, projection=None):
    """Ranges always use the unmodified master clock, including omitted material."""
    windows = (projection or {}).get("windows", {})
    clips, ranges, shifts = [], [], {}
    master = output = 0
    for c in project["clips"]:
        cid = c["id"]
        at = master
        master += duration(c)
        if cid not in selected or cid in windows and not windows[cid]:
            continue
        clip = dict(c)
        if cid in windows:
            clip["inFrame"], clip["outFrame"] = windows[cid]
            if not c["inFrame"] <= clip["inFrame"] < clip["outFrame"] <= c["outFrame"]:
                raise ValueError("Invalid cut window")
        shift = clip["inFrame"] - c["inFrame"]
        n = duration(clip)
        shifts[cid] = shift
        ranges.append(
            dict(
                clipId=cid,
                masterStartFrame=at + shift,
                masterEndFrame=at + shift + n,
                exportStartFrame=output,
                exportEndFrame=output + n,
            )
        )
        output += n
        clips.append(clip)
    if not clips or projection and output != projection["frames"]:
        raise ValueError("Refresh the cut plan before rendering")
    overlays = []
    for o in project.get("overlays", []):
        cid = o["clipId"]
        if cid not in shifts:
            continue
        if cid in windows and o.get("anchor", "clip") == "clip":
            start = max(0, o["startFrame"] - shifts[cid])
            end = min(windows[cid][1] - windows[cid][0], o["endFrame"] - shifts[cid])
            if start >= end:
                continue
            o = {**o, "startFrame": start, "endFrame": end}
        overlays.append(o)
    return {**project, "clips": clips, "overlays": overlays}, ranges, output, master
