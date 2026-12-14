"""A voluntary, local record of predeclared tennis practice comparisons.

The unit is one planned feed or point. Link to film only after observation.
A card can travel without the profile roster, history or media.
"""

import json
import secrets
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from coach_record import Conflict, check, label, load
from local_pages import page_template

SCHEMA = "courtside-practice/v1"
LIMITS = {
    "title": 80,
    "context": 200,
    "trigger": 300,
    "A": 200,
    "B": 200,
    "benefit": 200,
    "cost": 200,
    "expect": 300,
    "rethink": 300,
}
CHOICE = ("yes", "no", "?")
WIN = ("winner", "replyMiss")
LOSS = ("passed", "ownMiss")
EARLY = WIN + LOSS
FINISH = EARLY + ("continued", "?")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def definition(spec):
    required = set(LIMITS) | {"slots"}
    check(
        isinstance(spec, dict) and required <= set(spec) <= required | {"source"},
        "Supply the full practice definition",
    )
    for key, limit in LIMITS.items():
        check(label(spec[key], limit), f"Add {key} in at most {limit} characters")
    check("source" not in spec or label(spec["source"], 200), "Keep the source short")
    check(spec["A"].strip().casefold() != spec["B"].strip().casefold(), "Give two distinct actions")
    check(
        type(spec["slots"]) is int and 2 <= spec["slots"] <= 200 and not spec["slots"] % 2,
        "Choose an even number of planned feeds from 2 to 200",
    )


def schedule(n):
    """One of each assignment per two feeds. Order is visible and cannot blind a player."""
    return "".join("AB" if secrets.randbits(1) else "BA" for _ in range(n // 2))


def _day(value):
    try:
        return (
            date.fromisoformat(value).isoformat()
            if isinstance(value, str) and len(value) == 10
            else None
        )
    except ValueError:
        return None


def validate_entries(plan, rows):
    check(
        isinstance(rows, list) and 1 <= len(rows) <= len(plan["schedule"]),
        "Return one row per attempted slot, including skips",
    )
    earlier = None
    fields = set("slot day session eligible actual benefit cost finish end".split())
    for i, row in enumerate(rows, 1):
        tag = f"Slot {i}. "
        check(
            isinstance(row, dict)
            and fields <= set(row) <= fields | {"note"}
            and type(row["slot"]) is int
            and row["slot"] == i,
            tag + "Use consecutive planned slots without dropping exceptions",
        )
        day = _day(row["day"])
        check(
            day
            and day == row["day"]
            and (not earlier or earlier <= day)
            and date.fromisoformat(day) >= date.fromisoformat(plan["created"][:10]) - timedelta(days=1)
            and date.fromisoformat(day) <= datetime.now(timezone.utc).date() + timedelta(days=1),
            tag + "Check session day and order against the planned date",
        )
        earlier = day
        check(
            label(row["session"], 50)
            and row["session"].strip() == row["session"]
            and ("note" not in row or label(row["note"], 300)),
            tag + "Check session and note",
        )
        check(
            row["eligible"] in CHOICE
            and row["actual"] in ("A", "B", "other", "?")
            and row["benefit"] in CHOICE
            and row["cost"] in CHOICE
            and row["finish"] in FINISH
            and row["end"] in ("win", "loss", "?"),
            tag + "Unknown response",
        )
        if row["eligible"] != "yes":
            check(
                all(row[k] == "?" for k in ("actual", "benefit", "cost", "finish", "end")),
                tag + "Only eligible feeds can carry results",
            )
        check(
            not (
                row["finish"] in WIN
                and row["end"] == "loss"
                or row["finish"] in LOSS
                and row["end"] == "win"
            ),
            tag + "Immediate finish conflicts with the point result",
        )


def metric(rows, key, hit):
    observed = [r for r in rows if r[key] != "?"]
    n = sum(r[key] == hit for r in observed)
    total = len(rows)
    # Bound the fraction without silently coding every missing observation as failure.
    return {
        "n": n,
        "d": len(observed),
        "missing": total - len(observed),
        "low": n,
        "high": n + total - len(observed),
        "total": total,
    }


def arm(events, code):
    rows = [r for slot, r in events if slot == code]
    ok = [r for r in rows if r["eligible"] == "yes"]
    return {
        "recorded": len(rows),
        "eligible": len(ok),
        "excluded": sum(r["eligible"] == "no" for r in rows),
        "unclear": sum(r["eligible"] == "?" for r in rows),
        "execution": metric(ok, "actual", code),
        "benefit": metric(ok, "benefit", "yes"),
        "cost": metric(ok, "cost", "yes"),
        "won": metric(ok, "end", "win"),
        "finishes": {k: sum(r["finish"] == k for r in ok) for k in FINISH},
        "switched": sum(r["actual"] == ("B" if code == "A" else "A") for r in ok),
        "exceptions": [
            r["slot"]
            for r in ok
            if r["benefit"] == "no"
            or r["cost"] == "yes"
            or r["end"] == "loss"
            or r["actual"] not in (code, "?")
        ],
    }


def results(plan, entries):
    events = list(zip(plan["schedule"][: len(entries)], entries, strict=True))
    groups = defaultdict(list)
    for pair in events:
        groups[(pair[1]["day"], pair[1]["session"])].append(pair)
    # Require the original pair, in the same practice session. Never repair
    # gaps with the next successful feed or move a switch into the other arm.
    fields = {"benefit": "yes", "cost": "yes", "end": "win"}
    paired = {k: {"A": 0, "B": 0, "same": 0, "missing": 0} for k in fields}
    eligible = 0
    for i in range(1, len(events), 2):
        a, b = sorted(events[i - 1 : i + 1], key=lambda x: x[0])
        left, right = a[1], b[1]
        if any(left[k] != right[k] for k in ("day", "session")) or not (
            left["eligible"] == right["eligible"] == "yes"
        ):
            continue
        eligible += 1
        for key, target in fields.items():
            x, y = left[key], right[key]
            outcome = "missing" if "?" in (x, y) else "same" if x == y else "A" if x == target else "B"
            paired[key][outcome] += 1
    return {
        "planned": len(plan["schedule"]),
        "remaining": len(plan["schedule"]) - len(entries),
        "A": arm(events, "A"),
        "B": arm(events, "B"),
        "eligiblePairs": eligible,
        "pairs": paired,
        "sessions": [
            {"day": d, "session": s, "A": arm(rows, "A"), "B": arm(rows, "B")}
            for (d, s), rows in groups.items()
        ],
    }


def _schema(db):
    # Append-only versions. Do not alter the match-history tables.
    db.execute(
        "CREATE TABLE IF NOT EXISTS practice_plan ("
        "id TEXT PRIMARY KEY, player TEXT NOT NULL, parent TEXT, body TEXT NOT NULL)"
    )
    db.execute("CREATE INDEX IF NOT EXISTS practice_by_player ON practice_plan(player)")
    db.execute(
        "CREATE TABLE IF NOT EXISTS practice_version ("
        "plan TEXT, revision INTEGER, saved TEXT, reason TEXT, entries TEXT, "
        "PRIMARY KEY(plan,revision))"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS practice_film ("
        "plan TEXT, slot INTEGER, player TEXT, match TEXT, point TEXT, shot TEXT, basis TEXT, "
        "PRIMARY KEY(plan,slot), UNIQUE(player,match,point))"
    )


def _new(db, player, spec, parent):
    definition(spec)
    key = secrets.token_hex(16)
    version = 1
    if parent is not None:
        old = _plan(db, player, parent)
        version = old["version"] + 1
    plan = {
        "card": key,
        "parent": parent,
        "version": version,
        "created": now(),
        "spec": spec,
        "schedule": schedule(spec["slots"]),
    }
    db.execute("INSERT INTO practice_plan VALUES(?,?,?,?)", (key, player, parent, encode(plan)))
    db.execute("INSERT INTO practice_version VALUES(?,0,?,?,?)", (key, now(), "", "[]"))
    return plan


def _plan(db, player, key):
    check(label(key, 32), "Select a practice card")
    row = db.execute("SELECT body FROM practice_plan WHERE id=? AND player=?", (key, player)).fetchone()
    check(row, "No matching practice card for this player")
    return json.loads(row[0])


def _latest(db, plan):
    revision, value = db.execute(
        "SELECT revision,entries FROM practice_version WHERE plan=? ORDER BY revision DESC LIMIT 1",
        (plan["card"],),
    ).fetchone()
    return {"schema": SCHEMA, "card": plan["card"], "revision": revision, "entries": json.loads(value)}


def _receive(db, plan, answers, existing, reason):
    check(
        isinstance(answers, dict)
        and answers.keys() == existing.keys()
        and answers["schema"] == SCHEMA
        and answers["card"] == plan["card"]
        and type(answers["revision"]) is int
        and 0 <= answers["revision"] <= existing["revision"],
        "Incorrect practice response or version",
    )
    rows = answers["entries"]
    validate_entries(plan, rows)
    old = existing["entries"]
    if rows == old:
        return
    if existing["revision"] != answers["revision"]:
        raise Conflict("Older practice card. Download the latest copy before appending")
    check(len(rows) >= len(old), "Do not remove earlier slots")
    if rows[: len(old)] != old:
        check(label(reason, 300), "Explain corrections to already saved results")
        for (slot,) in db.execute("SELECT slot FROM practice_film WHERE plan=?", (plan["card"],)):
            check(
                rows[slot - 1]["day"] == old[slot - 1]["day"],
                "Unlink film before changing the session day",
            )
    check(reason == "" or label(reason, 300), "Keep the revision note under 300 characters")
    db.execute(
        "INSERT INTO practice_version VALUES(?,?,?,?,?)",
        (plan["card"], existing["revision"] + 1, now(), reason, encode(rows)),
    )


def _film(db, player, plan, answers, link, snap):
    """Link one scheduled slot to a live point. The link never supplies an outcome."""
    fields = {"slot", "point", "shot"}
    check(
        isinstance(link, dict)
        and link.keys() == fields
        and type(link["slot"]) is int
        and 0 < link["slot"] <= len(answers["entries"]),
        "Select a recorded slot",
    )
    point, shot = link["point"], link["shot"]
    check(any(r["pointId"] == point for r in snap["points"]), "Choose a live point in this match")
    check(
        shot is None or any(r["id"] == shot and r["pointId"] == point for r in snap["rows"]),
        "Select a reviewed contact in the linked point",
    )
    entry = answers["entries"][link["slot"] - 1]
    check(snap["date"] == entry["day"], "Check the session day against the match date")
    current = db.execute(
        "SELECT match,point,shot,basis FROM practice_film WHERE plan=? AND slot=?",
        (plan["card"], link["slot"]),
    ).fetchone()
    if current == (snap["id"], point, shot, snap["baselineKey"]):
        return
    check(not current, "Unlink the earlier film reference first")
    try:
        db.execute(
            "INSERT INTO practice_film VALUES(?,?,?,?,?,?,?)",
            (plan["card"], link["slot"], player, snap["id"], point, shot, snap["baselineKey"]),
        )
    except sqlite3.IntegrityError as exc:
        raise ValueError("That point is already used for this player") from exc


def _links(db, plan, snap):
    items = db.execute(
        "SELECT slot,match,point,shot,basis FROM practice_film WHERE plan=? ORDER BY slot",
        (plan["card"],),
    )
    return [
        {
            "slot": i,
            "match": m,
            "point": p,
            "shot": s,
            "state": (
                "other" if snap["id"] != m else "current" if snap["baselineKey"] == k else "changed"
            ),
        }
        for i, m, p, s, k in items
    ]


def _list(db, player):
    items = db.execute(
        "SELECT p.body,v.revision,v.entries FROM practice_plan AS p JOIN practice_version AS v "
        "ON p.id=v.plan WHERE p.player=? AND v.revision=("
        "SELECT max(revision) FROM practice_version WHERE plan=p.id) ORDER BY p.rowid DESC",
        (player,),
    )
    cards = []
    for raw, version, rows in items:
        p = json.loads(raw)
        cards.append(
            {
                "card": p["card"],
                "version": p["version"],
                "created": p["created"],
                "title": p["spec"]["title"],
                "revision": version,
                "recorded": len(json.loads(rows)),
                "slots": len(p["schedule"]),
            }
        )
    return cards


def standalone(plan, answers, language):
    check(language in ("en", "zh-CN"), "Use en or zh-CN")
    template = page_template("practice.html")
    # No player ID, project metadata, prior film source, linked shot IDs or history.
    # Instructions and any existing responses may contain user-supplied personal data.
    spec = {k: v for k, v in plan["spec"].items() if k != "source"}
    payload = encode(
        {
            "spec": spec,
            "order": plan["schedule"],
            "version": plan["version"],
            "plannedDay": plan["created"][:10],
            "language": language,
            "answers": answers,
        }
    )
    return template.replace(
        "__PRACTICE__",
        payload.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029"),
    )


def _dispatch(db, player, snap, action, request):
    write = action in ("create", "import", "link", "unlink")
    db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
    if action == "create":
        _schema(db)
    elif not db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='practice_plan'"
    ).fetchone():
        check(action == "list", "Create a practice card first")
        return {"cards": []}
    if action == "list":
        return {"cards": _list(db, player)}
    if action == "create":
        plan = _new(db, player, request["spec"], request.get("parent"))
    else:
        plan = _plan(db, player, request.get("card"))
    key = plan["card"]
    answers = _latest(db, plan)
    if action == "import":
        _receive(db, plan, request["answers"], answers, request.get("reason", ""))
        answers = _latest(db, plan)
    if action in ("link", "unlink"):
        if type(request.get("answerRevision")) is not int or request["answerRevision"] != answers["revision"]:
            raise Conflict("Reload the practice results before linking film")
        if action == "link":
            _film(db, player, plan, answers, request["link"], snap)
        else:
            link = request["link"]
            check(
                isinstance(link, dict) and type(link.get("slot")) is int and link in _links(db, plan, snap),
                "Check which film link to remove",
            )
            db.execute("DELETE FROM practice_film WHERE plan=? AND slot=?", (key, link["slot"]))
    if action == "card":
        return {"html": standalone(plan, answers, request.get("language", "en"))}
    versions = [
        {"revision": r, "saved": t, "reason": reason, "count": len(json.loads(raw))}
        for r, t, reason, raw in db.execute(
            "SELECT revision,saved,reason,entries FROM practice_version "
            "WHERE plan=? ORDER BY revision DESC",
            (key,),
        )
    ]
    if action == "audit":
        check(type(request.get("number")) is int, "Select a saved revision")
        obj = db.execute(
            "SELECT entries FROM practice_version WHERE plan=? AND revision=?", (key, request["number"])
        ).fetchone()
        check(obj, "Unknown saved revision")
        answers.update(entries=json.loads(obj[0]), revision=request["number"])
    return {
        "plan": plan,
        "answers": answers,
        "stats": results(plan, answers["entries"]),
        "versions": versions,
        "links": [] if action == "audit" else _links(db, plan, snap),
    }


def practice(store, path, request):
    """Bound to a saved profile. This route never accepts an output or database path."""
    from coach import snapshot

    check(path and str(path) != ":memory:", "Choose a private library with --library FILE")
    check(
        isinstance(request, dict)
        and request.get("action")
        in ("list", "show", "card", "audit", "create", "import", "link", "unlink"),
        "Unknown practice request",
    )
    action = request["action"]
    write = action in ("create", "import", "link", "unlink")
    path = Path(path).resolve()
    with store.locked():
        p = store.get()
        data = load(store, p)
        if data["stale"] or (
            write
            and (type(request.get("revision")) is not int or request["revision"] != data["revision"])
        ):
            raise Conflict("Recheck the current coaching revision and player before continuing")
        check(isinstance(request.get("player"), str), "Select a player")
        player = data["record"]["profiles"].get(request.get("player"), {}).get("id")
        check(player, "Save a local player ID first")
        if action == "list" and not path.exists():
            return {"cards": []}
        if action == "create":
            definition(request["spec"])
            path.parent.mkdir(parents=True, exist_ok=True)
        check(path.exists() or action == "create", "Create a card before recording a session")
        uri = path.as_uri() + (
            "?mode=rwc" if action == "create" else "?mode=rw" if write else "?mode=ro"
        )
        try:
            with closing(sqlite3.connect(uri, uri=True)) as db, db:
                return _dispatch(db, player, snapshot(data, p), action, request)
        except sqlite3.Error as exc:
            raise ValueError("Cannot read or update the private practice library") from exc
