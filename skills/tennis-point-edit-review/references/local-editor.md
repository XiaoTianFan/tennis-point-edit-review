# 本地编辑与复核工作台

本地复用 **Courtside / Edit**：agent用终端/JSON，用户在浏览器剪辑与复核；沿用同一工程和复核界面。逐拍检查用内置 Coach。按需制作的[离线教练回放](coach-record.md#交付)只读，与本地可编辑核分表分开。正式编辑、判读、统计与估速仍按各阶段细则。

## 统一界面

新增面板、回放页、训练工具和屏幕报告沿用原编辑器。复用 `scripts/local_web/court.css`，独立页面可按 `scripts/local_pages.py` 一并内嵌 `standalone.css`。使用深灰底、细分隔线、方角、紧凑行高、等宽时间码。亮黄绿留给主操作、当前选择和键盘焦点。信息优先，标签简短，方法和限制放在相关数字旁或可展开处。小屏按任务顺序折叠，保留触控尺寸。键盘、窄屏和双语长标签都要复核。纸张打印可单设浅底。正式成片沿用原模板。

## 启动与依赖

素材、工程、答案与输出放任务工作区，不写技能目录。先按[任务工作区](job-storage.md)创建或接续：默认使用技能项目主检出的 `outputs/`，用户指定目录优先；源录像和用户指定成片仍留原位置。需要Python 3.10+、PyAV 10+（含libx264/AAC）、NumPy、Pillow、FFmpeg/ffprobe、Node 20+、现代Chromium；图形渲染需要React、React DOM、esbuild、Playwright。网页无构建步骤、CDN和第三方脚本。

Python媒体依赖可在工作区独立环境安装：`python -m pip install -r "<skill>/scripts/requirements-media.txt"`。

```sh
python "<skill>/scripts/local_editor.py" doctor
python "<skill>/scripts/local_editor.py" workspace --source "<source>"
python "<skill>/scripts/local_editor.py" direct "<source>" "<work>/source.media.json" --seek-copy "<work>/indexed.mp4"
python "<skill>/scripts/local_editor.py" init "<work>/plan.json" "<work>/edit"
python "<skill>/scripts/local_editor.py" serve "<work>/edit" --open
```

多场复盘时在同一启动命令中列出其他工程。编辑器和教练页顶栏都可直接切换，停留在当前模式。每个工程独立保留剪口、答案、选择、导出和播放位置。切换保留的播放位置限于同一浏览器标签。新的工程身份和同一工程的备份不能混用。只列出本轮使用的目录，勿遍历用户磁盘。

```sh
python "<skill>/scripts/local_editor.py" serve "<work>/edit" --also "<other>/edit" --also "<third>/edit" --open
```

跨场趋势另加 `--library "<private>/players.sqlite"` 并在「球员」确认身份与入库。仅切换工程不入库。不要把同一分的不同剪辑当成多次记录。原片或判定改变时先回看相应片段。若来源、角色和触拍范围能通过检查，界面可核对差异并更新分析。若提示冲突则修正或撤销剪辑，或[通过助手复核](coach-record.md#从一次直接观看开始)。此操作不写比分、不确认统计，也不代替重做记分图层。

`<skill>/<work>/<source>`替换为当前任务路径，参数加引号。缺模块时在工作区独立runtime运行`npm install --prefix "<work>/runtime" --save-exact react react-dom esbuild playwright`，保留锁文件并设置本进程`NODE_PATH`。可用已装Edge/Chrome，计划指定`browserChannel=msedge/chrome`；无浏览器时在runtime执行`npx playwright install chromium`。`doctor`仅证明依赖存在，实际`init`和合成预览才证明可用。

`serve`输出带令牌回环URL并写`session.json`，交用户打开并保持进程运行；Ctrl+C停止。同目录重启保留工程与答案并换令牌。Python代码更新后须重启并打开新URL，刷新网页不重载后端。不绑定公网、转发端口或上传令牌；无浏览器控制能力仍可构建工程。

`workspace` 返回的 `directory` 即 `<work>`；可加 `--work-dir` 使用用户指定目录。`init plan.json` 省略工程目录时也会创建默认任务工作区，工程放其 `edit/`；指定工程目录时严格使用该目录，不能同时传工作区选项。已有工程继续 `serve/context/update`，不重新 `init`。迁移工程的历史路径按[路径映射](job-storage.md#已授权迁移与路径解析)读取。

## 媒体与时间

只做原生视听复盘无需先建工程。进入本地编辑时先读取原片完整 stream／format 元数据，包括编码与显示尺寸、旋转/SAR、有理fps、起始PTS／time base、时长及音频采样率／声道。`direct` 和 `media` 都将这些信息与源 SHA-256 保存到 `.media.json`。

先试 `direct` 绑定完整、零起点、显示像素方正、未旋转、逐行 SDR、预算内的 AVC MP4 和可选单或双声道 AAC-LC。它检查每个视频包的呈现网格和索引入口，并且不解码图像。正常时工作路径与原片相同。若索引含非 IDR 恢复点，`--seek-copy` 仅在可安全缩短同步样本表时另写工作副本，音画包和时钟保持原样。无法验证、需要裁片、浏览器实际跳转失败或源不合适时用 `python "<skill>/scripts/local_editor.py" media "<source>" "<work>/source-proxy.mp4"`，计划引用对应元数据。务必在几个相距较远的分间前后跳看。

`media` 按显示画幅等比生成最大1080p工作副本（长边≤1920、短边≤1080，竖屏相应转置），较小原片默认不放大；归一旋转/SAR并补齐偶数尺寸，不改原片。工作副本一次由原片生成，不先做低清“原片”再制作第二份代理。

`media`沿用源有理fps、音频采样率和声道生成H.264/AAC CFR代理；空间降采样不自动降低fps。显式`--width`也必须在1080p预算内，`--fps`独立设置；有界片段用`--start/--duration`。原片仍是originalPath和源身份的绑定对象，导航使用工作副本，精确取证回原片小ROI。SDR保留并输出Rec.709。PQ/HLG 的转换与验收见下文，须向用户说明。

计划可写`in/out/duration/start/endSeconds`，初始化只换算一次为整数帧、左闭右开；同一边界不能同时给秒与帧。新代理首视频PTS为0，保存源SHA-256及`sourceMapping`；原片绝对PTS时间=`sourceMapping.originSeconds+frame/fps`（含容器起始时间）；VFR代理可能重采样，估速和触拍必须保留原PTS，不把代理帧当原始精度。

主剪辑器暂停／步进使用FFmpeg精确解码帧并叠加正式透明PNG；播放由浏览器视频帧回调实时合成，不预渲染整片。内部跳剪可能短暂停顿；编码音画在实际导出后验收，导出要求与agent主动导出条件见[导出与边界](#导出与边界)。Source播放完整代理及原声、无图层；Edited播放当前视图。

## 剪辑计划

判赢家前按[首次标注](initial-labeling.md)准备集成列表，默认agent主导；已剪成片按[CV重建](rendered-video.md)保留完整源分段。`init`仅接受新目录；从[最小计划](../examples/local-edit-plan.json)替换示例。metadata/path相对计划解析，初始化后保存绝对路径。

| 字段 | 契约 |
|---|---|
| title/fps/width/height | 缺省由首资产继承；有理fps 1–240，偶数画幅各边≤8192；混合素材先显式统一 |
| exportDefaults | 新工程独立保存首资产原片显示宽高（偶数尺寸）；可在计划中显式指定width/height。不从较小工作画布推定输出降分辨率；旧工程缺少此字段时沿用其既有画幅 |
| players/assets | 当前两方id/name；稳定asset id及media元数据，核实实际帧率和帧数 |
| clips | 唯一master数组：稳定id、assetId、inFrame/outFrame、pointId、setNumber/gameNumber与真实发球元数据；同分多段共P号，局盘未知留null |
| hold | kind=hold、源inFrame、durationFrames，静音统计背景 |
| review | source/ledgerRevision/rows，稳定R/P、局盘、server、疑点和源定位；AI放initial，不预填人工已审 |
| overlays | id/clipId/component/props/startFrame/endFrame；anchor=source或clip，裁到可见范围；view=both（默认）/full/review |
| statistics/approval | 当前账本统计完成状态与用户确认记录；仅约束agent主动导出，不锁用户导出 |

理由由agent生成；阶段3仅列补查后具体疑点；问题局由agent先核查，全场定位用clip/P映射。[正式图形](graphics-adapters.md)经`init/update`缓存为整画幅透明PNG与哈希，预览和输出同源；模板不变，改文字须重生成。工作台处理统计页首尾约0.3秒淡变。

完整／复核视图共用一个clips数组：完整视图保留全部段；复核按rows中的P号保留其全部源段，其余暂时波纹隐藏，不复制、重剪或删除master。已剪成片不再删除失败发球、等待或尾段。计分板在两视图均可见；复核R/P、常显发球与说明仅review显示，短发次标签仅full显示。切换保留源帧锚点、各自缩放和滚动，不改答案；无复核片段时禁用review。说明放计分板上方避让。阶段5数据、阶段6图层、阶段7输出顺序见[阶段衔接](workflow.md)。

## 用户操作与agent接续

播放定位统一使用下方时间线；播放器保留播放导航和时间码，移除独立进度滑条及源秒数/fps代理信息行。

复核计数在搜索框右侧；播放器导航与Edited/Source同排，窄预览保留可访问名称并使用简短按钮。时间线工具栏左端为全片／复核切换，同排提供片段入出帧、应用剪口及Undo/Redo，不另占播放器行。

- 顶栏English/中文仅改UI。拖动面板分隔条调整布局；键盘方向键、Shift大步及Home／双击复位。时间线Ctrl/Cmd+滚轮横移，Alt+滚轮以指针缩放；“全片适配”将当前完整／复核视图全部放入视口，滑条按对数从适配放大至1024倍。缩放和窗口大小不改变剪口。
- 点审核行文字／空白或Enter/空格跳分；答案控件不触发跳转。游标定位到另一待审分时，列表自动滚动露出该行，不改焦点、答案或行序；播放和同分移动不反复拉动列表。所有行常驻，搜索仅高亮；协议见[账本](ledger-and-review.md)。
- 时间线普通点击单选，Ctrl/⌘点击增减片段，Shift点击选择锚点至点击段的闭区间，Ctrl/⌘+Shift追加区间；区间按当前视图可见顺序，锚点为上次普通／Ctrl点击，连续Shift保留锚点。同P号多段分别选取；最后点击段始终跳转并聚焦对应审核行，包括Ctrl取消选中的段。修剪手柄上的修饰点击也按选择处理，不写剪口。
- 当前聚焦段随播放头变化，以底部亮线标记；导出选择以黄绿边框标记并显示数量。首次手动选择前，单选跟随游标；手动选择后播放、逐分／局导航和审核行跳转仅改变聚焦，不改导出集合。普通点击重置为单选，Ctrl可清空；切视图保留隐藏段的选择，重排后导出采用新master顺序，删除段从集合移除。选择保存在本浏览器标签会话，刷新保留，不写工程revision、审核事实或确认。
- 局次轨按相邻片段已记录的setNumber/gameNumber分组，点击局块或局次下拉菜单跳到该视图中该局首段；游标所在局高亮。复核视图只显示当前保留局段，同分多次发球共局，跨盘不混局；未知显示“局次待核”，不能按片段序号猜局。初始标注的人工作答优先；旧工程可从复核行或同P号唯一已知局次补显示，不写回猜测。阶段2/4更新所有相关clip局盘元数据，不能只给送审子集填写。
- 下方完整全片／仅复核切换视图。Edited/Source切换播放模式；Space播放，方向键±1帧、Shift±10帧、方括号逐分。源视频轨仅在播放头所在片段或鼠标悬停片段显示修剪手柄，选中本身不常驻手柄。拖clip边缘修剪，靠近游标8屏幕像素内吸附并高亮，Shift临时绕过；随缩放换算帧，不能越过合法源范围。入出帧框支持精确修剪；图层条可移动或改长，局部帧与源锚定帧不混用。片段重排仅改变呈现，不自动改比赛事实；复核重排保留隐藏段。
- 操作写project.json并递增revision，history保存前版，Undo/Redo保留40步。旧revision被拒后重读差异，不盲重试；未提交操作留浏览器草稿，用Recover edits交agent恢复，不覆盖新状态。
- 可选视觉事件工程可带[末段向前核验](optional-vision.md#可选末段向前核验)：分开记录仍有延续、停止未定位、首次死球区间、源截断及非比赛画面。限定窗口播放、源有理秒数、证据和记录者随独立观察保存，不修改剪点、逐分、统计或批准。
- “交给agent”写agent-context.json与review.json，保留当前clip、帧、模式和视图，用户复制消息回会话；网页不接云模型、不自动发送。`context`可直接读最新状态，不依赖先点击。

```sh
python "<skill>/scripts/local_editor.py" context "<work>/edit" --output "<work>/context.json"
python "<skill>/scripts/review_io.py" merge "<work>/ledger.json" "<work>/edit/review.json" "<work>/ledger-next.json"
python "<skill>/scripts/local_editor.py" update "<work>/edit" "<work>/updated-project.json" --expected-revision 12
```

updated-project从当前副本修改，保留剪口、顺序、路径、answers、版本与R/P，不用初始plan覆盖。按needsRebuild回查证据、重算计分统计及图层，验映射后update，清已处理项并留历史；纯呈现改动同样核验。新增／合并／拆分审核点用新版计划，按[谱系](coverage-and-exceptions.md)迁移确认事实和历史，不静默移植归属。

## 核分后的精剪与计分板

先读 `context` 和保存的账本，以实战顺序推进得分，包括未在集锦中播放的已计分事件。重打与额外练习单列。服务方、抢七起始发球者、长盘占先及现场例外按规则核对。数字原始计数 `before.points` 只供核算，普通局图层取 `before.display` 的 0、15、30、40、AD；抢七或抢十才使用数值。对手一栏也须使用同一模式。局分始终是局数。

`scorecards` 接受 `score_audit.py` 的 `config`、`points`，另带与工程一致的 `ledgerRevision`。选手 ID 不是 A/B 时传 `sides`（A、B 对应工程两方 ID）。保留原有位置、时间、配色和字体。仅按用户要求用 `style` 更改 `font`、`header`、`panel`、`ink`、`accent`、`transparentBackground`、姓名或局分栏标题。新建主剪图层时以已有样式为准。人工已审答案冲突或未解时先复核。执行后读回新版本和 `needsRebuild`，核验新板，不能代替统计重算或用户批准。

```sh
python scripts/local_editor.py scorecards WORK/edit WORK/score-input.json --expected-revision 12
python scripts/local_editor.py render WORK/edit WORK/out --play-only --lead-ms 850 --expected-revision 13 --plan-only
```

上例版号用保存的实际值。`--play-only` 或导出框“精简准备与重发”读取匹配当前工程的 `coach.json`。按真实试发顺序识别 let、失误及有效发球，去掉已被后续发球替代的尝试，保留二发失误、所有实战回球、定格页及计分。若同一剪口中唯一的有效发球发次未知，但已直接关联可信接发且两者均有原片时钟，只精简准备，不删发球，不补发次，并记入 `unnumberedServes`。回看接缝，尤其是跳剪前后发次标签、出球、落点、反应与图层时钟。`keptUnchanged` 逐项核对，证据不完整就保留原剪口。仅提供通过[端点核验](endpoint-checks.md)的 `--endpoints WORK/endpoints.json` 才精简尾部，`--tail-ms 600` 不能覆盖更晚的必要反应。未请求精简、已剪来片或需要保留原节奏时用当前剪辑。

核对 `ranges`、`omittedAttempts` 及片长，用同一组参数去掉 `--plan-only`，加 `--plan-key` 和预览所得 `playCut.key`，用户要求成片时加 `--user-requested`。不写回 master，也不修改教练记录、答案、计分或确认。若只需某几分，额外使用选段参数。计分板重新渲染可以使图层审核状态失效，保留原答案和事实，不能自行勾选确认。

## 导出与边界

“生成最终版”“给我 MP4”即用户要求导出。按当前版本执行，处理可修复的依赖与编码问题，等文件写完，检查 `verifiedDecode`、帧数、时长、声道、色彩、摘要和文件可访问性，再给出真实文件。用户只要求核分、查看网页或调整样式时无需先渲染。实质性内容缺漏要说明，不能把进度页当成结果。

用户导出不受分归属或统计确认阻拦：点击“导出视频”即可设置输出；底部确认只记录工作流状态。待同步数据在导出框提示，但不阻止输出。版本冲突、未保存编辑、非法输出参数、重复文件名和并发编码仍按实际问题处理。

仅对**agent未获明确要求而自行生成的完整样片／复核片**，在以下条件齐备前延后：

- approval.pointAttribution=true，用户已明确确认全部分归属。
- statistics.status=complete且statistics.ledgerRevision与review.ledgerRevision一致，用户已确认approval.statistics=true。
- approval.ledgerRevision一致且needsRebuild为空。事实或呈现更改保留原有确认失效规则；agent不代用户勾确认。

其目的仅是避免冗余临时视频占盘；日常检查使用实时合成、代理、抽帧和透明图层缓存。用户在对话中明确要求导出同样授权agent立即导出当前版本，无需重复确认。CLI使用：

```sh
python "<skill>/scripts/local_editor.py" render "<work>/edit" "<work>/new-export" --user-requested
```

导出框始终提供“完整时间线”和“所选片段·拼接”，默认`full`，始终使用完整master，不受当前复核视图过滤。所选范围显示全master的选择数量和实际总时长，空选择提示并禁用开始导出，可随时改回完整范围。CLI选段用`--scope selected --clip-id clip-a --clip-id clip-c`；HTTP options用`scope=selected`和`clipIds`数组。所选id须非空、唯一且存在；按master顺序拼接视频／定格段，沿用对应图层的原始局部或源帧锚点及原有计分，不重新推导比赛事实。码率source仅按本次输出段加权。完整project-snapshot保留工程，export.json额外记录scope、clipIds、master与导出范围映射以及fullTimelineFrames；范围映射均以时间线fps计帧，输出fps换算仅在拼接末尾进行。不改master、答案或确认。码率原理保留在本文，不另在导出框放说明段落。

未获导出要求的agent不加此标志，遵循上述延后条件。UI调用HTTP `/api/render`时发送userRequested=true；程序接口export_video(..., user_requested=True)含义相同，不能为了绕过agent限制自行声称用户要求。context的agentExportBlockers仅向agent列出主动导出尚缺的条件；导出记录保存userRequested与待同步项，不修改审核答案、确认或统计状态。

UI/CLI同路输出H.264/AAC MP4：精准取帧、同源图形、统计淡变、真实剪口两帧音频淡变、定格静音，最后统一换fps避免逐段舍入。默认画幅取独立exportDefaults（旧工程沿用原画幅），fps/音频沿用时间线，可选偶数宽高≤8192、fps 1–240和输出路径；等比补边，时长误差≤半输出帧。UI帧率使用预设下拉，默认“与时间线一致”并显示实际fps；23.976/29.97/59.94仅作显示，内部保留精确有理数，不改时间线。码率下拉默认quality（CRF 18），可选4/8/12/20/35/50/80 Mbps及source（匹配原片视频流平均码率，多源按保留时长加权）；原片码率未知时禁选source，不以代理或含音频的容器码率代替。Mbps为重编码目标平均视频码率，非严格恒定值；不改代理或时间线。CLI有--width/--height/--fps/--filename/--bitrate（quality/source/整数bits每秒）；UI用Tk选目录，缺Tk/桌面则填路径。不覆盖已有文件，保留project-snapshot.json及含帧数/哈希的export.json；编码成功仍须[画面与声音验收](presentation-and-qa.md#验证与交付)。

进度条按已处理时间线帧数显示连续百分比，不按片段数平分；合成和编码边读边做；核验与保存完成才到100%。失败保留错误与本次未完成文件，不显示完成。

最终渲染只读`originalPath`，先逐源核对SHA-256；原片缺失或替换立即报错，绝不回退代理。原始像素直接按目标尺寸采样，预览画布只定义布局，较小代理不限制高分辨率输出；原始解码与正式图层合成通过raw YUV流进入单一H.264编码器；每次最多一个源解码进程，PCM以最长10秒为界，不随片段数量增长，无有损逐段中间片或整场无损缓存。音频按累计时间线边界取整到样本，剪口淡变、静音和hold拼接后只编码一次AAC；最终fps只换算一次，尾音裁补到实际输出时长。实时预览读已验证的工作路径。

音频按实际导出顺序判断连续性。相同素材 ID 的原速相邻片段，前一段排他尾帧等于后一段首帧时，共用同一段连续原声。只因逐分标注、章节或机位变化分段时不加音量凹口。选段跳过了帧、跨素材、重排造成跳接或插入定格时仍在真实剪口淡变。音轨按连续段起点和累计样本计时，检查接缝两侧的击球声、报分和环境声。

成功保留最终MP4、project-snapshot.json、export.json（含源身份、累计样本数和资源上界）；仅移除本次同一成片的暂存副本。失败保留本次诊断文件，不清理其他导出或工作区。

旧工程没有`sourceIdentity/sourceMapping`时先核对原片及现有代理，再明确接受当前原片：`python scripts/local_editor.py bind-sources WORK/edit --expected-revision N --accept-current-originals`。只支持源和代理起点均为0的完整源网格，并检查旧sourceProbe；记录这是当前字节的绑定，不证明历史身份。非零／有界旧代理的映射有歧义时须重新prepare并复核剪口，不能静默平移。新代理可直接支持非零源起点。绑定不更改比分、答案或统计。

剪辑结束、用户最终成片导出成功后的任务工作区清理按[收尾清理](cleanup.md)：先列范围并询问，得到明确确认再执行；当前project、源映射、统计、答案、代理及Undo/Redo仍引用的图层等依赖完整保留，清理后核验可重开性和skill完整性。

`media` 自动识别明确标记的 PQ 或 HLG、BT.2020 非恒定亮度矩阵、BT.2020 原色与有效范围，用 FFmpeg zscale 和 Mobius 在工作副本及原片渲染使用一致的线性光转换，输出 8 位 SDR Rec.709。告知用户交付色域，保留原始 HDR。`colorTransform` 记录假定峰值 1000 nit、参考白 100 nit 与转换版本。抽查高光、肤色、球和场线，元数据检验不能替代视觉核验。缺失或冲突标记、不兼容 Dolby Vision 基础层不得臆猜或仅重贴标签。旧代理需重新绑定并核验剪口。要求 HDR 母版时使用支持的编辑器。

当前为单视频顺序主轨、原速片段／静帧与七种正式覆盖层，无多机位、任意转场、混音或变速曲线。移动工作区后核实素材路径，服务器仅服务注册资产。

## Output language

project.outputLanguage与图形使用[产物语言策略](output-language.md)，UI切换独立；改产物语言要重生成图形，显式props优先。
