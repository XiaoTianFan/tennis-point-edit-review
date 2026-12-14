# Static two-match review

This optional build runs the local Courtside editor and coach on an explicit list of studies. The regular local editor needs none of these browser dependencies. [Back to the skill](../../skills/tennis-point-edit-review/SKILL.md)

## Reproduce the synthetic demo

Run from the repository root. Use Python 3.12, Node 22 and FFmpeg with ffprobe and H.264 encoding.

```sh
python -m pip install -r requirements-dev.txt
npm ci --prefix demo/lab
python demo/lab/practice.py outputs/lab-input
python demo/lab/build.py outputs/lab-input/studies.json outputs/lab
```

The first build retrieves the numerical runtime from the pinned Pyodide distribution. It verifies the package digests from the installed lock file. Use `--cache DIR` to reuse those downloads. Choose new output directories for each build.

Serve just `outputs/lab` at the root of a local static server with byte ranges. The first study opens on Replay. Change studies in the header while keeping your place in the analysis. Open Analysis → Compare plays for two returns, Court zones for linked cells and Rallies for each decision. Save a session to history in Players, then select River in the other study. The synthetic illustration uses scripted contacts and tones.

To run the end-to-end check with a temporary loopback server and isolated browser profile, install Playwright with Chromium.

```sh
python -m pip install playwright
python -m playwright install chromium
python demo/lab/check.py outputs/lab outputs/lab-input
```

This verifies two linked sessions, history, trim, undo, reload, isolated notes, two concurrent tabs, reset and both project downloads. The optional `--capture NEW_DIR` writes screenshots. The test accepts the synthetic build only.

## What travels

- A build is a **copy**. All studies, videos, charts and named profiles in its output are readable by everyone who can reach it. Keep private matches behind access control. A robots directive provides no protection. Never serve the repository, input tree, cache or private workspace as a site.
- The local editor writes to your project folders. The static edition runs the same Python validation, analysis and SQLite logic in a browser worker. It stores changes only in this browser profile and origin. Reloading restores committed edits. Clearing site data removes them. A different deployment or a new study set can start a separate history.
- Use **Sources → Save project JSON** for a private snapshot of the active study. Use the [restore command](../../skills/tennis-point-edit-review/references/coach-record.md#换电脑继续编辑) with the exact original MP4 and matching engine. Review JSON gives an agent just the editing feedback. Neither option includes another project’s history. Restore copies carry the same match ID. Do not import the same match twice into one player history.
- Replay, Analysis and Compare open without loading a computer vision package. The first local write can take a moment. Numeric fits, camera checks and pixel searches load their dependencies on demand. Use a recent Chrome or Edge on localhost or HTTPS for JSPI and WebCodecs. Manual marks work without JSPI. A browser without H.264 encoding can still play the studies. Use the native local workflow for source-quality renders, long recordings and formal scoreboard exports.
- Browser MP4 exports use the review copy and include progressive annotations, source audio when present and source credits. The full local engine reads the original. A smaller review copy can soften a ball edge. Recheck measurements against the original before adopting them.

## Build contract

The manifest contains `cleared: true` and an explicit `items` array. Each item has a local `project` directory and a `credit` string for its provenance, usage terms and edits. Optional `video` selects an aligned MP4. Optional `first` sets the source time in seconds. See [practice.py](practice.py) for the generator. An already reviewed study uses one full source and plain point clips. Keep overlays, proxy preparation and multi-source timelines in the local editor.

The build checks identities, time grids, audio and picture alignment. It does not establish consent, remove sensitive comments or clear rights. Check credits, notes, file metadata, permissions and the audience yourself. No automatic publish step runs here. Keep the generated notices with the runtime.

Supported fragments include `#project=match-2&view=analysis`, `#view=court`, `#view=profiles`, `#view=replay` and `#view=edit`.
