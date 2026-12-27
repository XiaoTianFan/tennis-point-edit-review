# Courtside · Tennis video coach and editor

**Find the ball that changed the rally.** Ask your agent to watch the point
with its original sound, compare the plays where you kept or lost the
initiative, and turn that evidence into a practice plan. Review the calls,
edit the footage or keep a private history on your computer.

[中文说明](README.zh-CN.md) · [Skill entry](skills/tennis-point-edit-review/SKILL.md) · [Try two synthetic studies](https://courtside-match-lab.vercel.app/) · [Gallery](docs/gallery.md) · [Account sync](docs/synchronization.md)

![Courtside replay showing a generated practice serve, ball path, audio and conditional 3D flight](docs/images/coach-replay.png)

All examples here use scripted practice data and generated court graphics.
The hosted demo starts with pre-analysed drills. It does not require an upload.

## Start with a question

> I'm serving in the blue shirt. After which returns do I get stuck behind the baseline?
> Show one successful adjustment and one miss. Give me a drill I can score on Saturday.

A single exchange can support a specific observation. For a pattern, compare
similar opportunities, include counterexamples, name the denominator and
separate outcomes from interpretations. The [agent guide](skills/tennis-point-edit-review/references/coaching.md)
starts with [direct video and audio](skills/tennis-point-edit-review/references/native-review.md).
The host supplies the model and media access. The local app lets you inspect, correct and reuse its observations.
Precise timing, small marks or conflicting cues can justify a targeted check.

| In the workbench | What to try |
|---|---|
| Replay | Follow a contact, jump to a sound, rotate the estimated flight or compare height with the net. |
| Court map | Drag intersections, posts and tape controls. Check the fit and the camera before adopting it. |
| Analysis | Select a player and phase. Link a court region or matrix cell to a rally. See where pressure shifted and how often the point was won. |
| Compare | Align two clips at contact. Compare the receiver's starting position, time before and after the bounce and the ball that followed. |
| Players | Reuse private player IDs across matches, filter trends by opponent and turn a question into a scored practice plan. |
| Edit | Check point ownership, trim and reorder clips, undo a change or export selected points. The match selector works here and in Coach. |

A height range can survive when a full trajectory fails. Camera motion,
occlusion and inconsistent times can also leave either unknown. Broadcast
readings, speed estimates and review decisions are separate. See the
[design and sources](docs/coach-research.md), [test results](docs/coach-evaluation.md)
and [measurement rules](skills/tennis-point-edit-review/references/coach-measurements.md).

## Run a local study

For the full set of checks, use Python 3.12, Node 22, FFmpeg and ffprobe.
From a clone, generate three tiny practice sessions, then run the command
printed by the script.

```sh
python -m pip install -r requirements-dev.txt
python demo/coach_demo.py outputs/practice
```

For your own footage, an agent can prepare the [point and shot record](skills/tennis-point-edit-review/references/coach-record.md).
To open a compatible, single-point MP4 with a blank observation layer, start here.

```sh
cd skills/tennis-point-edit-review
python scripts/coach.py ../../outputs/first start /path/to/rally.mp4 --one-point --language en
python scripts/local_editor.py serve ../../outputs/first --library ../../outputs/history.sqlite3
```

Use a separate work directory outside the installed package for real matches.
Repeat `--also PROJECT_DIR` to switch between studies. The history file is optional.
Only Save to history publishes a study into that library. The [portable project](skills/tennis-point-edit-review/references/coach-record.md#换电脑继续编辑)
reopens against the same MP4 on another machine. A read-only replay,
annotated MP4, coaching brief or CSV can travel separately.
For a self-hosted interactive review see the [static build](demo/lab/README.md).

## Export a reviewed match to Tenmulate

Ask for **one match.json**. The same file opens in [Match Replay](https://tenmulate.xiaotianfanx.com/match-replay),
produces a local report and can join player history. It covers reviewed singles from one
recording. Changes of end keep the same A and B. Video is optional and stays local.
Keep the source project if you plan to edit the match again.

Run from this repository's root with the local media tools and Node 24 LTS (24.2+).
The first command after setting `scripts` installs a small checksum-verified
[reader](https://github.com/XiaoTianFan/Tenmulate/tree/233ac4df10952f730135ccb164a6321f061f0423/collaboration/match)
outside the project. A trusted existing reader can also be used. Replace `WORK`
with your private workspace and `MATCH` below with the printed `file` path.

```sh
scripts=skills/tennis-point-edit-review/scripts
kit=$(python "$scripts/match_kit.py" WORK/runtime/reader) || exit 1
export TENNIS_MATCH_KIT="$kit"
python "$scripts/coach.py" WORK/edit match-export
```

The default is a chronological excerpt of the reviewed points.
If the source order or coverage needs qualification, use `match-draft` first
and give `match-export` the reviewed `--selection`. Preserve faults and lets.
Mark missing strokes, gaps, unknown ends and changes of camera. Claim whole-match
coverage only after checking the entire point inventory.
Revisit the source video and sound for `review.windows` before delivery.

- **Agent** · Use the client below to load, check, open or render the actual match.
  [Browser instructions](https://tenmulate.xiaotianfanx.com/llms.txt) cover the
  local File API and the WebMCP picker.
- **Manual** · In the local editor choose **Analysis → Match JSON** after starting
  with the checker configured. On Match Replay choose **Upload JSON** and look for the
  verified match, revision and point count. The site still reads older replay files
  and service analyses. Technical reports, project backups and receipts have other uses.
- **Optional video** · Choose the exact original or add `--edited-video WORK/out/review.mp4`
  at export and select that same cut. The page checks the pairing and lets you switch
  the order of the two panels or hide the video.
- **Local analysis** · Run `python "$scripts/coach.py" MATCH report --player A --format html --output WORK/brief.html`.
  To save history with the player's agreement, run
  `python "$scripts/coach.py" MATCH publish --profiles ID_A ID_B --library WORK/history.sqlite`.
  Supply `--date YYYY-MM-DD` if the file lacks a date. Reimporting the same file
  counts the match once. Publish from a single source per match.
- **Across matches** · Run `python "$scripts/coach.py" MATCH report --profiles ID_A ID_B --player ID_A --all-matches --library WORK/history.sqlite --format html --output WORK/history.html`.
  Replace the IDs with the same people's local IDs in this file's A/B order.
  The literal values `A` and `B` always select the slots in the current match.

### Deliver the movie

For a requested first-person movie, use the local client with a reviewed
selection. It requires a Tenmulate build with replay API v1. The client
imports into an empty tab, checks the analysis identity, renders the selected
points and fully decodes the saved MP4. The receipt records the points
included and skipped. A sample cannot satisfy this request.

Use the current website for the new camera, post-impact motion and stack order.
For legacy offline jobs, the [previous engine](https://courtside-replay-lab.vercel.app/engine/f870364b0bc5b4881c2adf167f53f03e3be2713cdb5d5284a33522640244ef61.tgz)
remains available with `--engine WORK/tenmulate.tgz`. The client checks the
compressed bytes before loading that version in an isolated, offline browser.

```sh
python -m pip install "playwright>=1.61"
python -m playwright install chromium
python "$scripts/replay_render.py" --match MATCH --viewer A --layout pov --plan-only
python "$scripts/replay_render.py" WORK/pov.mp4 --match MATCH --viewer A --layout pov --require-continuous
```

You can replace `--match MATCH` with `--project WORK/edit` for direct delivery.
The project command returns `matchFile`. New movie receipts are kept under
`.tenmulate/`. Check `plan.gaps` for intervals where the ball cannot be shown,
`plan.repairs` for display estimates and `skipped` for excluded content.
Compare with `--no-continuity`. `--require-continuous` stops before rendering
if retained play has missing paths or a timing-only substitute. It cannot establish
measurement accuracy. Estimates never change the underlying shot data or stats.

For comparison use `--layout comparison`. A project can supply the bound
original directly. With an existing analysis choose `--recording WORK/original.mp4`.
For an approved editor movie, including the scorecards, add
`--cut editor --edited-video WORK/out/review.mp4` to the project command.
Keep the adjacent `export.json` and `project-snapshot.json` together. The
client verifies the approved MP4, project, source and retained intervals.
Ordinary transcodes cannot
substitute for either recording.

| Goal | Options |
| --- | --- |
| Inspect coverage before encoding | Omit the MP4 output and add `--plan-only`. Read `plan.review` for each missing or filtered shot and its source time. Zero frames is a diagnostic result only. |
| Seek a contact | Match the displayed point and shot in `plan.contactIndex` or `render.contactIndex`. Check `shotId` and `origin`. Divide the zero-based `frame` by `fps` to seek in the MP4. A null frame has no exact output tick. |
| Open interactive review only | Omit the output and add `--open --attach http://127.0.0.1:9222` for an authorized local browser with one empty replay page. A verified comparison keeps the selected video in that visit. |
| Monitor a long job | Browser stage, progress and available time estimates go to stderr about every 10 seconds. Check the final receipt on stdout after successful exit and save the MP4. |
| Preserve footage with no usable 3D view | Add `--retain-timing` to a comparison. Combine with `--cut highlights --actor viewer --stroke return` to retain the selected returns with discrete timing diagrams. Count those separately from 3D shots. Gaps stay out. |
| Keep one diagram for the whole cut | `--layout diagram` puts the verified video above recorded events. For the approved MP4, use `--cut editor`. No WebGL or projected flights. |
| Use one file | `--match MATCH` loads the exported match. Add `--cut editor --layout comparison --recording WORK/out/review.mp4` for the verified edit. |
| Place the reconstruction on top | Add `--video-below` to a comparison. |
| Set a venue for this visit or export | Add `--venue practice-hall-1` or `--venue practice-hall-2` for the indoor courts. The latter is an air-supported hall. Omit the option for the usual venue. It affects presentation only. |
| Tune first-person view | `--tracking` 0–1.25, `--ball-focus`, `--opponent-focus` and `--target-focus` 0–2. All default to 1. `--split-step` and `--footwork` 0–1 each default to 0.25 in first person. Pass 0 to disable either effect. Simulated movement and ball finishes stay outside the analysis. |
| Select the view | `--layout pov`, `comparison`, `court` or `court-comparison`. Use `--orbit 0 -7.6 -2 24 15.5` in a court view. |
| Compare B's returns | `--viewer B --cut highlights --actor viewer --stroke return --speed 0.75` |
| Keep pauses | `--cut full`. Default `compact` trims waits and superseded attempts. |

For interactive use, omit `--engine` and use a compatible official page
or `--site http://127.0.0.1:4173/match-replay` for your trusted local build.
If a site lacks the required controls, use a current local build.
Use `--software-gl` on a trusted machine without hardware acceleration.
Allow extra time for CPU rendering. New editor cues keep the exact approved
frame ranges alongside source time. A full normal-speed comparison at the
same frame rate keeps the approved pictures and continuous court audio
when you select `--audio`.

The match contains the timing, hands,
responses, movement and validated launch evidence. `--projections` explicitly
enables screened, lower-confidence estimates when available. The renderer
labels them and reports their counts. Keep local cues outside the analysis
series, match attachments and follow folder. The shared JSON stays unchanged.
For reviewed shots that lack a 3D flight, the file can also retain
up to 64 observed ball positions in original image coordinates. The timing
diagram shows them as dots as the recording plays. A break in tracking
stays visible. Keep these screen coordinates out of speed and height estimates.
Where the original calibration supports separate ranges for contact height
or net clearance, the diagram can show them in cm without drawing a flight.
Contact uses the centre of the ball. Clearance uses its lower edge. The latter
appears after the last supporting observation near the net. These ranges
describe sensitivity to the inputs. They cannot establish a line call.

For incremental service-format exports, use a new series and add `--exchange-only --through 1 --follow-dir WORK/points`
to the first export. Increase the count as more point slots are reviewed.
Choose **Follow a review folder** in a supporting browser, or append each
revision manually. Corrections to earlier points require reopening the file.
Keep the private series separate. The follow directory contains cumulative
analysis files only.

Use the built-in agent first. For a shaky end-court view, compare **Check
court automatically** with independent manual controls. After confirming the
first frame, `--stabilize-view VIEW` applies small camera and lens corrections
to a copy of the reviewed observations at export. Optional local CUDA tracking
has a [measured pilot](skills/tennis-point-edit-review/references/optional-vision.md)
that includes review time and reuses its checkpoint. Audio can refine visually
located contacts. It cannot establish which court produced a sound.

The updated kit supports 32 MiB of analysis. Pass `--max-mib 16` to
`match-export` for older readers. Oversized exports fail without losing points.
For an authorized match service attachment, use `--exchange-only` and send the inner `analysis.json`. Convey the expected
`analysis.sha256` separately. Keep the selection, `private.json` and the series
directory private. The recording has its own identity and access controls.
These commands run offline and upload nothing.

To correct the analysis, save and reconcile your edits, draft a fresh selection
and reuse the series with `--previous` followed by the last `analysisSha256` (the inner analysis digest).
An unchanged export returns the same bytes. See the
[operator guide](skills/tennis-point-edit-review/references/match-exchange.md)
for source timing, coverage and recovery.

**Try synthetic data** with the Python dependencies above and the checker.
The first example uses the contract's 29-byte placeholder for recording identity.
The second creates a generated MP4 and two revisions bound to its actual bytes.
Revision 2 adds the withheld replies to the fourth point. Both preserve the gap.

```sh
mkdir -p outputs
python demo/match_exchange.py outputs/example.json
node "$kit/check.mjs" outputs/example.json "$kit/example.json"
python demo/match_exchange.py outputs/recording-study --with-recording "$kit"
TENNIS_MATCH_KIT="$kit" python -B -m unittest tools.test_coach_exchange
```

## Full match editing

Use `local_editor.py scorecards` with the current ledger revision and reviewed
score input to build pre-point labels. The original edit stays available
when using **Trim prep & failed attempts** or `render --play-only`. Review the
source mapping with `--plan-only`. Tagged BT.2020 PQ and HLG inputs use the
same tone map on the review copy and the final SDR output. An explicit request
for the final version means delivering the verified movie. See the
[editor workflow](skills/tennis-point-edit-review/references/local-editor.md).

![Scoreboard, serve speed and note templates with fictional data](docs/images/scoreboard.png)


- Cuts individual points while keeping the first dead ball and necessary reactions.
- Separates visual outcome, adopted ruling, rules-based score and onsite notation.
- Prioritizes the last effective point for game attribution while independently verifying the point-by-point chain; unresolved material questions remain on a usable review timeline.
- Provides full/review timeline toggles with one integrated local answer list; external editors use offline HTML.
- Derives five statistics pages from point and shot events, including FH/BH outcomes,
  independent UE/FE classification, and movement counts **within UE**.
- Checks every included serve for launch speed and keeps unsupported readings unknown.
- Reuses the navy/lime scoreboard, review labels, notes and statistics templates.
- Exports identity-bound originals through one H.264/AAC encode; precision checks use native ROI pixels and original PTS.
- Reclaims newly owned procedural images after persisted observations and key-evidence promotion through the [stage-cache lifecycle](skills/tennis-point-edit-review/references/stage-cache.md).

Rendered edits without a source timeline can use [deterministic seam reconstruction](skills/tennis-point-edit-review/references/rendered-video.md)
to propose editable clip ranges while preserving every frame. Cut detection is
separate from tennis point recognition. Invisible edits and ambiguous transitions
still require inspection. Before outcome recognition, the skill prepares an
[initial labeling surface](skills/tennis-point-edit-review/references/initial-labeling.md).
The agent can label points first. You can also begin in
offline HTML or the local workbench and hand back complete or partial answers.

An explicitly selected [optional vision pilot](skills/tennis-point-edit-review/references/optional-vision.md)
adds bounded ball/court observations and bounce proposals while preserving the
agent-led route. It uses source PTS, keeps abstentions, maps rendered-input
references and creates a separate unconfirmed Courtside experiment. It is not
automatic whole-match segmentation or line adjudication. See the
[component research](docs/cv-component-research.md) and [milestone report](docs/cv-research-milestone.md).

The workflow resumes from the current stage and defaults to stage checkpoints,
with inspected deliverables, the current/next stage, and a question asking whether to proceed.
When stage 2 needs human review, continue through stage 3 and deliver its verified
review timeline and chosen answer surface together before waiting for review answers.
An explicit request enables continuous execution; required references and checks
still apply. Stage 1 delivers the complete point-cut timeline and keeps its ledger
as an internal log. Stage 2 performs point adjudication, scoring and basic graphics.
Stages 3–4 repeat review and recalculation as needed. Stage 5 prepares all statistics,
speeds and timing; stage 6 builds panels and speed overlays together; stage 7 verifies
the result. Later exception review covers unresolved points or problem games that still disagree
with the supplied final score after the agent's own checks.

After editing is complete and the user's final export succeeds, the agent lists
job-specific disposable files and asks whether to clean them up. Deletion requires
explicit confirmation, including in continuous mode. The [cleanup workflow](skills/tennis-point-edit-review/references/cleanup.md)
preserves original media, the final video, statistics, the reopenable project and
its dependencies, and all skill content; it verifies integrity and reports net freed space.

The current skill is **2026.12.27-v30**. See the [bilingual serve-speed explanation](docs/serve-speed-explained.md) for event timing, collision handling, physics, required recovery attempts, complete 3D screening and evidence-only/N/A labels.

The previous release combined the local endpoint/vision/review improvements with the cloud v27.0 serve-speed pipeline. The [integration record](docs/v27-integration.md) describes the retained behavior and validation boundaries.

The [comprehensive serve-speed architecture](skills/tennis-point-edit-review/references/serve-speed-pipeline.md) adds joint toss/contact/flight reconstruction, separate source/capture clocks, full 3D path integration and [conditional uncertainty](skills/tennis-point-edit-review/references/serve-speed-uncertainty.md). The [API guide](skills/tennis-point-edit-review/references/serve-speed-joint-api.md) distinguishes implemented helpers from reviewed camera/tracking/render adapters. Synthetic recovery tests demonstrate numerical behavior, not radar accuracy.

ChatCut, **Premiere Pro** and a standalone pipeline are primary editing choices.
The [environment contract](skills/tennis-point-edit-review/references/editing-environments.md)
selects an editor separately from its graphics implementation. Premiere has explicit
legacy CEP/ExtendScript and newer UXP routes, with a terminal-only interaction
contract and fresh-machine setup guidance. The agent does not need Computer Use.
The [Premiere guide](skills/tennis-point-edit-review/references/premiere-pro.md)
contains setup and execution instructions; the
[graphics contract](skills/tennis-point-edit-review/references/graphics-adapters.md)
covers editable native graphics and rendered overlays. Default hybrid graphics
combine native editable scores/labels where qualified with rendered statistics.
Available graphics controls depend on the host version and template; the agent
checks these before building the timeline.

The standalone [Courtside workbench](skills/tennis-point-edit-review/references/local-editor.md)
ships inside the skill: a local timeline, source/edited playback, decoded frame stepping,
cursor-snapping clip trims, Ctrl/⌘ multi-selection, Shift range selection, fit-to-view logarithmic zoom, game-lane navigation, overlay timing, full/review ripple-hide views and revisioned JSON handoff. Export the full master timeline or join selected clips in master order; review/playhead focus stays independent of the export selection. User exports are always available; only unsolicited agent renders wait for outcome and statistics confirmation to avoid redundant temporary videos.
Agents operate it entirely through the bundled CLI; users review in a browser.

## Preview

![Serve and third-shot panel with derived mock statistics](docs/images/stats-serve.png)

![Rally and shot outcomes with derived mock statistics](docs/images/stats-rally.png)

The default panel has **5 pages, 39 main comparison rows, 8 seconds per page**.
Higher/lower comparison rules choose the highlighted main value; descriptive
distributions stay neutral. See [all five pages](docs/gallery.md).

New jobs use the saved checkout’s ignored `outputs/` folder, with one directory per
match. Explicit user directories take priority. See [job storage](docs/job-storage.md)
for CLI defaults and verified relocation.

## Install and use

This repository keeps its independently installable package under
`skills/tennis-point-edit-review/`. From a clone, a compatible Skills CLI can install it:

```sh
npx skills add . --skill tennis-point-edit-review
```

Local-path installation is supported by the [Skills CLI](https://github.com/vercel-labs/skills).
You can also copy the **whole skill folder**, including references, examples and
scripts, into a skill directory supported by your agent.

In ChatCut, ask the connected agent to save/update this folder as your personal
workflow Skill, then select it from **My Skills**. A generic skill installation
does not install ChatCut's editing capabilities: actual editing needs a connected
video editor, media access and visual inspection.

For a full match you might ask the agent to use your chosen editor.

> Use the skill at `<skill-folder>/SKILL.md` to edit `<source-video>` in Premiere Pro.

The editor choice is optional. The agent reads the workflow and setup guidance
from the complete skill package, inspects the media and available tools, and
asks only for necessary unresolved information or a required manual setup step.

## Repository layout

```text
skills/tennis-point-edit-review/  Complete portable skill package
  SKILL.md                      Workflow entry and required references
  references/                   Match rules, workflow and editor setup
  examples/                     Seven canonical JSX components and review HTML
  scripts/                      Evidence, scoring, aggregation and checks
                                Optional Premiere interchange, terminal MCP and graphics adapters
demo/                           Reproducible fictional data and screenshot renderer
docs/                           Gallery, publishing and synchronization guides
tools/                          Validation, packaging and conflict-aware snapshot sync
.github/workflows/              Automated validation
```

## Reproduce the demonstrations

Continuous integration uses Python 3.12 and Node 22. Install FFmpeg and ffprobe before running the tests.

```sh
python -m pip install -r requirements-dev.txt
npm ci
npm run demo:build
npm run demo:capture
python tools/validate.py
npm run check:adapters
npm run check:local
npm run check:coach
```

The renderer compiles the **actual JSX templates**, with a fixed preview frame.
Screenshots are captured by Playwright CLI; no alternate hand-drawn panels are used.
A local browser is required; if none is available, install one using
`npx playwright-cli install-browser chromium`.
Generated working pages are ignored under `output/playwright/`; selected PNGs
are kept under `docs/images/`. See [demo notes](demo/README.md).

## Maintain one source and sync deliberately

Use this Git repository as the durable, reviewable source. The account-saved Skill
is a reusable copy managed by ChatCut, **not a Windows folder that Git can watch**.

You can still update the account first, then ask an agent to retrieve its complete
package, compare it with this repository, merge changes, run checks, and commit.
That is an explicit sync operation, not automatic bidirectional synchronization.
The included helper handles exported files and conflicts; it does not log in to
ChatCut or push to GitHub. See [the synchronization guide](docs/synchronization.md).

## Scope and limits

Match scoring covers singles with regular or short sets, advantage or no-ad, timed play and point tiebreaks. Coaching also supports fixed doubles teams with individual shot ownership. Adapt formal doubles rules and service order explicitly. Check score and stroke evidence in the source. Estimated launch speeds can differ from radar readings.

## Contributing and license

Read [CONTRIBUTING.md](CONTRIBUTING.md). Code, skill text and original demo assets
are available under the [MIT License](LICENSE). External articles, brands and
installed dependencies retain their own licenses; see [notices](THIRD_PARTY_NOTICES.md).

Repository organization draws on the self-contained skill folders used by
[Anthropic Skills](https://github.com/anthropics/skills) and
[Remotion Skills](https://github.com/remotion-dev/skills). No upstream skill or
template code was copied for this packaging work.

## English and Chinese output

All seven overlay templates, five statistics pages (39 rows), review HTML and
comparison tables support English and Chinese presentation. The agent uses the
main interaction language unless a rendering language is explicitly requested.
The studio UI language remains independent. See the [output-language guide](skills/tennis-point-edit-review/references/output-language.md)
for API options, terminology and regeneration rules.
