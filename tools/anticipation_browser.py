"""Play isolated synthetic prompts and return a separate response for review."""

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.coach_browser import build, button, editor_style, read
from coach_anticipation import _document, grade, build as make_drill


def exercise(browser, pack, work, images=None):
    group = pack / "Questions"
    config = read(group / "Questions.json")
    page = browser.new_page(viewport={"width": 1340, "height": 860})
    page.set_default_timeout(4800)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on(
        "request",
        lambda r: errors.append("Unexpected network access") if r.url.startswith("http") else None,
    )

    def snap(name):
        editor_style(page)
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
        if images:
            page.screenshot(path=images / (name + ".png"))

    try:
        page.set_content((group / "Play.html").read_text(encoding="utf-8"))
        page.locator("#alias").fill("Synthetic input")
        button(page, "Start · " + str(len(config["order"])))
        expect(page.locator("#lock")).to_be_disabled()
        for i, k in enumerate(config["order"]):
            if i == 1:
                page.set_viewport_size({"width": 375, "height": 818})
                button(page, "中文")
            page.locator("#play").click()
            expect(page.locator("#repeat")).to_be_enabled()
            assert page.locator("video").evaluate(
                "n=>n.muted&&n.ended&&n.duration>0&&n.currentTime>=n.duration-.02"
            )
            if i == 0:
                snap("anticipate")
                page.locator("#repeat").click()
                expect(page.locator("#repeat")).to_be_enabled()
            if i == 1:
                snap("anticipate-mobile")
            page.locator("#guess button").nth(-1 if i == 1 else 0).click()
            page.locator("#action button").nth(i % 3).click()
            if i != 1:
                expect(page.locator("#lock")).to_be_disabled()
                button(page, "70%")
            page.locator("#cue").fill("Test entry " + str(i))
            if i == 0:
                snap("anticipate-marked")
            page.locator("#lock").click()
            if i == 1:
                button(page, "English")
                page.set_viewport_size({"width": 1340, "height": 860})
        with page.expect_download() as save:
            button(page, "Download answers")
        answer = read(save.value.path())
        assert len(answer["entries"]) == len(config["order"])
        assert answer["entries"][config["order"][0]]["replays"] == 1
        assert answer["entries"][config["order"][1]]["guess"] == "?"
        alternate = json.loads(json.dumps(answer))
        alternate.update(reader="Scripted 2", kind="model")
        alternate["entries"][config["order"][1]].update(guess=config["choices"][1])
        alternate["entries"][config["order"][0]]["cue"] = "</script><svg onload=alert(1)>"
        del alternate["entries"][config["order"][0]]["replays"]
        key = read(pack / "Key.json")
        result = grade(key, [answer, alternate])
        output = _document("anticipate-results.html", result)
        assert result["readers"][0]["all"]["repeatViews"] == 1
        assert result["readers"][1]["all"]["replayKnown"] == len(config["order"]) - 1
        page.goto("about:blank")
        page.set_content(output)
        expect(page.locator(".cards")).to_contain_text("Correct when attempted")
        snap("anticipate-report")
        page.goto("about:blank")
        page.set_content((pack / "Review.html").read_text(encoding="utf-8"))
        snap("anticipate-score")

        def upload(*entries):
            files = [
                {
                    "name": f"answer{i}.json",
                    "mimeType": "application/json",
                    "buffer": (json.dumps(v) if isinstance(v, dict) else v).encode(),
                }
                for i, v in enumerate(entries)
            ]
            page.locator("#choices").set_input_files(files)

        upload(dict(answer, batch="wrong"))
        expect(page.locator("#issue")).to_contain_text("Check batch")
        upload('{"reade\\u0072":true,"reader":"duplicate"}')
        expect(page.locator("#issue")).to_contain_text("Repeated")
        upload(answer, alternate)
        expect(page.locator("#issue")).to_be_empty()
        expect(page.locator(".cards")).to_contain_text("Correct when attempted")
        with page.expect_download() as data:
            button(page, "Download private results")
        assert read(data.value.path()) == result
        if key["plan"].get("reveal"):
            # A keyboard shortcut or fast switch can reopen before the queued
            # close event fires. Keep the second movie available to play.
            page.evaluate("""() => {
                const btn = document.querySelector('tbody button');
                for (let i = 0; i < 4; i++) {
                    btn.click(); document.querySelector('#dismiss').click();
                }
                btn.click();
            }""")
            page.wait_for_function(
                '()=>document.querySelector("dialog[open] video")?.readyState>=2'
            )
            page.keyboard.press("Escape")
            expect(page.locator("dialog video")).to_have_count(0)
            for j, token in enumerate(config["order"]):
                button(page, f"View {j + 1}")
                meta = key["items"][token]["reveal"]
                video = page.locator("dialog video")
                for label, tag in [("Strike", "hit"), ("Cut", "cut"), ("Bounce", "bounce")]:
                    button(page, label)
                    goal = meta["marks"][tag]["index"]
                    page.wait_for_function(
                        'n=>{const v=document.querySelector("dialog video"); return v.paused&&!v.seeking&&Math.floor(v.currentTime*30)===n;}',
                        arg=goal,
                    )
                    if label == "Bounce":
                        expect(page.locator(".dot")).to_be_visible()
                if j == 0:
                    snap("anticipate-reveal")
                    page.set_viewport_size({"width": 375, "height": 818})
                    snap("anticipate-reveal-mobile")
                    button(page, "Replay × ½")
                    expect(page.locator(".dot")).not_to_be_visible()
                    assert video.evaluate("v=>v.playbackRate===.5")
                    page.set_viewport_size({"width": 1340, "height": 860})
                button(page, "Close")
                expect(page.locator("dialog video")).to_have_count(0)
        page.select_option('select[aria-label="Response file"]', "1")
        expect(page.locator("#body")).to_contain_text("Scripted 2")
        page.select_option('select[aria-label="Filter"]', "moved")
        button(page, "中文")
        page.set_viewport_size({"width": 375, "height": 818})
        snap("anticipate-report-mobile")
        if images:
            page.pdf(path=images / "anticipate-score.pdf", format="A4")
        assert not errors, errors
        print(
            "Passed",
            len(config["order"]),
            "playback, replay and answer entries. Scoring with synthetic responses only.",
        )
    except Exception:
        print("Errors", errors)
        if images:
            page.screenshot(path=images / "issue.png")
        raise
    finally:
        page.close()


def sample(work):
    prev = build(work / "earlier", session=0, count=2)
    live = build(work / "later", session=2, count=3)
    spec = {
        "mode": "heldOut",
        "task": "depth",
        "stages": ["before", "release", "net"],
        "span": 1,
        "reveal": True,
        "prompts": [{"session": 1, "shot": f"P{i:03}-2"} for i in range(1, 4)],
    }
    make_drill([live.directory], [prev.directory], spec, work / "pack", True)
    return work / "pack"


if __name__ == "__main__":
    arg = argparse.ArgumentParser()
    arg.add_argument("--pack", type=Path)
    arg.add_argument("--screenshots", type=Path)
    args = arg.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as pw:
        work = Path(folder)
        pack = args.pack or sample(work)
        engine = pw.chromium.launch(executable_path=shutil.which("chromium") or None)
        try:
            exercise(engine, pack, work, args.screenshots)
        finally:
            engine.close()
