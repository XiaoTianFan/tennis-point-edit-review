# Courtside · 网球视频教练与逐分剪辑

**看清改变回合的那一拍。** 先用原声和画面理解攻守变化，再把判断连到原片、对照分和可以记分的练习。可随时回到同一工程核分、修剪和导出。

[English](README.md) · [技能入口](skills/tennis-point-edit-review/SKILL.md) · [试用两段合成练习](https://courtside-match-lab.vercel.app/) · [演示图库](docs/gallery.md) · [账户同步](docs/synchronization.md)

![逐拍复盘、时间线和三维估计](docs/images/coach-replay.png)

这里使用虚构球员、程序生成的练习和脚本数据。演示已做好分析，无需上传个人视频。

## 从一个比赛问题开始

> 我穿蓝衣发球。对方怎样接发会让我退到场外？请各找一分成功和失败的应对，给我一组周六可以记分的练习。

助手先[直接观看视频并听原声](skills/tennis-point-edit-review/references/native-review.md)。从成败两面找可比的来球，给证据、分母和其他解释，再提出可以复测的建议。单分能说明一个选择，不能独自证明稳定弱点。只有精确取时、辨认小球或解决冲突需要时才做局部量测。模型及音视频读取能力由运行环境提供。参见[教练方法](skills/tennis-point-edit-review/references/coaching.md)。

| 工作台 | 试一试 |
|---|---|
| 回放 | 点落地声或触球时刻，旋转估计球路，对照过网余量。 |
| 球场标定 | 拖动交点、网柱、网带，换镜头后重新检查。 |
| 分析 | 按人和阶段筛选，从热区与矩阵回到原分，查看压力转移、有效次数与整分得分率。 |
| 对照 | 对齐两次触球，比较站位、落地前后用时及后续处理。 |
| 球员 | 跨场复用私人档案 ID，按对手看趋势，设计能计分的练习。 |
| 剪辑 | 核分、调整剪口、重新排序或导出代表分。剪辑和教练页都能切换比赛。 |

完整轨迹依据不足时，部分高度仍可能有条件区间。镜头运动、遮挡和时钟冲突也可能让它保持未知。画面读数、估计值和正式判断分开保存。详见[研究依据](docs/coach-research.md)、[实测与验证](docs/coach-evaluation.md)和[量测条件](skills/tennis-point-edit-review/references/coach-measurements.md)。

## 本地试用

建议 Python 3.12、Node 22、FFmpeg 和 ffprobe。在仓库根目录生成三次练习，再运行屏幕给出的启动命令。

```sh
python -m pip install -r requirements-dev.txt
python demo/coach_demo.py outputs/practice
```

使用自己的视频时，助手可以根据[逐分与逐拍记录](skills/tennis-point-edit-review/references/coach-record.md)建工程。只有一分的兼容 MP4 可以先打开空白标注层。

```sh
cd skills/tennis-point-edit-review
python scripts/coach.py ../../outputs/first start /path/to/rally.mp4 --one-point --language zh-CN
python scripts/local_editor.py serve ../../outputs/first --library ../../outputs/history.sqlite3
```

保存到技能目录外。追加 `--also 工程目录` 可以同时打开多场。历史库可选，点击「存入历史」才记入。换电脑可以用[工程 JSON 配对原片](skills/tennis-point-edit-review/references/coach-record.md#换电脑继续编辑)，也可以单独交付回放、标注成片、训练简报或表格。交互演示的制作方法见[静态构建](demo/lab/README.md)。

## 在 Tenmulate 复盘

单源单打只需一份 `match.json`。助手可直接在 [Tenmulate](https://tenmulate.xiaotianfanx.com/match-replay) 加载这场球、交接互动网页或生成并检查成片。也可用本地「分析 → 比赛 JSON」下载，在网站「上传 JSON」选择它。先看比赛、版次、分拍数确认。原片可选。与精剪同步时，导出加 `--edited-video WORK/out/review.mp4`，同时选对应 MP4。无需链接或摘要，可换上下位置或隐藏视频。仍兼容旧版回放和分析。

在技能目录准备 Node 24 LTS 及本地媒体工具。`WORK` 是私有工作区，`MATCH` 替换成导出报告中的 `file`。首次准备校验器要联网，已有可用目录时可直接设置环境变量。

```sh
kit=$(python scripts/match_kit.py WORK/runtime/reader) || exit 1
export TENNIS_MATCH_KIT="$kit"
python scripts/coach.py WORK/edit match-export
python scripts/replay_render.py --match MATCH --viewer A --layout pov --plan-only
python scripts/coach.py MATCH report --player A --format html --output WORK/brief.html
```

按 `review.windows` 带原声复核缺口。核对 `plan.repairs` 的显示估计及 `plan.gaps` 剩余断球，`--no-continuity` 可查看未补线的结果。要求无断球时，核对选段和跳过项后加 `--require-continuous` 渲染。估计不写回统计。经确认后，可用 `python scripts/coach.py MATCH publish --profiles ID_A ID_B --library WORK/history.sqlite` 存入本地球员历史。缺日期时加 `--date YYYY-MM-DD`，按人映射实际 ID。跨场查询可用 `MATCH report --profiles ID_A ID_B --player ID_A --all-matches --library WORK/history.sqlite`。详见[交付指南](skills/tennis-point-edit-review/references/match-exchange.md)。

在当前网站的球员视角和三维场地回放中可加 `--venue practice-hall-1` 或 `--venue practice-hall-2`（气膜馆）。此项只改变本次场景，不改变用户的场地偏好或原始球路。

代理用 `--match MATCH` 或直接从 `--project WORK/edit` 载入。`--layout comparison --cut editor --recording WORK/out/review.mp4` 使用对应精剪，加 `--video-below` 将实拍移至下方。`--tracking` 上限为 1.25，`--ball-focus`、`--opponent-focus`、`--target-focus` 相对调整看球、看对手和预判落点，`--split-step`、`--footwork` 分别调整分腿垫步和移动起伏，第一视角均默认 0.25，设为 0 可单独关闭。新功能使用正式站或本地新版。

支持 WebMCP 的浏览器可在空页调用 `tenmulate_replay_status` 和 `tenmulate_prepare_replay`，按需准备本地文件对话框。预设导入还需核验文件。直接生成成片使用自动客户端，无需 WebMCP。

先看 `--plan-only` 返回的 `plan.review`。每条列出第几分、第几拍、原片毫秒、缺项原因和是否保留该时段。被筛选排除、缺球路和缺视点分开处理。零帧计划只用于排查。

用 `plan.contactIndex` 或 `render.contactIndex` 对照拍号与 `shotId`。本地补充的开场发球标为 `origin=opening`。用 `frame / fps` 在成片中定位，帧号从零算起。帧号为空时不要声称有精确对应帧。

新剪辑的提示文件同时记录原片时间和成片帧区间。原速、同帧率且覆盖全部成片时，逐帧保留已审画面，选 `--audio` 可连续保留现场声。无硬件加速的受信设备可加 `--software-gl`，请预留软件渲染时间。

想全程保持同一上下对照画面时，用 `--layout diagram`。上方为原片或已核精剪，下方为触球时序和可核位置。支持 `--cut editor`，无需 WebGL。

三维轨迹缺失时，时序图可逐步显示原机位中已复核的二维球位。每拍最多 64 个点，遮挡区间不补画。屏幕像素不用于计算速度和过网高度。

按[视频交付](skills/tennis-point-edit-review/references/match-exchange.md#生成第一视角视频)从已核工程直接生成成片。`replay_render.py` 从支持 v1 接口的空白复盘页导入本场分析，可选第一视角、三维球场，或在上方同步显示原片或已核剪辑版。只在用户主动选择时打开示例。交付前复核影片、分段、遗漏的触球及画面估计。

仅复现旧版镜头时可下载一次[固定版引擎](https://courtside-replay-lab.vercel.app/engine/f870364b0bc5b4881c2adf167f53f03e3be2713cdb5d5284a33522640244ef61.tgz)，原样保存并加 `--engine WORK/tenmulate.tgz`。客户端先核对大小和摘要，再从内存加载，在断网的隔离浏览器中渲染。无需解压或启动服务。交互复盘时去掉此项。

用 `--plan-only` 先核对分段，用 `--open --attach` 在指定浏览器中交互复盘，两者都不生成视频。`--cut editor --edited-video WORK/out/review.mp4` 沿用已核剪口与计分板。`--cut highlights --actor viewer --stroke return` 制作接发合集。`--projections` 仅在明确启用后绘制额外估计，结果不进入统计。辅助数据留在本机，单打附件格式保持不变。

对照复盘会把已验证的视频一并交给当前页面。若想保留缺少轨迹的实拍片段，在对照模式下加 `--retain-timing`。例如接发集锦用 `--cut highlights --actor viewer --stroke return`，下方按时展示击球、已知站位和落点。单列时序图与三维回放的覆盖量，跳过无时间证据的空缺。

新版分析 JSON 上限为 32 MiB。对方使用旧版时，加上 `--max-mib 16` 导出兼容文件。

用[单打分析导出](skills/tennis-point-edit-review/references/match-exchange.md)从已核的单源工程生成独立文件。在 [Match Replay](https://tenmulate.xiaotianfanx.com/match-replay) 打开 `analysis.json`，可从双方视角回看、换边和试打。缺分保留原位置，证据不足的球路留空。更正后可接续上一版，原片、工程、核分与批准状态不变。无需账号，导出过程不上传资料。另见[合成录像与双版本演示](README.md#export-a-reviewed-match-to-tenmulate)。

在「上传 JSON」中可直接选文件。长片可用 `--through 1 --follow-dir WORK/points` 先发布第一分，随后增加累计位置数。浏览器支持时选择「跟随分析文件夹更新」，其他浏览器可逐版追加。更正已发布的分须重新打开。机位轻微移动时先独立手标，再用「自动核对场地」交叉验证。确认后可按需在导出时加 `--stabilize-view VIEW`。本地 GPU 跟踪只在[对比试跑](skills/tennis-point-edit-review/references/optional-vision.md)显示有收益且质量已核时继续。

## 全场剪辑与计分

`scorecards` 使用确认后的账本生成每分开始前的计分板，保留字体、颜色和布局。导出框可精简准备和重发，不改原剪辑和复核答案。明确标记的 PQ、HLG 可转换为 SDR。要求最终版时直接导出并核验视频。

![计分板、球速和说明的合成示例](docs/images/scoreboard.png)


仅有剪辑渲染成片时，可用[剪口重建](skills/tennis-point-edit-review/references/rendered-video.md)确定性扫描已有剪口候选并保留全片，重建可编辑片段；剪口不自动等于一分。逐分片段形成后，agent判赢家前先备好[首次标注HTML或工作台](skills/tennis-point-edit-review/references/initial-labeling.md)。默认agent主导；用户选择人工先行时，可自行从零填写，再交回完整或部分答案。初始页与后续必要疑点子集分别保留版本及草稿。

首次简短引导 → 1逐分精剪并排入时间线 → 2判读计分与基础图层 → 3人工复核 ⇄ 4回填再核算 → 5统计与全量估速数据 → 6五页面板与球速图层 → 7合成验收。

默认在阶段完成后报告产物、自检、当前与下一阶段，并询问是否继续；阶段2有复核需求时直接完成阶段3的复核时间线与HTML，同批交付后等待复核意见。明确要求一口气完成时连续执行。阶段1交完整精剪时间线，暂不计分，账本留作内部log；阶段2由agent逐分判读核算并加基础图层。复核/回填可多轮往返；阶段5备齐数据，阶段6统一制作面板和球速图层。

每次剪辑结束、用户最终成片成功导出后，agent先列明本片临时产物的删除范围与保留内容，再询问是否清理；明确确认后才实施，连续执行模式也不跳过此确认。[收尾清理](skills/tennis-point-edit-review/references/cleanup.md)保留原录像、最终成片、统计、可重开工程及依赖和全部skill内容，清理后核验完整性并报告净释放空间。

保留死球落点及必要反应；主剪和复核都逐分剪辑。人工复核仅收agent判读、回填与全链复算后仍未解的具体疑点；下一轮移出已采用且无新疑点的分，保留旧版和答案。HTML默认不带视频，“所有行常驻”仅指复核子集；人工无法归属与尚未审核分开。UE/FE先看压力，再统计UE内移动/站定次数，不当作失误概率。

ChatCut、**Premiere Pro**、本地独立流水线均为一级候选；编辑层和图形层分别选择。[Pr分支](skills/tennis-point-edit-review/references/premiere-pro.md)明确区分旧版CEP/ExtendScript与新版UXP，包含新机器配置和终端执行指南，正常执行不依赖Computer Use或鼠标点击。[图形契约](skills/tennis-point-edit-review/references/graphics-adapters.md)说明原生可编辑图形与渲染覆盖层的选择。agent先检查host版本与模板支持的属性，再构建时间线。

![发球与第三拍统计](docs/images/stats-serve.png)

五页分别为总览与关键分、发球与第三拍、接发、回合与击球结果、击球位置与上网。共39个主比较行，默认每页8秒。深蓝/青柠模板、指标优向高亮与逐发标签时序均在技能包内。

## 安装

克隆本仓库后，可在仓库根目录运行：

```sh
npx skills add . --skill tennis-point-edit-review
```

也可按所用 agent 的技能安装方式复制整个 `skills/tennis-point-edit-review/`，不能只拿走入口文件。技能正文主要使用中文；实际剪辑仍需支持媒体检查与时间线操作的编辑环境。

在 ChatCut 中，让已连接的 agent 把该目录保存或更新为账户中的同名 Skill，再从 My Skills 选择使用。

使用示例：

> 请使用 `<技能目录>/SKILL.md`，用 Premiere Pro 剪辑 `<原视频路径>`。

编辑器也可不指定。agent读取工作流、探测环境并配置；仅对无法自行核实的信息或必需的人工激活动作提问。

## 维护和验证

```sh
python -m pip install -r requirements-dev.txt
npm ci
npm run demo:capture
python tools/validate.py
npm run check:adapters
```

工作流与编辑器指南在 `references/`，正式模板在 `examples/`，计算与取证工具在 `scripts/`。当前版本 **2026.12.27-v30**；估速方法详见[中英文说明](docs/serve-speed-explained.md)。

上版合并本地端点检查、视觉证据与集成复核改进，以及云端v27.0发球估速流水线；保留范围和验证边界见[集成记录](docs/v27-integration.md)。

新版[完整估速架构](skills/tennis-point-edit-review/references/serve-speed-pipeline.md)增加抛球/触拍/飞行联合重建、源/捕获双时钟、完整3D路径积分和[条件模型区间](skills/tennis-point-edit-review/references/serve-speed-uncertainty.md)。[API指南](skills/tennis-point-edit-review/references/serve-speed-joint-api.md)区分已实现助手与仍需实际取证的标定、追踪、渲染适配；合成数值验证不等于雷达精度。

账户保存版本没有可以直接交给 Git 的目录地址。建议以本仓库作可版本管理的维护源。也支持先修改账户版本，再由 agent 完整取回、差异比较、合并、验证和提交；不会自动同步，更不会自动公开到 GitHub。详见[双向同步流程](docs/synchronization.md)。

MIT许可证；参见[发布步骤](docs/publishing.md)与[贡献说明](CONTRIBUTING.md)。

## 本地编辑与复核

未使用ChatCut或Pr时，复用技能内的[Courtside工作台](skills/tennis-point-edit-review/references/local-editor.md)：成片/原片播放、单帧与逐分跳转、剪口/顺序/图层时序编辑、左侧逐分审核、可追溯JSON回填及FFmpeg导出。agent只需终端，用户在本机浏览器操作。

## 中英文产物

七个图层模板、五页39行统计、复核HTML及对比矩阵按用户主要交互语言生成；明确指定的渲染语言优先。工作台界面语言独立。接口、术语和重生成规则见[产物语言](skills/tennis-point-edit-review/references/output-language.md)。

本地工作台在同一工程下切换完整全片／仅复核时间线，复用计分板和审核列表，不再制作离线HTML。已剪成片逐帧重建原剪口并保留全长；靠近游标的拖动剪口支持吸附。时间线支持全片适配、对数缩放和局次轨／局次跳转，Ctrl/⌘多选、Shift区间选择；最后点击段始终负责审核定位，导出选择独立保留。导出可选完整master或按主轨顺序拼接所选段。用户点击或明确要求导出时直接执行；确认前仅限制agent自行渲染完整临时样片，以免重复占盘。

新任务默认在技能项目主检出的已忽略 `outputs/` 下创建独立工作区，用户指定目录优先；见[任务存储说明](docs/job-storage.md)。

v26最终导出直读身份校验后的原片，只编码一次H.264/AAC；原生ROI／PTS用于精确取证。新过程图在观察落盘和关键证据提升后按[阶段缓存](skills/tennis-point-edit-review/references/stage-cache.md)自动回收，旧档案和导出后的任务清理仍遵守各自授权。
