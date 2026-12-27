"""Optional local render inputs. Never add these fields to a shared match attachment."""

import json
import math
from collections import Counter
from fractions import Fraction

from coach_record import check, digest, last_observation

SCHEMA = "tenmulate-replay-cues/v1"
LIMIT = 8 * 1024 * 1024


def extra_flight(shot, following, derived, reply, clock, report):
    """Extend a fit up to, never through, the reply. Reject discontinuous joins."""
    track = shot["track"]
    if not track or not following or shot["result"] != "in":
        return
    rise = derived.get("rise", {})
    path = rise.get("path")
    if (
        not path
        or rise.get("reason") is not None
        or rise.get("stage") != "apex"
        or not reply
        or reply.get("clock") != "source"
        or not reply.get("clockEvidence")
    ):
        return
    first = track["samples"][-1]
    if following["track"]:
        end = following["track"]["samples"][0]
    else:
        # rebound_fit already used the reviewed reply's contact pixel, feet
        # and source time. A missing fit for its *outgoing* path does not
        # invalidate this incoming arc. Do not issue a contact for the reply.
        if not (reply.get("contactPx") and reply.get("feet") and reply.get("status") == "reviewed"
                and following.get("tMs") == clock.event(reply["t"], True)):
            return
        end = [following["tMs"], *path[-1][1:]]
        if (not all(math.isfinite(v) for v in end) or abs(end[1]) > 30 or abs(end[2]) > 50
                or not 0.12 <= end[3] <= 4.5):
            return
    # A valid rising fit may still conflict with the *independent* outgoing
    # contact. Never stretch the fitted points into a synthetic return.
    if (
        first[0] != clock.event(path[0][0], True)
        or end[0] != clock.event(path[-1][0], True)
        or math.dist(path[0][1:], first[1:]) > 0.1
        or math.dist(path[-1][1:], end[1:]) > 0.12
    ):
        report["rejectedJoins"] += 1
        return
    added = []
    for t, x, y, z in path[1:-1]:
        when = clock.event(t, True)
        if when >= end[0]:
            continue
        last = added[-1] if added else first
        if when <= last[0]:
            continue
        if (
            abs(x) > 30
            or abs(y) > 50
            or not 0 <= z <= 60
            or when - last[0] > 400
            or math.dist((x, y, z), last[1:]) > 0.04 + 0.08 * (when - last[0])
        ):
            report["rejectedJoins"] += 1
            return
        added.append([when, round(float(x), 3), round(float(y), 3), round(float(z), 3)])
    if not added or end[0] - added[-1][0] > 80 or len(track["samples"]) + len(added) > 2048:
        report["rejectedJoins"] += 1
        return
    track["samples"].extend(added)
    report["fittedRebounds"] += 1


def shot_cue(s, shot, until, derived, ids, clock, report):
    verified = s.get("clock") == "source" and bool(s.get("clockEvidence"))
    move = s.get("responseMove", {})
    response = None
    if verified and "t" in move:
        when = clock.event(move["t"], True)
        if shot["tMs"] < when < until:
            response = dict(
                tMs=when,
                action=move["action"],
                state=move["state"],
                toward=move.get("toward"),
                direction=move.get("direction"),
            )
            if "timingError" in move:
                response["timingErrorMs"] = math.ceil(Fraction(str(move["timingError"])) * 1000)
            report["responseCues"] += 1
    steps = []
    if verified:
        for mark in derived.get("footwork", []):
            if mark["status"] != "mapped":
                continue
            t = clock.event(mark["t"], True)
            x, y = mark["xy"]
            if shot["tMs"] < t < until and abs(x) <= 30 and abs(y) <= 50:
                steps.append(
                    dict(
                        tMs=t,
                        playerId=ids.player(mark["player"]),
                        kind=mark["kind"],
                        xyM=[round(float(x), 3), round(float(y), 3)],
                    )
                )
        report["supportMarks"] += len(steps)
    speed = s.get("serveSpeed")
    launch = None
    if s["stroke"] == "serve" and speed and speed.get("accepted") is True:
        launch = dict(kph=speed["kph"], method=speed["method"], range=speed.get("range"))
        report["acceptedSpeeds"] += 1
    spin = s["spin"] if s.get("spinBasis") != "tentative" else "unknown"
    hand = s["stroke"]
    if not shot["track"]:
        report["timingOnly"] += 1
    if not shot["feetM"] or not shot["opponentM"]:
        report["missingStances"] += 1
    if hand in ("forehand", "backhand") and shot["confidence"] == "low":
        report["uncertainSides"] += 1
    second = clock.event(s["secondBounce"][0], True) if verified and s.get("secondBounce") else None
    return dict(
        shotId=shot["shotId"],
        phase=s["phase"],
        spin=spin,
        spinBasis=s.get("spinBasis", "inferred") if spin != "unknown" else "unknown",
        sourceClock=verified,
        response=response,
        support=steps,
        launch=launch,
        secondBounceMs=second
        if second and shot["bounce"] and shot["bounce"]["tMs"] < second < until
        else None,
    )


def local_opening(point, cuts, reply, by_id, derived, ids, clock, report):
    """An observed serve with unknown ordinal may precede a linked first return.

    Never issue a shared shot identity or fill in the attempt, score or coverage.
    Both contacts and all observations must belong to the same retained cut.
    """
    from coach_exchange import contact

    if (
        point["coverage"] != "partial"
        or not point["nearId"]
        or not point["serverId"]
        or not reply
        or reply["phase"] != "return"
        or len(point["shots"]) >= 512
    ):
        return
    serve = by_id.get(reply.get("replyTo"))
    if (
        not serve
        or serve["stroke"] != "serve"
        or serve.get("attempt") is not None
        or serve["result"] != "in"
        or serve.get("confidence") not in ("medium", "high")
        or serve.get("form", "unknown") != "unknown"
        or serve.get("secondBounce")
        or serve["viewId"] != reply["viewId"]
        or serve["pointId"] != reply["pointId"]
        or serve["end"] == reply["end"]
        or ids.player(serve["player"]) != point["serverId"]
        or point["shots"][0]["playerId"] == point["serverId"]
        or any(
            s.get("gap") or s.get("clock") != "source" or not s.get("clockEvidence") for s in (serve, reply)
        )
    ):
        return
    a, b = cuts[0]
    returned = point["shots"][0]
    if not a <= clock.event(serve["t"], True) < returned["tMs"] < b or last_observation(serve) > reply["t"]:
        return
    row = derived[serve["id"]]
    pid = point["pointId"]
    shot = contact(
        serve, row, clock, point["serverId"], ids, pid, Counter(), detail=True, local_id=pid + "-serve"
    )
    bounce = shot["bounce"]
    if not bounce or not bounce["xyM"] or bounce["tMs"] >= returned["tMs"]:
        return
    sign = -1 if point["serverId"] == point["nearId"] else 1
    x, y = bounce["xyM"]
    if y * sign >= 0 or abs(x) > 4.4 or abs(y) > 6.7:
        return
    if shot["track"]:
        samples = shot["track"]["samples"]
        if (
            len(samples) > 2048
            or any(b[0] - a[0] > 400 for a, b in zip(samples, samples[1:]))
            or samples[0][2] * sign <= 0
        ):
            return
        extra_flight(shot, returned, row, reply, clock, report)
    elif (
        row.get("bounceStatus") != "mapped"
        or row.get("feetStatus") == "conflict"
        or serve.get("netTouch") in ("cord", "possibleCord")
        or serve.get("miss") == "net"
        or reply.get("confidence") not in ("high", "medium")
    ):
        return
    cue = shot_cue(serve, shot, returned["tMs"], row, ids, clock, report)
    report["localServeAttemptsUnknown"] += 1
    if not shot["track"]:
        # Do not silently downgrade a damaged tracked opening. Readers must
        # recognize this explicit mode and keep the ball in the diagram.
        report["timingOnlyOpenings"] += 1
        return dict(shot=shot, cue=dict(cue, linked=False), timingOnly=True)
    return dict(shot=shot, cue=dict(cue, linked=False))


def height_bands(s, shot, derived, clock, stop):
    """Pass through checked ranges only. Do not try to reconstruct an absent flight."""
    if (
        shot["track"]
        or s["status"] != "reviewed"
        or not s.get("fit")
        or s.get("clock") != "source"
        or not s.get("clockEvidence")
        or s.get("gap")
        or s.get("confidence") not in ("medium", "high")
        or s.get("netTouch") in ("possibleCord", "cord")
        or s.get("miss") == "net"
        or derived["flight"].get("reason") not in ("span", "unstable", "samples")
    ):
        return None

    def cm(bounds):
        return [math.floor(100 * bounds[0]), math.ceil(100 * bounds[1])]

    impact = derived.get("impactInterval")
    net = derived.get("netInterval")
    if not impact and not net:
        return None
    bands = dict(contactCm=cm(impact) if impact else None, clearanceCm=None, visibleFromMs=None)
    if net and shot["bounce"] and shot["bounce"]["tMs"] < stop:
        # net_interval uses up to two supporting observations after the
        # window. Wait for the last one, not just the nominal crossing.
        end = s["t"] + net["window"][1]
        limit = s["bounce"][0] - s["timingError"] - 1e-7
        support = [t for t, *_ in s["track"] if end <= t < limit][:2]
        if support:
            when = clock.event(support[-1], True) + 1
            if shot["tMs"] < when < shot["bounce"]["tMs"]:
                bands.update(clearanceCm=cm(net["margin"]), visibleFromMs=when)
    return bands if bands["contactCm"] or bands["clearanceCm"] else None


def image_marks(s, shot, size, clock, stop):
    """Retain discrete image observations only. Never manufacture a court-space track."""
    if (
        s["status"] != "reviewed"
        or s.get("clock") != "source"
        or not s.get("clockEvidence")
        or s.get("gap")
        or s.get("confidence") not in ("medium", "high")
        or not s.get("track")
    ):
        return None
    width, height = size
    if not (1 <= width <= 32768 and 1 <= height <= 32768):
        return None
    if s.get("bounce"):
        stop = min(stop, clock.event(s["bounce"][0], True))
    marks = []
    if s.get("contactPx"):
        marks.append([shot["tMs"], *(round(v, 2) for v in s["contactPx"])])
    for t, x, y in s["track"]:
        stamp = clock.event(t, True)
        if stamp >= stop:
            break
        if stamp >= shot["tMs"] and (not marks or stamp > marks[-1][0]):
            marks.append([stamp, round(x, 2), round(y, 2)])
    if len(marks) < 2 or marks[-1][0] >= stop:
        return None
    # Bound dense manual or model tracks while retaining both ends. The
    # selected dots stay on their own observation times even across gaps.
    if len(marks) > 64:
        marks = [marks[round(i * (len(marks) - 1) / 63)] for i in range(64)]
    return dict(width=width, height=height, marks=marks)


def enrich(record, selected, points, derived, ids, clock, report, cues, maps, *, pixels, sizes):
    """Use only reviewed shots actually present in this selection. No paths or notes."""
    from replay_projection import local_projection

    source = {}
    by_id = {}
    views = {v["id"]: v for v in record["views"]}
    for s in record["shots"]:
        if s["status"] == "reviewed":
            by_id[s["id"]] = s
            issued = ids.shots.get(digest(s["id"]))
            if issued:
                source[issued["shotId"]] = s
    hands = {ids.player(p): record["profiles"].get(p, {}).get("hand", "unknown") for p in ids.people}
    cues.update(schema=SCHEMA, hands=hands, points=[])
    mark_bytes = 0

    def camera_marks(item, s, shot, stop):
        nonlocal mark_bytes
        size = sizes[views[s["viewId"]]["assetId"]]
        image = image_marks(pixels[s["id"]], shot, size, clock, stop)
        if image:
            cost = len(json.dumps(image, separators=(",", ":"))) + 16
            if mark_bytes + cost <= LIMIT // 4:
                item["imageMarks"] = image
                mark_bytes += cost
                report["imageMarkShots"] += 1
            else:
                report["omittedImageMarkShots"] += 1

    # Keep the limited camera budget for contacts without a 3D alternative
    # first. Tracked shots can also appear in a continuous diagram.
    tracked = []

    def timing_evidence(item, s, shot, stop):
        if shot["track"]:
            tracked.append((item, s, shot, stop))
            return
        row = derived[s["id"]]
        reason = row["flight"].get("reason") or "anchor"
        report["withheld." + (reason if item["sourceClock"] else "clock")] += 1
        bands = height_bands(s, shot, row, clock, stop)
        if bands:
            item["heightBands"] = bands
            report["heightBandShots"] += 1
        camera_marks(item, s, shot, stop)

    for (_, ranges), point in zip(selected, points):
        cuts = [[clock.boundary(a), clock.boundary(b)] for a, b in ranges]
        check(all(a < b for a, b in cuts), "Source cut too short for the replay clock")
        shots = point["shots"]
        items = []
        for i, shot in enumerate(shots):
            s = source[shot["shotId"]]
            row = derived[s["id"]]
            next_shot = shots[i + 1] if i + 1 < len(shots) else None
            reply = source[next_shot["shotId"]] if next_shot else None
            stop = next_shot["tMs"] if next_shot else point["endMs"]
            window = next(((a, b) for a, b in cuts if a <= shot["tMs"] < b), None)
            check(window, "Check original source time against clip in/out")
            if (
                reply
                and reply.get("replyTo") == s["id"]
                and not reply.get("gap")
                and not s.get("gap")
                and next_shot["tMs"] < window[1]
            ):
                extra_flight(shot, next_shot, row, reply, clock, report)
            item = shot_cue(s, shot, min(stop, window[1]), row, ids, clock, report)
            timing_evidence(item, s, shot, min(stop, window[1]))
            projection = local_projection(s, row, shot, views[s["viewId"]], maps[s["viewId"]], clock)
            if projection and point["nearId"]:
                item["projection"] = projection
                if projection["arc"]:
                    report["previewArcs"] += 1
                report["previewStances"] += sum(projection[k] is not None for k in ("feet", "opponent"))
            item["linked"] = bool(
                i
                and s.get("replyTo") == source[shots[i - 1]["shotId"]]["id"]
                and not s.get("gap")
                and not source[shots[i - 1]["shotId"]].get("gap")
                and shots[i - 1]["playerId"] != shot["playerId"]
                and shots[i - 1]["result"] in ("in", "unknown")
                and not items[i - 1]["secondBounceMs"]
                and shot["stroke"] != "serve"
                and shots[i - 1]["tMs"] >= window[0]
            )
            items.append(item)
        entry = dict(pointId=point["pointId"], cuts=cuts, shots=items)
        first = source[shots[0]["shotId"]] if shots else None
        opening = local_opening(point, cuts, first, by_id, derived, ids, clock, report)
        if opening:
            timing_evidence(opening["cue"], by_id[first["replyTo"]], opening["shot"], shots[0]["tMs"])
            entry["opening"] = opening
        cues["points"].append(entry)
    for args in tracked:
        camera_marks(*args)


def encode(cues, data, checksum, report=None):
    cue_data = dict(cues, sha256=checksum, analysisId=data["analysisId"], revision=data["revision"])
    body = (json.dumps(cue_data, allow_nan=False, separators=(",", ":")) + "\n").encode()
    # Do not let optional diagrams displace a cut, clock or camera cue.
    for field, key, omitted in (
        ("imageMarks", "imageMarkShots", "omittedImageMarkShots"),
        ("heightBands", "heightBandShots", "omittedHeightBandShots"),
    ):
        if len(body) <= LIMIT:
            break
        points = []
        dropped = 0
        def without_optional(cue):
            nonlocal dropped
            if field not in cue:
                return cue
            dropped += 1
            return {k: v for k, v in cue.items() if k != field}

        for point in cue_data["points"]:
            reduced = dict(point, shots=[without_optional(cue) for cue in point["shots"]])
            if "opening" in point:
                opening = point["opening"]
                reduced["opening"] = dict(opening, cue=without_optional(opening["cue"]))
            points.append(reduced)
        if dropped:
            cue_data["points"] = points
            body = (json.dumps(cue_data, allow_nan=False, separators=(",", ":")) + "\n").encode()
            if report is not None:
                report[key] = 0
                report[omitted] = report.get(omitted, 0) + dropped
    check(len(body) <= LIMIT, "Replay cues exceed 8 MiB. Review a shorter selection or omit optional cues.")
    return body
