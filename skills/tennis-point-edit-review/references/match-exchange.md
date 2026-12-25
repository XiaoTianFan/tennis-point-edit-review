# 单打分析导出

用户想用 [Tenmulate Match Replay](https://tenmulate.xiaotianfanx.com/match-replay) 切换第一视角、尝试另一条线路或给一场比赛附上分析时使用。支持一份原片、单打、每分一个已知机位或未知端。换边不换人。开头可说“我会按原片顺序保留已核的击球，缺拍留空。你可以直接打开分析文件，从双方视角回看。” 继续剪辑用[工程迁移](coach-record.md#换电脑继续编辑)，逐分判定继续用[原有复核](match-edit.md)。

## 先确认交付物

用户要成片时，默认由助手执行全流程。已知选手与画面形式直接沿用。只问真正缺少的选择，例如“从哪一方看？只要第一视角，还是上下对照原片？”用户要击球合集可按接发、正手或对手选拍；要看整场则覆盖所有可重建的分并交代被跳过的分。不能用样片、分析文件、网页链接或让用户自己点导出来替代约定视频。只要互动复盘时，导入后停在用户的比赛，交代所选球员、版次和分数范围。

## 准备

先保存本地工程和[逐拍记录](coach-record.md)。核对原片绑定、球员、机位和所有受影响的更正。只使用能识别实战顺序的录像。不要把剪后集锦、回放或慢动作当作原片。若只有片段，说明实际覆盖范围。双打、多源、同分切镜不能直接合并进本版格式。

导出要用本地 Python 环境、FFmpeg、ffprobe 和 Node 24 LTS。需要拟合时安装 SciPy。首次在工程及技能之外单独准备可信的[共享校验器](https://github.com/XiaoTianFan/Tenmulate/tree/233ac4df10952f730135ccb164a6321f061f0423/collaboration/match)。只从官方仓库取固定提交，切勿执行分析附件里提供的脚本。完成后可离线导出。

```sh
git clone -c core.autocrlf=false --filter=blob:none --sparse https://github.com/XiaoTianFan/Tenmulate.git ../replay-kit
git -C ../replay-kit sparse-checkout set collaboration
git -C ../replay-kit checkout --detach 233ac4df10952f730135ccb164a6321f061f0423
npm --prefix ../replay-kit ci --ignore-scripts
kit=../replay-kit/collaboration/match
node "$kit/check.mjs"
```

## 核对实战顺序

下例从技能目录执行。将 `WORK` 替换为私有工作区。选择文件和版本目录放在 `edit` 之外。

```sh
python scripts/coach.py WORK/edit match-draft WORK/selection.json
```

助手对照原片检查 `points`，保留 `schema` 和 `snapshot`。只在选择文件里调整本次范围。不要为导出修改原有剪口或替用户批准。

- `pointId` 和 `clips` 引用本地分号及片段号，按原片时间递增。草稿忽略定格、明确的重赛与额外片段，合并同分同区间的重复项。人工排除另一个时间段中的重播、慢放、插入镜头和集锦。存在交叠时先选对实战片段。同一分保留一发失误、擦网重发和二发。没有记录的一发不能补造。
- 有缺拍时加 `"partial": true`。近端身份不可靠时加 `"unknownEnd": true`，可以按时间查拍，不能从这一分启动第一视角。不能确认击球者时不把猜测写成已核。
- 有时间而无可用击球时自动保留 `gap`。已知缺一整分且没有片段时，在正确位置插入 `{"pointId":"gap1","clips":[]}`。若该分仍有复核行，沿用其分号。否则设独立稳定编号，日后补录沿用。不要按休息时长猜缺几分。
- 默认 `coverage` 为 `excerpt`。只有逐拍记录的 `scope` 为 `full`、原片及核查记录覆盖整场分序，且已明确所有缺分，才用 `whole-match`。整场分序完整与每拍完整分开判断。不得用片段计算整场结论。

## 生成与更正

```sh
python scripts/coach.py WORK/edit match-export WORK/series --selection WORK/selection.json --kit "$kit"
```

新版校验器支持最大 32 MiB 的分析 JSON。旧版接收端请在导出命令末尾加 `--max-mib 16`。超限时停止导出，保留原始工程和已发布版本，不会自动删减逐分记录。选择文件和私有编号表仍限 16 MiB。

用新目录开始，沿用同一目录更正。默认 `matchRef` 为空。只有比赛服务已提供对应的不含个人信息的编号，才在第一版传 `--match-ref`。不要填人名、文件名或链接。命令汇报文件路径、摘要、版次、实际拍数与各类缺口。核查 `outsideSelection`、`candidates`、`unrepresentable` 及 `unavailableTracks` 对应的缺失情况。需要时回到原记录补核。

手动复盘只交付一份本地 `replay.json`。在上述 `match-export` 命令加 `--replay-file WORK/replay.json`。如果要上下同步，另加 `--edited-video WORK/out/review.mp4`，保留该视频相邻的导出回执和工程快照供核验。交付时只附对应 MP4，不交付私有目录。剪辑改过就重新核验并生成新文件。不要把视频交付回执 `*.replay.json` 当作复盘数据。

打开 [Tenmulate](https://tenmulate.xiaotianfanx.com/match-replay)，选择「上传 JSON」，选复盘文件并可选同一次导出的 MP4，点「打开比赛」。不用输入链接或摘要。上下对照立即可看，「镜头与剪辑」中可换上下位置、隐藏或补选视频。旧版 `analysis.json` 可单独用或配原片，精剪另需配套的 `cues.json`。单文件 `tenmulate-local-replay/v1` 最多 48 MiB，保留原始分析及辅助数据字节，不能代替比赛服务或跟随文件夹中的标准分析。

如有晃动且已完成[双重核对](coach-measurements.md)，可在导出命令加 `--stabilize-view VIEW`，多个机位分别指定。只对该固定机位的已核观测帧和机位首帧重读原图。先核对手工确认的首帧标记，再按真实显示时间校正工作副本内的像素，重新拟合后报告 `stabilizedPictures`。不修改原标注、原始时钟或比分。未确认、切镜或配准不稳时停止本次校正，复核后重试，或按原手动流程分开导出。不要对已稳定到参考图的坐标重复校正。

## 生成第一视角视频

使用支持 `window.tenmulateReplay.version === 1` 的网页。普通入口初始为空，可选上传 JSON 或打开样例。代理从空页加载本人指定的文件，绝不打开样例代交。手工导入仍可直接选 `analysis.json`。无需将原片、私有目录或附件上传到外部存储。

只希望在网页中复核时，支持 WebMCP 的浏览器可先用 `tenmulate_replay_status` 检查 `canPrepare`，再用 `tenmulate_prepare_replay` 预设导入。传分析文件的 `sha256`、`viewer`（按文件顺序 A 或 B）、`layout` 和所需剪辑参数。用辅助文件时加 `cuesSha256`。工具只接收参数，不传文件内容或本地路径。返回 `awaiting-local-files` 时，仍需用获授权的本地文件控件选取对应文件、打开比赛并核实结果。无法选取文件时不要把弹窗当作已导入。用户要成片时优先走下面的自动客户端，无需浏览器提供 WebMCP。

自动交付默认使用正式复盘页或指定的本地新版站点。原版 `--engine` 离线包适合复现旧镜头，不含新增的跟踪范围、注意力、脚步、触地后模拟和上下互换。仅需旧版离线复现时再[下载固定引擎](https://courtside-replay-lab.vercel.app/engine/f870364b0bc5b4881c2adf167f53f03e3be2713cdb5d5284a33522640244ef61.tgz)并加 `--engine WORK/tenmulate.tgz`。引擎大小与 SHA-256 在读取工程之前校验，浏览器上下文断网。回执含 `engineSha256`。

```sh
python -m pip install "playwright>=1.61"
python -m playwright install chromium
python scripts/replay_render.py WORK/pov.mp4 --project WORK/edit --selection WORK/selection.json --series WORK/replay-series --cues WORK/cues.json --replay-file WORK/replay.json --kit "$kit" --viewer A --layout pov
```

先按前文起草并复核选段。命令自动生成或复用独立系列，打开隔离浏览器，加载文件并校验两份摘要，核对预期分数、视点、范围及画面尺寸，在本机逐帧渲染。输出要求新文件。浏览器只支持 WebM 时在本地转成 MP4。校验完整解码、帧数、时钟及音轨，交付视频，随附 `.replay.json` 的范围和省略情况。未支持该接口的旧网页应提示缺少能力，用本地新版站点重试。不可将预览或失败回退称为完成。

- 可用支持 v1 的正式页，或指定 `--site http://127.0.0.1:4173/match-replay` 连接本地 Tenmulate。已有受用户授权的本地调试浏览器时，可加 `--attach http://127.0.0.1:9222`，要求恰有一个同地址空白复盘页。不要探测或接管未知会话。默认新建隔离浏览器。可传 `--chromium` 选择已安装的可执行文件。
- 上下对照改用 `--layout comparison --recording WORK/original.mp4`。只用生成分析的原始字节，大小、摘要、时长不符就停止。剪后 MP4、工作副本和转码后的 SDR 都不能冒充原件。原声须用户选择，`--audio` 仅支持 1 倍速且容器、音轨受支持时使用。单独第一视角无需视频。
- 已有单文件可用 `--replay WORK/replay.json --layout comparison --cut editor --recording WORK/out/review.mp4`，省去 `--analysis`、`--cues` 和摘要选项。加 `--video-below` 让实拍在下。单画面省略视频及上下顺序。工程模式仍在本地写入独立 `--cues`，可另加 `--replay-file` 交接。
- 已有导出可用 `--analysis WORK/replay-series/r0000000001/analysis.json` 替换 `--project`、`--selection`、`--series`，用 `--sha256` 或同名 `.sha256` 核对。`--cues` 可选，另有摘要可加 `--cues-sha256`。如需更正，使用当前版的 `--previous` 和新提示文件路径。
- 如用户指定训练馆，当前网页支持 `--venue practice-hall-1`（1 号馆）或 `--venue practice-hall-2`（2 号气膜馆），只影响本次预览或导出。未指定时省略。纯图解和旧版离线引擎不传该项。
- `--first 1 --last 4` 以 1 为首分，含两端，不给范围则全选。`--cut full` 保留已选原片区间，默认 `compact` 精简等待和已被替代的发球，`--cut highlights --actor viewer --stroke return` 选择接发特写。`--min-shots` 限制最短回合。前后留白 `--lead-ms`、`--tail-ms`，`--speed` 0.25 至 2 倍。`--eye-height`、`--setback` 单位米，`--fov` 水平角度，0 自适应，`--tracking` 0 至 1.25，默认 1 沿用原镜头。`--ball-focus`、`--opponent-focus`、`--target-focus` 取 0 至 2，默认 1，按触球、来球、出球与落点阶段动态调节。`--split-step` 和 `--footwork` 各取 0 至 1，第一视角及其对比视频均默认 0.25，可分别设为 0 关闭。手动调整请打开「设置 → 镜头与剪辑」。优先依据支撑标记，缺失时估计。落地或触网后的延续画面、视线与脚步都仅用于显示，不进入技术统计。只把机位高度当作视角参数，不用它推定真实身高。短回合优先按触球、弹地和实际终点检查，缺乏轨迹时报告缺口。

网页缺少复盘接口时不传文件、不打开样例，改用兼容本地版本。浏览器核验或渲染超时也不算交付。先检查磁盘空间及进度，用 `--first` 和 `--last` 试跑短区间，再用足够的 `--timeout` 秒数重跑原定范围。不要把试片当作全片。

## 选择来源、视角和交付方式

追溯某一拍时查 `plan.contactIndex` 或 `render.contactIndex`，按 `point`、`shot` 关联 `review`。用 `pointId`、`shotId` 找源记录。`origin=opening` 只在本地提示文件，不能拿拍号当共享文件下标。`clip` 从 1 开始，空值表示剪掉。`frame` 从 0 开始，用 `frame / fps` 定位成片秒数。未保留或没有对应输出帧时为 null，回查 `tMs` 原片时钟。

在支持 `inspect` 的空页上，`--plan-only` 也能检查零帧筛选。读取 `plan.review`，按 `point`、`shot`（从 1 起，包括本地补示的发球）和 `tMs` 原片时钟定位。`retained` 表示该时段保留，未必有三维球路。`gap` 无拍号，时间可能为空。`reset`、`tooShort`、`outsideCut`、`filter` 先查发球替换、最少拍数、成片范围和筛选条件。`noFlight` 回查触拍、飞行、落点和剪口。`unknownEnd` 核对换边。`noView` 先找视点球员足迹，确实缺失可说明三维球场方案。勿擅改视角或降低证据门槛。零帧计划不得作为成片交付。核验成功后从 `render.review` 报告实际缺项。

用户在已剪工程中要求生成 FPP，先读取当前工程、审批与逐拍证据。已说明人物或要保留的版式就沿用。只有结果确实不明时才问一句，例如“需要单独第一视角，还是上面放实拍、下面放第一视角？” 自行核对点序、身份和原片。模型可直接读取原片时优先原生视听，只为定位争议或校准时钟、空间补取帧。已验数据按版本复用。

- **先查覆盖**。去掉命令里的 MP4 输出路径，加 `--plan-only`。读取 `pointNumbers`、`skipped`、`clips` 及 `coverage`。分别汇报总触球、有轨迹、缺视点、入选、仅时序和额外估计数。只渲染了几拍便说明是哪几拍，不得把它说成完整一场。缺失严重时先复核仍可恢复的证据，再用同参数带输出路径生成影片。
- **只做交互**。在已授权本地浏览器使用 `--attach http://127.0.0.1:9222 --open`，不写输出路径。返回 `opened: true` 且 `rendered: false`，视点与选段交还用户。单独传 `--attach` 加输出路径则在该浏览器中渲染，分块读取并校验结果。出现多个同址页面、样例或已打开的工程时保留其状态，改用隔离浏览器。禁止修改下载管理器、接管未知会话或关闭用户标签页。
- **对照交接**。交互复盘时，同一页面可直接沿用已校验的原片或计分成片。核对 `attachedSha256` 与本次选片一致。切换原片和成片必须重选，导出时再次验片。
- **保留有击球时间但缺少三维证据的实拍**。请求保留时，对照布局加 `--retain-timing`，四种剪法均支持。`--cut highlights --actor viewer --stroke return` 只保留目标接发，精简剪法仍去掉重发与空等。下方仅随时间显示已知事件、当拍站位与落点。分别报告 `coverage.selected` 三维击球数、`renderedTimingOnly` 仅有时序的击球数和 `timingClips` 全段使用时序图的片段数。无有效击球时间的空缺始终跳过。
- **选画面**。`pov` 为第一视角，`court` 为三维球场，`comparison` 和 `court-comparison` 在对应视角上方加实拍。工程模式自动找到已绑定原片，也可给 `--recording` 指定同字节文件。
- **全程实拍与时序图**。若三维证据稀疏、希望全程保持同一视图或设备不支持 WebGL，可选 `--layout diagram`，支持四种剪法，自动保留有时间依据的片段。上方为已核视频，下方始终为事件示意图。不得开启 `--projections`。`review` 中 `reason=diagram` 表示主动选用图示的可用球路。`tracks` 保留已有轨迹数，`selected` 应为零。用户要求第一视角时须先说明缺口，不能自行把图示当作第一视角交付。
- **三维镜头**。默认在每段连续画面内按已支持的击球位置一次取景，兼顾深站位接发。手动固定可用 `--orbit 0 -7.6 -2 24 15.5 --court-fov 100`，依次是目标横纵米数、方位角、仰角、半径米数和水平视角（35–135°）。场馆墙面限制后退距离，扩大视角仍可纳入更宽的范围。固定后先复核最深和最偏的触球。`--fov` 只用于第一视角。
- **保留剪辑及计分板**。在工程命令用新提示文件路径，加 `--layout comparison --cut editor --edited-video WORK/out/review.mp4`。脚本读取相邻的 `export.json` 和 `project-snapshot.json`，异地保存时另传 `--edit-receipt WORK/out/export.json`。也可于 `match-export` 时加 `--edited-video` 和 `--replay-cues`，以后从 `--analysis`、`--cues` 加 `--cut editor --recording WORK/out/review.mp4` 交付对照。仅接受经核验的成片、相同原片和工程快照、未改的裁剪方案。按原片时间重建动作，按成片时间取实拍与保留的声音。跳过静帧、未选区间、缺口与无可用视角的区间。非顺序合集或任意重编码无法建立映射，回到已核工程重新导出。两条时间线的片段均记入回执。
- **验证交付**。浏览器编码完成后核对字节摘要。按实测格式在本地把全范围画布或 WebM 转为有限范围 BT.709 H.264，核对完整解码、尺寸、帧数、时长、音轨和最终摘要。看首尾及跳剪前后，重建标签不能遮挡实拍记分牌。视频链接与回执一起交付；未生成或未通过校验就明确说明，不以网页或 JSON 替代。

## 可选本地运动信息

若已核标定仅支持触球高度或过网余量的范围，时序图仍可显示估计。触球高度指球心离地，过网余量指球底高出网带的距离。二者均来自原片校准后的独立检查。`heightBands` 以厘米向外取整，`contactCm`、`clearanceCm` 缺项为 `null`。过网余量须等到 `visibleFromMs` 对应的原片观测结束后才能展示。检查 `heightBandShots` 和 `omittedHeightBandShots`。区间仅反映扰动敏感性，不能按置信区间、精确高度或压线依据解读。

原片时钟可靠且可复核的二维图像点存于本地 `imageMarks`，每拍最多 64 个，最多占 2 MiB。先保留缺少三维证据的拍，再保留已有轨迹的拍。只用原始观测。记录原画宽高与 `[tMs,xPx,yPx]`，原点在左上角。时序图只画当前时刻之前已观察到的点，切换场地端别不翻转原机位。关闭球路显示可隐藏。统计 `imageMarkShots` 和 `omittedImageMarkShots`。不可从该图推断过网、三维深度、速度或补画回球。

新剪辑的 `editor.frameClock` 记录成片帧率分数和总帧数，各段用 `[inFrame,outFrame)` 标出成片画面。核对回执 `editFrames`，不要把原片毫秒直接向下取整当作成片帧号。完整连续、原速且时长一致时，现场声沿用同一成片时钟。局部导出不得借用相邻片段的声音。旧提示文件按展示时间戳兼容读取。

有原片时钟、已核有效落点及直接接发证据的开场发球，若发次未知且轨迹不可靠，可用 `opening.timingOnly=true` 保留图像点和高度区间。必须保持 `track=null`，不得虚构发次、补抛物线或提升共享覆盖。

长任务约每 10 秒向标准错误输出阶段、阶段内进度及可用的剩余秒数，之后分别报告传输、MP4 处理与完整检查。阶段到达 100% 不代表交付成功。只用成功退出后标准输出中的最终回执和已验证文件确认交付。

对只缺发次的已核有效发球，必须有同一剪口内接发的直接关联、原片时钟和有效落点，才可在本地复盘补示。发次仍未知，不能提高正式覆盖。`--projections` 仅在用户明确选择额外估计时启用。需要标定、复核后的接触与落地、至少 12 个飞行观测、留出验证及多种深度和时间扰动复算。若地面支撑、触球高度和过网区间均可独立核对，按已核时刻加入触球观测，留出三分之一的飞行观测。触球高度、过网时窗或余量与区间冲突时不画。预览中的球员脚步估计独立筛查。告知误差和敏感性，不把这些估计用于计分、测速、技术归因或训练标签。

对新系列使用 `match-export ... --replay-cues WORK/cues.json`，可单独生成上述输入。普通分析仍按原版格式校验，拟合样本间距约 50 ms，受解算分辨率限制。只拼接独立复核且与下一触球位置相符的上升段，采样止于对手触球之前。不跨剪口、缺口或未核实的接续；未通过拟合的球保留时序和已知落点，不能用演示轨迹或最后赢家补全。

本地 `tenmulate-replay-cues/v1` 上限 8 MiB，绑定分析原字节摘要、分析 ID 及版次。按分保存保留区间，按拍保存接续、回合阶段、旋转依据、原片时钟、二跳时间、回应启动、经校验的脚步支撑点和已采纳的发球初速。左右手取已知档案，未知保持未知。无姓名、私有编号、路径、证据原文。检查 `fittedRebounds`、`rejectedJoins`、`timingOnly`、`missingStances` 等实际报告，零值可能省略。数据须与本版逐分逐拍对应，仅供用户本地选择。与 `private.json` 分开，两者都不进入比赛附件或跟随目录。普通版与精细版取样可能不同，勿中途切换累计发布策略。

## 边核边看

可选。在新系列内先交付少数已核的分。按已核顺序累计导出，`--through N` 含前 N 个位置，已知缺分也占位置。最后一次可省略此参数。以下例子适用于已核前四分、总共至少四个位置的选择文件。

```sh
python scripts/coach.py WORK/edit match-export WORK/series --selection WORK/selection.json --kit "$kit" --through 1 --follow-dir WORK/points
python scripts/coach.py WORK/edit match-export WORK/series --selection WORK/selection.json --kit "$kit" --through 4 --follow-dir WORK/points
```

选工程和私有系列以外的专用本地目录。每版包含完整前缀，在同一文件系统内用硬链接一次发布，依次为 `r0000000001.json`、`r0000000002.json` 等。标注未完成或后续选择有改动时重新起草并复核，已交付前缀须完全一致。追加时自动核对前版原字节摘要。发布中断后原样重试。文件系统不支持硬链接时，使用系列中的独立分析 JSON。

浏览器提供「跟随分析文件夹更新」时选择 `WORK/points`，仅授予读取权限。也可手动打开首版，再按版本逐个追加。等待新分时开启连续播放可自动续播。旧分更正、重排、换源或跳版须重新打开完整文件，不能自动替换已看的分。不要共享整个工作目录。

## 更正

更正示例。先保存、核对工程变更，重做选择并复核。取上一版的实际摘要，勿自行重排 JSON 或修改旧版。

```sh
python scripts/coach.py WORK/edit match-draft WORK/selection-2.json
previous=$(cat WORK/series/r0000000001/analysis.sha256)
python scripts/coach.py WORK/edit match-export WORK/series --selection WORK/selection-2.json --kit "$kit" --previous "$previous"
```

- 原样重试返回相同版次和字节。分析内容有变才新增一版，`previousSha256` 指向上一份文件原字节。保留完整私有目录。误删、混入文件、摘要不符或并发更改时，先核对最新状态并恢复可信备份。不要清空历史来覆盖冲突。
- 保留原球员、分和拍的本地编号。重命名标签、插入前一分或修正击球时刻不应把另一拍套进旧编号。新增事件用新编号。读者按数组顺序播放，编号只用于引用。更换原片、工程、球员身份或目标比赛要新开系列。
- 比赛服务附件交付 `r0000000001/analysis.json` 或指定版的同名文件，另行提供 `analysis.sha256` 的值。直读无需账户。经比赛服务传递时须核实权限、当事人对应关系、同意和原片身份，由服务分别处理录像与分析。下载后核对独立摘要。只分享获准的版本，不传选择文件、`private.json`、整个目录、编辑工程、个人档案或访问凭据。摘要可发现字节变化，不能证明发送者身份。导出不联网，不写比赛结果、等级或批准状态。

## 时间与证据

`tennis-match-analysis/v1-draft.1` 使用 UTF-8，最大 32 MiB。原片身份取实际字节 SHA-256 和大小。时间从原片容器起点算起，毫秒区间左闭右开。工作片裁切偏移加回一次，已核原声与原片时钟可保留帧间事件。其他标记回查实际播放画面的原始展示时间戳。变帧率不能用工作帧号直接除以标称帧率。时刻碰撞或来源不符时回原片核对，不人为平移。

只导出 `reviewed` 且有明确置信度的击球。发球须知尝试次数，擦网重发不换次，一发失误后才是二发。严格核实发球到终结拍的连续关系。逐分胜者只取已解决的本地复核，未知留空，不由最后一拍、转播、统计或模拟结果补出。剪辑、复核和训练库保持原状。

球场单位为米，原点在网中央地面，从原片近端看向远端时右为正 x、前为正 y、高为正 z。只带通过校验的地面投影和已核的首次落地。像素、区间或单独高度不能生成球路。重新拟合通过的三维样本标 `estimated`，普通导出止于首次落地，精细导出可保留独立支持的反弹。不可靠位置留空。向用户说明可复盘的分拍、缺口、换边与估计范围。区分原始证据、插值和试打。
