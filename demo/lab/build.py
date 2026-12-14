"""Build a self-contained review site for one or more cleared demonstration projects.

Run from a checkout. All output is private by default. Never scans for media or deploys.
"""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile

LAB = Path(__file__).resolve().parent
SKILL = LAB.parents[1] / "skills/tennis-point-edit-review"
SCRIPTS = SKILL / "scripts"
WEB = SCRIPTS / "local_web"
PACKAGES = LAB / "node_modules"
PYODIDE = PACKAGES / "pyodide"
VERSION = "0.29.3"
sys.path.insert(0, str(SCRIPTS))

import coach
import coach_record as record
from local_model import Store, read, write
from source_binding import unchanged, verify_original


def require(value, message):
    if not value:
        raise ValueError(message)


def json_file(path, data):
    path.write_text(
        json.dumps(data, allow_nan=False, ensure_ascii=False, separators=(",", ":")),
        encoding="utf8",
    )


def copy_runtime(out, cache):
    runtime = out / "runtime"
    runtime.mkdir()
    modules = PACKAGES / "mediabunny"
    shutil.copyfile(modules / "dist/bundles/mediabunny.min.mjs", out / "media.mjs")
    aac = PACKAGES / "@mediabunny/aac-encoder"
    shutil.copyfile(
        aac / "dist/bundles/mediabunny-aac-encoder.min.mjs", out / "audio.mjs"
    )
    shutil.copyfile(modules / "LICENSE", out / "MPL-2.0.txt")
    py = read(PYODIDE / "package.json")
    require(py["version"] == VERSION, "Run npm ci in demo/lab with the pinned lockfile")
    for item in [
        "pyodide.asm.wasm",
        "pyodide.asm.js",
        "pyodide.js",
        "python_stdlib.zip",
        "pyodide-lock.json",
    ]:
        shutil.copyfile(PYODIDE / item, runtime / item)
    lock = read(PYODIDE / "pyodide-lock.json")["packages"]
    pending = ["numpy", "sqlite3", "scipy", "opencv-python"]
    third = [
        (aac / "licenses/ffmpeg/COPYING.LGPLv2.1").read_text(encoding="utf8"),
        (aac / "README.md").read_text(encoding="utf8"),
    ]
    while pending:
        req = pending.pop()
        file = lock[req]["file_name"]
        if (runtime / file).exists():
            continue
        candidate = cache / file
        if not candidate.exists():
            print("Fetching", file, flush=True)
            cache.mkdir(parents=True, exist_ok=True)
            with urlopen(
                f"https://cdn.jsdelivr.net/pyodide/v{VERSION}/full/{file}", timeout=90
            ) as r:
                raw = r.read()
            require(
                hashlib.sha256(raw).hexdigest() == lock[req]["sha256"],
                f"Damaged dependency {file}",
            )
            candidate.write_bytes(raw)
        require(
            hashlib.sha256(candidate.read_bytes()).hexdigest() == lock[req]["sha256"],
            f"Damaged cached dependency {file}",
        )
        shutil.copyfile(candidate, runtime / file)
        pending.extend(lock[req].get("depends", []))
        with ZipFile(candidate) as zipfile:
            for item in zipfile.namelist():
                if Path(item).stem.lower() in (
                    "license",
                    "licenses",
                    "copyright",
                    "notice",
                    "license-bsd",
                ):
                    third.append(
                        file
                        + "\n"
                        + zipfile.read(item).decode("utf-8", errors="ignore")
                    )
    notes = (LAB / "notices.txt").read_text(encoding="utf8")
    license_text = (LAB.parents[1] / "LICENSE").read_text(encoding="utf8")
    (out / "notices.txt").write_text("\n\n".join([notes, license_text, *third]), encoding="utf8")

    modules = (
        "coach coach_record coach_transfer coach_geometry coach_zones coach_practice coach_measure coach_turns "
        "coach_lines coach_pan coach_streak local_model local_pages local_render output_language "
        "source_binding media_probe working_media job_workspace cv_profiles cv_terminal local_vision review_io"
    )
    with ZipFile(runtime / "courtside.zip", "w", compression=ZIP_DEFLATED) as pack:
        for name in modules.split():
            pack.write(SCRIPTS / (name + ".py"), "scripts/" + name + ".py")
        pack.write(LAB / "bridge.py", "scripts/bridge.py")
        pack.write(SKILL / "references/output-en.json", "references/output-en.json")
        for name in ("practice.html", "court.css", "standalone.css", "coach.css"):
            pack.write(WEB / name, "scripts/local_web/" + name)


def app(out):
    for src in WEB.iterdir():
        if src.name in ("index.html", "connection.js") or src.suffix not in (
            ".css",
            ".js",
            ".mjs",
        ):
            continue
        shutil.copyfile(src, out / src.name)
    for src in LAB.iterdir():
        if src.suffix in (".js", ".css") and src.is_file():
            shutil.copyfile(src, out / src.name)
    text = (WEB / "index.html").read_text(encoding="utf8")
    text = text.replace(
        "<head>",
        '<head><script type="importmap">'
        '{"imports":{"mediabunny":"./media.mjs"}}</script>',
    )
    require("importmap" in text, "Review the editor document head")
    text = text.replace(
        "</head>",
        '<meta name="robots" content="noindex,nofollow,noarchive">'
        '<meta name="referrer" content="no-referrer"><link rel="stylesheet" href="/lab.css">'
        '<link rel="icon" href="/mark.svg"></head>',
    )
    text = text.replace("<body>", "<body data-review>")
    require("data-review" in text, "Check the editor shell")
    (out / "index.html").write_text(text, encoding="utf8")
    shutil.copyfile(LAB / "mark.svg", out / "mark.svg")
    (out / "robots.txt").write_text("User-agent: *\nDisallow: /\n", encoding="utf8")


def movie(source, dest, project):
    """Accept an MP4 on the same presentation grid, optionally a lower resolution."""
    from fractions import Fraction

    a = project["assets"][0]
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-of",
        "json",
        "-show_entries",
        (
            "stream=codec_name,codec_type,width,height,avg_frame_rate,duration,start_time,"
            "nb_frames,sample_aspect_ratio,sample_rate,channels:stream_side_data=rotation"
        ),
        str(source),
    ]
    streams = json.loads(subprocess.check_output(cmd))["streams"]
    (v,) = [s for s in streams if s["codec_type"] == "video"]
    audio = [s for s in streams if s["codec_type"] == "audio"]
    fps = Fraction(str(project["fps"]))
    require(
        v["codec_name"] == "h264"
        and Fraction(v["avg_frame_rate"]) == fps
        and abs(float(v["start_time"])) < 1e-5
        and int(v["nb_frames"]) == a["frames"]
        and v.get("sample_aspect_ratio", "1:1") in ("1:1", "N/A")
        and not any(x.get("rotation") for x in v.get("side_data_list", []))
        and v["width"] * a["height"] == v["height"] * a["width"],
        "Expected same grid, aspect and H.264",
    )
    require(
        len(streams) == 1 + int(bool(a.get("hasAudio")))
        and bool(audio) == bool(a.get("hasAudio")),
        "Use just the expected video and optional sound track",
    )
    if a.get("hasAudio"):
        require(
            len(audio) == 1
            and audio[0]["codec_name"] == "aac"
            and int(audio[0]["sample_rate"]) == project["audio"]["sampleRate"]
            and audio[0]["channels"] == project["audio"]["channels"]
            and abs(float(audio[0]["start_time"])) < 0.02
            and abs(float(audio[0]["duration"]) - float(v["duration"])) < 0.04,
            "Check the audio track",
        )
    # Frame count and average rate do not detect VFR.
    pts = (
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-of",
                "csv=p=0",
                "-select_streams",
                "v:0",
                "-show_entries",
                "packet=pts_time",
                str(source),
            ]
        )
        .decode()
        .splitlines()
    )
    grid = sorted(float(t.split(",")[0]) for t in pts if t)
    require(
        len(grid) == a["frames"]
        and max(abs(t - n / float(fps)) for n, t in enumerate(grid)) < 0.00001,
        "Use constant presentation times starting at zero",
    )
    shutil.copyfile(source, dest)
    return {
        "file": dest.name,
        "width": v["width"],
        "height": v["height"],
        "sha256": hashlib.sha256(dest.read_bytes()).hexdigest(),
        "fps": str(fps),
        "bytes": dest.stat().st_size,
        "hasAudio": bool(audio),
    }


def require_same_content(asset, copy):
    """Sanity check a re-encode before binding its time grid to a study.

    The builder handles short complete CFR inputs only. Compare small luma
    signatures and the audio waveform in memory. These tolerances can reject
    visually reasonable conversions and cannot prove timing on static images.
    """
    import numpy as np

    require(
        float(asset.get("sourceStartSeconds", 0)) == 0,
        "Use a complete demonstration source",
    )
    original = asset["originalPath"]

    def decode(path, args):
        return subprocess.check_output(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-threads",
                "2",
                "-filter_threads",
                "1",
                "-i",
                str(path),
                *args,
                "pipe:1",
            ]
        )

    def video(path):
        raw = decode(
            path,
            [
                "-an",
                "-vf",
                "scale=96:54:flags=area",
                "-fps_mode",
                "passthrough",
                "-pix_fmt",
                "gray",
                "-f",
                "rawvideo",
            ],
        )
        require(
            len(raw) == asset["frames"] * 96 * 54,
            "Different frame count in the original",
        )
        return np.frombuffer(raw, np.uint8).reshape(-1, 96 * 54)

    # Never borrow another recording's calibrated measurements even if
    # the duration, aspect and nominal frame rates happen to match.
    a, b = video(original), video(copy)
    for i in range(0, len(a), 64):
        delta = np.abs(a[i : i + 64].astype(np.int16) - b[i : i + 64])
        require(
            np.max(np.mean(delta, axis=1)) < 4
            and np.max(np.mean(delta > 20, axis=1)) < 0.025,
            "Picture changed in the review copy near frame " + str(i),
        )

    if not asset.get("hasAudio"):
        return

    def audio(path):
        pcm = decode(path, ["-vn", "-ac", "1", "-ar", "12000", "-f", "f32le"])
        return np.frombuffer(pcm, "<f4")

    x, y = audio(original), audio(copy)
    n = min(len(x), len(y))
    require(abs(len(x) - len(y)) <= 1200 and n, "Different sound duration")
    # Ignore encoder padding and near silence. Reject shifted narration or
    # a muted/changed track in a clip even if the global average looks good.
    for i in range(0, n, 12000):
        u, v = x[i : min(n, i + 12000)], y[i : min(n, i + 12000)]
        if len(u) < 2400:
            continue
        energy = max(np.linalg.norm(u), np.linalg.norm(v))
        if energy < 0.001 * np.sqrt(len(u)):
            continue
        require(
            np.linalg.norm(u - v) < 0.45 * energy,
            "Audio mismatch near second " + str(i // 12000),
        )


def paths(obj):
    """Refuse workstation paths that can identify a source or leak a second folder."""
    if isinstance(obj, dict):
        for v in obj.values():
            yield from paths(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from paths(v)
    elif isinstance(obj, str) and (
        "/Users/" in obj
        or "/home/" in obj
        or "/workspace/" in obj
        or "/tmp/" in obj
        or ":\\" in obj
        or obj.startswith("file://")
    ):
        yield obj


def compose(out, spec, index):
    original = Store(spec["project"])
    p = original.get()
    saved = record.load(original, p)
    require(
        len(p["assets"]) == 1
        and not p.get("overlays")
        and not p.get("visionReview")
        and all(c.get("kind") != "hold" for c in p["clips"]),
        "Use one unadorned source and point clips",
    )
    require(
        not saved["stale"]
        and not saved["outdated"]
        and all(
            not any(f in q for f in record.SPEED_FIELDS.values())
            for q in saved["record"]["shots"]
        ),
        "Reconcile the coaching record before making a demo",
    )
    key = "match-" + str(index + 1)
    a = p["assets"][0]
    fingerprint = verify_original(a)
    source = Path(spec.get("video") or a["path"]).resolve()
    media = movie(source, out / (key + ".mp4"), p)
    if media["sha256"] != fingerprint["sha256"]:
        require_same_content(a, out / media["file"])
    unchanged(fingerprint)
    frames = sorted({c["inFrame"] for c in p["clips"]})
    labels = "+".join(f"eq(n\\,{n})" for n in frames)
    subprocess.run(
        [
            "ffmpeg",
            "-threads",
            "2",
            "-loglevel",
            "error",
            "-i",
            str(source),
            "-an",
            "-vf",
            f"select={labels},scale=224:-2",
            "-vsync",
            "vfr",
            "-q:v",
            "3",
            "-threads",
            "1",
            str(out / (key + "-%d.jpg")),
        ],
        check=True,
    )
    thumbs = {str(n): f"{key}-{j + 1}.jpg" for j, n in enumerate(frames)}
    require(
        all((out / file).is_file() for file in thumbs.values()),
        "Missing clip thumbnail",
    )
    r = saved["record"]
    require(r["views"], "Chart the footage first")
    data = {
        "id": key,
        "title": p["title"],
        "media": media,
        "credit": spec["credit"],
        "thumbs": thumbs,
        "focus": spec.get("focus"),
        "first": spec.get("first"),
        "file": key + ".json",
    }
    require(
        data["credit"] and isinstance(data["credit"], str),
        "Provide source, credit, rights and modifications",
    )
    # Keep original pixel coordinates, frame grid and evidence digests. Remove path and unsafe nanosecond integers.
    a0 = {
        k: a[k]
        for k in (
            "frames",
            "width",
            "height",
            "id",
            "hasAudio",
            "fps",
            "audio",
            "sourceMapping",
            "timing",
        )
        if k in a
    }
    a0["path"] = media["file"]
    a0["sourceIdentity"] = {
        k: v for k, v in a.get("sourceIdentity", {}).items() if k in ("size", "sha256")
    }
    p.update(assets=[a0], undo=[], redo=[], events=[], approval={}, revision=0)
    p.pop("selection", None)
    # Do not accidentally issue a second approval or recalculate a speed from the web encode.
    # Re-key the reviewed source observations only after checking their existing bindings.
    for shot in r["shots"]:
        for field in record.SPEED_FIELDS:
            shot.get(field, {}).pop("evidenceKey", None)
    r["binding"] = record.binding(p)
    for lesson in r.get("lessons", []):
        lesson.pop("basis", None)
    with TemporaryDirectory() as td:
        store = Store(td)
        write(store.path, p)
        seed = record.save(store, r, 0)
        require(not seed["outdated"] and not seed["stale"], "Cannot prepare review")
        full = coach.bundle(store, Path(td) / "demo.sqlite3")
    state = {"project": p, "coach": full}
    require(not any(paths([data, state])), "Remove file paths in the demonstration")
    json_file(out / data["file"], state)
    return data, p["projectId"]


def build(out, spec, cache):
    require(not out.exists(), "Choose a new build directory")
    require(
        spec.get("cleared") is True and spec.get("items"),
        "Only build footage cleared for the intended audience",
    )
    out.mkdir(parents=True)
    items, ids = [], set()
    for i, item in enumerate(spec["items"]):
        row, identity = compose(out, item, i)
        require(identity not in ids, "Choose distinct projects")
        ids.add(identity)
        items.append(row)
    app(out)
    copy_runtime(out, cache)
    version = hashlib.sha256(
        b"".join((out / p["file"]).read_bytes() for p in items)
    ).hexdigest()[:16]
    json_file(out / "matches.json", {"projects": items, "version": version})
    print("Built", len(items), "review projects in", out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "definition", type=Path, help="Local JSON manifest of cleared sessions"
    )
    parser.add_argument("output", type=Path)
    parser.add_argument("--cache", type=Path, default=LAB / "node_modules/.runtime")
    args = parser.parse_args()
    build(args.output, read(args.definition), args.cache)
