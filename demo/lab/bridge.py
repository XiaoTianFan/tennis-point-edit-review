"""Small browser adapter. The domain models, validators and persistence rules are the installed skill's."""

import json
from contextlib import ExitStack, contextmanager
from fractions import Fraction
from pathlib import Path

import coach
import coach_practice
from coach_record import check, check_view, keyed, load
from local_model import Store, context

CURRENT = Path("/review")
LIBRARY = Path("/history.sqlite3")


@contextmanager
def decoder(module, name, adapter):
    """Temporarily bind a decoder inside the serialized Web Worker."""
    original = getattr(module, name)
    setattr(module, name, adapter)
    try:
        yield
    finally:
        setattr(module, name, original)


def dispatch(url, data, video):
    store = Store(CURRENT)
    p = store.get()
    if url == "/api/project":
        return p
    if url == "/api/operation":
        return store.apply(data["revision"], data["operation"])
    if url == "/api/handoff":
        check(data["revision"] == p["revision"], "Reload before exporting review")
        return dict(context(p), projectPath=p["title"])
    if url == "/api/project-file":
        from coach_transfer import archive
        return archive(store, browser=True)
    if url == "/api/coach":
        return coach.bundle(store, LIBRARY, data)
    if url == "/api/coach/practice":
        return coach_practice.practice(store, LIBRARY, data)
    if url == "/api/coach/map":
        return check_view(
            dict(data, confirmed=False),
            keyed(p["assets"], "asset"),
            Fraction(str(p["fps"])),
        )
    check(p["revision"] == data["revision"], "Reload before checking the video")
    saved = load(store, p)
    if url not in ("/api/coach/motion", "/api/coach/paint"):
        check(
            not saved["stale"] and saved["revision"] == data["coachRevision"],
            "Reload before checking the video",
        )
    return measure(url.rsplit("/", 1)[-1], p, saved["record"], data, video)


def measure(action, project, record, request, media):
    """The browser hashes the exact presentation copy before decoding and supplies timestamped pixels.

    The working coordinates are the same as the reviewed source. No proof of the original
    or approved launch speed can be obtained through this interface.
    """
    import coach_measure as cm
    import coach_pan as pan
    import coach_streak as cs
    import numpy as np
    from js import browserFrame
    from pyodide.ffi import run_sync

    fps = Fraction(str(project["fps"]))
    a = project["assets"][0]
    check(
        media["width"] * a["height"] == a["width"] * media["height"],
        "Review aspect mismatch",
    )
    check(
        media["fps"] == str(fps) and media["file"] == a["path"], "Review media mismatch"
    )

    class Sample:
        side_data = ()

        def __init__(self, n, mode):
            self.pts = n
            self.time_base = 1 / fps
            self.width, self.height = media["width"], media["height"]
            if mode == "change":
                w, h = cs.bounded(a)
            elif mode == "track":
                w, h = self.width, self.height
            else:
                w, h = a["width"], a["height"]
            rgba = run_sync(browserFrame(n, w, h))
            self.rgba = np.frombuffer(rgba.to_py(), dtype=np.uint8).reshape(h, w, 4)

        def to_ndarray(self, format, width, height):
            rgb = self.rgba[:, :, :3]
            check(rgb.shape[:2] == (height, width), "Unexpected canvas size")
            if format == "gray":
                # Rec. 709 luma for the line/shift template checks.
                r, g, b = rgb.transpose(2, 0, 1).astype(np.uint16)
                return ((54 * r + 183 * g + 19 * b + 128) >> 8).astype(np.uint8)
            check(format == "rgb24", "Use RGB or grey samples")
            return rgb

    def frames(asset, origin, start, stop, interval=0):
        from math import ceil, floor

        mode = {"trace": "track", "streak": "change"}.get(action, "court")
        hi = min(asset["frames"] - 1, floor((stop + 1e-7) * float(fps)))
        lo = (
            hi
            if action in ("transfer", "paint")
            else max(0, ceil((start - 1e-7) * float(fps)))
        )
        if hi < lo or lo < 0 or float(lo / fps) < start - 1e-7:
            return
        ids = []
        wanted = start
        for n in range(lo, hi + 1):
            t = float(n / fps)
            if t >= wanted - 1e-7:
                ids.append(n)
                if interval:
                    wanted = (
                        start + (floor((t - start + 1e-7) / interval) + 1) * interval
                    )
        check(len(ids) <= 250, "Choose a shorter interval")
        from js import requestGrid

        requestGrid(json.dumps(ids))
        for n in ids:
            frame = Sample(n, mode)
            yield float(n / fps), frame, cm._display(asset, frame)

    def patch_rgb(frame, guide, radius, display, neighbours=None, detector=cm.centre):
        scale = display[1]
        target = (guide + 0.5) * scale - 0.5
        corner = np.maximum(0, np.floor(target - radius - 12).astype(int))
        x, y = corner

        def crop(q):
            return q.rgba[y : y + 2 * radius + 26, x : x + 2 * radius + 26, :3].copy()

        hits = detector(
            crop(frame),
            target - corner,
            radius,
            tuple(map(crop, neighbours)) if neighbours else None,
        )
        if hits is None:
            return
        raw = np.array([hits["x"] + x, hits["y"] + y])
        u, v = (raw + 0.5) / scale - 0.5
        if 0 <= u < a["width"] and 0 <= v < a["height"]:
            return dict(hits, x=float(u), y=float(v), codedPx=raw.tolist())

    def copy_identity(asset):
        check(asset["path"] == media["file"], "Unexpected media")
        return {"sha256": media["sha256"]}

    def validate_copy(identity):
        check(identity["sha256"] == media["sha256"], "Review copy changed")

    # Adapt the local decoder for the duration of one serialized worker call only.
    with ExitStack() as stack:
        for module in (cm, cs, pan):
            stack.enter_context(decoder(module, "verify_original", copy_identity))
            stack.enter_context(decoder(module, "unchanged", validate_copy))
        for module in (cm, cs):
            stack.enter_context(decoder(module, "_frames", frames))
        stack.enter_context(decoder(cm, "_ball_patch", patch_rgb))
        if action == "trace":
            result = cm.preview_track(project, record, request["draft"])
        elif action == "streak":
            result = cs.streak(project, record, request["draft"])
        elif action == "motion":
            result = cm.motion(
                project, request["view"], request["start"], request["stop"]
            )
        elif action == "paint":
            result = cm.paint(project, request["view"], request["at"])
        elif action == "transfer":
            view = keyed(record["views"], "view")[request["viewId"]]
            result = pan.transfer(
                project,
                view,
                request["reference"],
                request["target"],
                lower_graphics=request.get("lowerGraphics", False),
            )
        else:
            raise ValueError("Unknown measurement")
    return dict(result, mediaBasis="reviewCopy")


def transact(raw):
    msg = json.loads(raw)
    request, route = msg["data"], msg["url"]
    try:
        result = dispatch(route, request, msg["media"])
        # Only an operation changes the edit. Reloading analysis after an
        # edit is essential even if only the notes or binding changed.
        update = route == "/api/operation" or route == "/api/coach" and request
        payload = {"result": result}
        if update:
            current = (
                result
                if route == "/api/coach"
                else coach.bundle(Store(CURRENT), LIBRARY)
            )
            payload["state"] = {"project": Store(CURRENT).get(), "coach": current}
        return json.dumps(payload, allow_nan=False, separators=(",", ":"))
    except (KeyError, ValueError, IndexError, TypeError) as exc:
        return json.dumps({"error": str(exc)})
