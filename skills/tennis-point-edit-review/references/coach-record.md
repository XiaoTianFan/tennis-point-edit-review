# Coach 工作台与逐拍记录

单次问答先[直接看视频](native-review.md)。需要保留逐拍证据、互动回放、统计或复测时才用本页。工作台与剪辑器共用本地工程、源索引和分号。支持单打和固定搭档的[双打](#双打)。用户不用安装第二个前端或填完表格。助手负责录入、核查与提出建议。

先定位需要的部分。这里只需掌握[基本录入](#从一次直接观看开始)、[字段](#记录约定)和[交付](#交付)。只有要估值才查[测量、移动机位与飞行](coach-measurements.md)。遇到百分比、分区、回合变化、持续档案或对照再查[统计与复测](coach-analysis.md)。

## 第一次使用

- **工程切换**见[本地启动](local-editor.md#启动与依赖)。切换录像不合并比分和统计。
- **分析 → 球场分区**用站位、触球与落地矩阵找到反复出现的线路，点格子查看原片或进入[完整回合](coach-analysis.md#回合)。

- 已有工程直接打开 [Courtside / Edit](local-editor.md)。单素材可以用下方快捷命令。多素材、跨切口的同一分、复播或计分工程用完整编辑计划，素材有稳定的 `assetId`，连续分片有 `pointId`。集锦先按比赛和身份拆开。泛问战术无需先建工程。
- 选择 **Coach → 回放**。视频、击球、落地、原声标记、估计球路和脚下位置共用时钟。点声音回听，点表格定位，拖动三维视图或用方向键旋转，Home 复位。俯视看线路，高度页看过网，击球数据页看依据。图中实点表示当拍位置，虚线只连接两次有依据的站位，不代表实际跑动路径。画面上球迹只用观测。无可靠几何时仍可看录像和拍序。
- **球场标定**先在场线清楚的一帧操作。先选标志再点击或拖动，Shift 点击靠近已有标记时仍放置当前项，方向键微调，Shift 加方向键每次移动 5 像素。放大镜显示暂停画面的局部。隐蔽点留空，核对投影和残差后才确认。移动、镜头切换或数码裁切变化时分段，原标定不外推。同一摇摄镜头可[按帧标定](coach-measurements.md#同一镜头内摇摄)。分割穿过已有飞行样本时先核对时序。
- **逐拍修改**可修正判读，也可在有分号的原片区间暂停，标触拍、双方脚下、首落地及飞行中的球心。用观测时刻，不把浏览器滑块的小数位当作原片精度。只有核实时间、填写误差并明确启用才尝试拟合。主剪辑器处理边界与判分。
- **飞行样本**先在同一拍不同时间标至少三个可见球心。只有缺少中间样本且需要量测时才点「标记间找球」。本地助手核验原片并在这些时刻之间搜索，对齐源分辨率和原始 PTS。逐个检查金圈与放大画面，「保留球心」或「跳过」。候选不会自动保存。看不清、表面反光、转向或插值错误时跳过。已标的时刻不会被覆盖。必要时可点「移除边界样本」剔除触拍及落地时间误差范围内的观察，取消编辑即可放弃本次更改。
- **分析 → 回合**从回放进入一组连续触拍。看我方击球时有多少空间，对方触拍时我回到哪里，下一拍是否仍有时间进攻。可比较另一分，同步到开头、回应或下一次触球。
- **分析**切换双方，用阶段、来球深度、旋转、发次、站位、平衡、对手等组合筛选。图上选点定位例子；本场按钮返回画面，外场显示场名、分、拍与时间。先看建议与反例，再看分母、缺失、样本选择和训练目标。**球员**按稳定 ID 维护档案与复测。跨场收录须由用户选择。

## 助手接口

相对路径从技能目录起算，工作文件放独立任务目录。基础环境见[本地编辑器](local-editor.md)。3D 与局部音画测量额外用 `python -m pip install -r scripts/requirements-speed.txt`，汇总用 Node 20+。普通回放与统计无需模型权重或在线账户。

### 从一次直接观看开始

先判断片段是否恰好为一分。下列两种新建方式二选一，示例第一条用于英文单分，第二条用于中文多分。按本轮语言替换语言值。素材可以是兼容原片，也可以用 [direct 或 media](local-editor.md) 生成的 `.media.json`。代理只解决编辑兼容性。

```sh
python scripts/coach.py WORK/edit start WORK/rally.mp4 --one-point --language en
python scripts/coach.py WORK/edit start WORK/match.mp4 --points WORK/points.json --language zh-CN --names 阿宁 阿远
```

`points.json` 为助手整理的数组。每分只需起止时刻。按源时间递增且不重叠，可用 `inFrame,outFrame` 代替秒。秒数会就近取整到帧，结束帧不含在内。拍、声音用素材时钟（不随分重置）。单打场内编号 A、B 换边不换号。看不清身份时只写分备注。每分先建一个未确认机位，切镜或推拉再分段。没有自动补分、连拍、确认球场或写入历史。快捷命令不替代正式逐分剪辑流程。

```json
[
  {"inSeconds":1.2,"outSeconds":6.8,"serverId":"A","note":"检查深接发后的第一拍",
   "shots":[{"t":2.1,"player":"A","end":"near","stroke":"serve","evidence":"近端抛球后挥拍，随后球越网"}],
   "cues":[{"kind":"hit","t":2.14,"evidence":"短促撞击声"}]},
  {"inSeconds":8.6,"outSeconds":15.4}
]
```

省略 `pointId` 自动生成 P001 等。拍、声标号可显式指定。拍默认 `candidate`，填了 `stroke: serve` 才自动推断发球阶段，其他分类不明则留在 unknown。按下方契约补核证据后再标 `reviewed`。也可在有充分证据时直接带入复核字段。

### 继续修改或查询

```sh
python scripts/coach.py WORK/edit draft WORK/shots.json
python scripts/coach.py WORK/edit apply WORK/shots.json --revision 0
python scripts/coach.py WORK/edit report --player A --group-by phase
python scripts/coach.py WORK/edit report --player A --filter '{"phase":"plusOne"}' --group-by incomingDepth
python scripts/coach.py WORK/edit report --player A --compare '{"phase":"plusOne","outcome":"defending","field":"incomingDepth","value":"deep","against":"middle"}'
python scripts/coach.py WORK/edit report --player A --format html --output WORK/brief.html
python scripts/coach.py WORK/edit report --player A --filter '{"phase":"return"}' --format csv --output WORK/returns.csv
python scripts/coach.py WORK/edit report --player A --format points-csv --output WORK/points.csv
python scripts/local_editor.py serve WORK/edit --open
```

先按原片填写刚生成的 JSON。将命令中的 0 换成 draft 返回的教练修订号，与剪辑修订号独立。再次修改用新路径重新 draft。CLI、主剪辑器与 Coach 共用写锁。冲突时回读并合并，保留用户手工修正。不要直接编辑派生缓存。变更媒体、分片、复核或答案后，旧记录暂停分析。逐条重核来源、分号、时刻、切口、回复链及判读后才加 `apply ... --reconciled`。旧版留在工程的 `coach-history/`。分析建议绑定记录证据，改动后重新核对，在界面逐条确认或在新草稿删掉该条的 `basis` 重新提交。

已有[可选视觉实验](optional-vision.md)且坐标、旋转和机位一致时，`draft NEW.json --view VIEW --keypoints OBS.json` 接受一条含 `rawKeypoints` 的球场观测作为草稿。此操作替换该视图草稿中的标志，只在空白或准备重标的机位使用。默认无需运行此实验。

### 训练简报与逐拍表

- 分析页下载当前球员与筛选结果，或用 `report --format html` 生成可离线打开和打印为 PDF 的简报。对照页按当前问题与阶段生成简报，CLI 可加 `--compare`。比较以外的汇总仍按筛选范围，若只需该阶段可再加 `--filter`。`--language en` 或 `zh-CN` 只覆盖简报界面语言。默认 JSON，`--output` 只写新文件。
- 单场未筛选时可勾选教练评语或指定 `--include-notes`，只附仍有效的本场建议。其余简报优先给一个探索性对照或一个回看片段，再给可检验练习。简报和 CSV 含显示名、日期、分拍标记与数值。不嵌入影片、原始轨迹、路径、训练目标或持久档案编号。评语和姓名可能含私人信息，分享前先确认。
- `points-csv` 是[逐分表](coach-analysis.md#得分率)，含未触拍的得分机会与各来源列。
- 逐拍 CSV 为带 BOM 的 UTF-8。同一筛选内 S1 等按场次排序、V1 等按该场可见素材出现次序编号。剪辑器标记为工作素材时间，离线回放为剪后时间。每行一拍，`replyTo` 可指向未被选中的上一拍。坐标为击球者在下方、球网中心为原点的米数。飞行段均速与经复核的发球初速分列。空白为无数值或不适用，`unknown` 为未判，不可补零。以公式符号开头的文本加前导单引号，负坐标仍为数值。不要将 CSV 当作可回写的证据档。

## 记录约定

保留 draft 生成的 `schema`、`binding`、`matchId`。时间为工作素材起点后的秒，区间左闭右开。真正的绝对时间按该素材的 `sourceMapping.originSeconds` 加回。多素材各用自己的时钟。像素以显示后工作画幅左上角为原点，右下为正。使用原分辨率测量后需转换坐标和误差。禁止用剪后拼接时间替代原片时间。跨素材不自动串拍。

| 字段 | 填写方式 |
|---|---|
| `scope` | `fragment` 局部，`sample` 挑选，`practice` 练习，`full` 覆盖完整才用。场地 `surface` 保持同名，未知填 `unknown`。日期 `date` 用 YYYY-MM-DD 或 null |
| `profiles` | 场内 player ID 到 `{id,name,hand,focus?,test?}` 的映射。长期 ID 使用 1–80 位英数、下划线或连字符。持拍手为 `left/right/unknown`。不得根据姓名或场地端自动合并 |
| `views[]` | `id,assetId,start,stop,supports,marks,confirmed`。同一源的机位区间不得重叠。持续摇摄可加 `keyframes`。`referenceStart` 仅在有明确对应时标原始长片中的视图起始秒 |
| `cues[]` | `id,viewId,t,kind,evidence`。声音类别为 `hit/bounce/shoes/voice/net/crowd/commentary/other`。音峰或听觉时刻独立于动作标注 |
| `pointCalls` | 可选，分号到[转播与独立记录](coach-analysis.md#得分率)的映射，两种证据可并存，均不替代复核。 |
| `pointNotes` | 可选，按分号存简短观察。只引用本工程的分。做分屏成片时，建议控制在 90 个汉字或 160 个英文字符以内。按字体分两行，溢出显示省略号。完整笔记保留在回放中 |
| `lessons[]` | `id,player,title,observed,interpretation,alternative,practice,test,shots`，可另附 `comparisons`。后两者为互不重复的已核实战击球 ID 数组。解释、备选解释、练习和复测写成给球员看的自然语言 |
| `lessons[].pair` | 需要并排复盘时用 `{"a":"r12","b":"r37","watch":"对方回球时，先看自己的外侧脚和第一步。"}`。从本条已引用的两分中，各选同一人击出的一拍为对齐点。可从对手击球开始。给一个不泄露结果的观察任务。可同时来自 `shots`，比较不同结果或同一规律的两次出现。教练选例与自动配对分开，不能据此估计成功率 |

一条示例使用假想的当前分、机位与角色。必须换成工程中实际存在的值。没有可靠落地或旋转时保留缺口。

```json
{
  "id": "r2", "pointId": "P001", "viewId": "source", "t": 2.14,
  "player": "B", "end": "far", "phase": "return", "status": "reviewed",
  "stroke": "backhand", "form": "drive", "spin": "unknown", "result": "in",
  "balance": "moving", "pressure": "neutral", "confidence": "medium",
  "evidence": "反手接发后对方继续回击。身体遮住落点，无法确认深度。"
}
```

- **必需项**为示例中除 form、balance、pressure、confidence 外的字段。`status` 为 candidate、reviewed、excluded。已核仍可有未知字段。候选只供导航，排除项不参与回放或统计。`end` 为 near/far。时间与所有样本都在归属该分的同一连续源片段内，多个片段之间保留缺口。重复回放不创建第二个有效事件。
- **分类**。phase 用 serve、return、plusOne、rally、net。stroke 用 serve、forehand、backhand、overhead、tweener（胯下击球，需能判断球拍从双腿之间触球）。form 用 drive、volley、halfVolley、drop、lob、smash。spin 用 flat、slice、kick、topspin。result 用 in、winner、ace、forced、unforced、error、fault、let。miss 用 net、wide、long。pressure 用 attacking、neutral、defending。balance 用 stable、moving、stretched。confidence 用 high、medium、low。上述均可 unknown。旋转判断另填 spinEvidence，受迫或非受迫另填 pressureEvidence，证据不足只标 error。教练提示放 note。正反手依实际动作。
- **到位和空间**。只对看得清的触拍填 `arrival`（set 已站好、braking 正制动、running 跑动中）、`spacing`（jammed 挤身、free 有挥拍空间、reaching 伸够），缺项默认 unknown。有任一判断需 `movementEvidence`，指出能回看的脚下、躯干或球拍与身体的相对位置。脚还在动也可能平衡。移动意图、是否赶得上、为何失误另行讨论。
- **旋转依据**。不确定时优先 `spin:"unknown"`。有值得回看的假设可填具体类别并配 `spinBasis:"tentative"` 和 spinEvidence，画面标问号，自己与对方的来球统计仍按未知。采用时用 inferred（挥拍与飞行、弹跳相互支持）、reported（有来源的既有分类）或 measured（仪器），证据写清来源和限制。旧记录有类别和说明但无 spinBasis，按 inferred 处理。筛选 spinBasis、incomingSpinBasis 可分开来源。击球整体把握不替代旋转依据。
- **连续性**。用 replyTo 指向实际接到的前拍 ID。只连同分、同源、交替击球、时序连续的相邻拍。跨紧邻机位补 continuity 说明证据。缺拍、重播或剪口破坏连续性时用 gap 描述，省略 replyTo。已核可引用候选，但未核前拍不进入汇总链。相邻两次发球尝试也不串联。未触地截击不可链接到已标落地的来球。
- **发球**。phase 与 stroke 同为 serve。side 为 deuce/ad/unknown，attempt 为 1 或 2，未知则省略。可附独立核准的 serveSpeed，含 kph、method、audit、accepted=true。method 为 display、radar、endpoint、partial 或 joint。后三者还需 `range:[low,high]`，遵守[正式估速](serve-speed-pipeline.md)。屏显须核对更新前后和单位，不能把旧值算给新发球。确认首次碰撞为网时，endpoint 或 joint 可用截至该碰撞的独立证据，需在 serveSpeed 标明 `firstImpact:"net"`，不可用擦网后落地反推。
- **屏显测速**。用 card 保留读数、单位、口径和画面时刻。独立端点试算用 launchCheck，按[屏显与独立核对](coach-measurements.md#屏显与独立核对)分开飞行均速与初速。
- **触网**。netTouch 可填 cord、possibleCord、clear、unknown。过网前后突然改变方向或球速，结合网带、原声及球心位置说明依据。擦网过界、擦网重发与下网失误分开。疑似或确定擦网及 miss=net 保留有依据的落地，停用连续拟合和全程初速反推。net 声音线索不自动决定 netTouch。筛选 netTouch 查本拍，incomingNet 查来球。汇总保留实际结果，自动弱点筛查跳过来球有擦网标记的回击。
- **空间**。contactPx 是触拍球心，feet 和 opponent 是同一时刻的地面支撑点，各为 `[x,y]`。bounce 是首落地的地面接触点 `[t,x,y]`。track 是从触拍到首落地前严格递增的 `[t,x,y]` 球心序列，遮挡不补直线。afterBounce 另记首落地后至下一次触球前严格递增的同格式球心，见[反弹](coach-measurements.md#可选的反弹分析)。手填 rebound 仅接受独立可验证的弹后顶点 `{t,m,basis}`，位于落地与下一拍之间。不要填理论反弹高度。

### 逐步复核

先回看对手触拍前后的连续动作。在出球拍加 `responseMove`，player 是观察的**对方个人**，evidence 描述可见依据。状态 state 用 waiting（站稳）、adjusting（小步调整）、splitAir（分腿腾空，不能同时标脚下支撑）或 travelling（已在移动，可记 direction）。未看清就不填这组。

可加触拍后最早看清的动作 action 和对应原片时刻 t，在本机位、本片段内，晚于触拍帧且早于下次触拍帧。前三种状态可记 starts 和 toward。已在移动只记 continues（需 direction）、brakes 或 turns（需不同的 direction 和 toward）。方向 left、right、forward、backward 以该球员面向对场为准。timingError 用保守的秒数，留空只定位。例中接球人向右回位后被打回左侧。

```json
{"responseMove":{"player":"A","state":"travelling","direction":"right","action":"turns","toward":"left","t":2.45,"timingError":0.1,"evidence":"触拍前向右交叉步，右脚撑开后躯干转向左侧。"}}
```

询问启动、移动、回位或对方如何利用身后空间时，可按[支撑点与时机](coach-measurements.md#支撑点与时机)在出球拍上加 `footwork`。未触到球也可标脚步，另见[二次落地](coach-measurements.md#二次落地)。每条含场内球员、可见动作、经核画面时间和着地点。误差分别给出。不确认就省略相应误差。须在 `movementEvidence` 说明脚步与可见缺口。例中只标出手后的对方两步。

```json
{
  "movementEvidence": "接球人在对手触拍时腾空。右鞋先落地，下一次支撑在画面右侧。中间被挡。",
  "footwork": [
    {"t": 2.31, "player": "A", "kind": "split", "xy": [724, 666], "pixelError": 6, "timingError": 0.05},
    {"t": 2.77, "player": "A", "kind": "support", "xy": [920, 683], "pixelError": 8}
  ]
}
```

## 双打

已确认搭档后按组合建立工程，例中的姓名均为虚构。还没有姓名可用场内代号，持续追踪时再按本人授权关联稳定 ID。

```sh
python scripts/coach.py WORK/pairs start WORK/match.mp4 --points WORK/points.json --language zh-CN --names 蓝队 金队 --doubles 小安 云舟 可心 丹妮
python scripts/coach.py WORK/pairs report --player A2 --group-by thirdHitter
```

- 时间线、判分、`serverId` 与 `scoringPlayerId` 用组合 A、B。单独一拍的 `player`、建议对象和档案键用 A1、A2、B1、B2。顺序同命令中四人。已有工程只在核明组合和重新指认每拍后增加 `lineup`，四项均为 `{"id":"A1","team":"A","name":"小安"}` 这种结构。不可把一个人同时登记为两个成员。更换搭档另建一场。场内代号和显示名会随导出展示。
- `feet` 记击球者，其他人同一时刻的脚下用 `positions`，如 `{"A2":[458,412],"B1":[530,285]}`。看不清的省略。勿用单打的 `opponent`。球场选择双打网柱。发球落区仍限正确发球格，随后回合包含双打边巷。回位与移动只连接同一个人。角平分线参考只适用单打。
- 有效接发后的第三拍沿用 `phase=plusOne`，按实际击球者区分 `server` 和 `serverPartner`，缺衔接时保留未知。选手的得分率只含该人有已核击球且已判归属的分，按组合得分。不能归因于该人贡献或代替整队胜率。个人发球、失误和截击仅归本人。正式剪辑器不自动推断四人轮转或生成个人版五页统计，按[赛制](inputs-and-rules.md)核对发接顺序。
- 四位档案和日期齐备后才可存历史。按 `partner` 筛搭档，`opponent` 用排序后的两个对手 ID 加号相连。自动对比固定搭档，复测还要同一对手组合。历史汇总和离线关联分开单双打。

## 交付

仅按[导出边界](local-editor.md#导出与边界)执行。下例假定用户要求此项导出。不要把示例中的授权标志用于未经要求的操作。

```sh
python scripts/coach_export.py offline WORK/edit NEW.html --point P001 --user-requested
python scripts/coach_export.py offline WORK/edit COLLECTION.html --add OTHER/edit --user-requested
python scripts/coach_export.py reel WORK/edit NEW-DIRECTORY --point P001 --user-requested
python scripts/coach_export.py reel WORK/edit STUDY-DIRECTORY --progressive --user-requested
```

普通 reel 适合讲解，可提前显示已分析的整拍轨迹、结果、下一次站位和建议。只想随比赛逐步看标记时用 `--progressive`，击球、支撑、落地与对手动作依次出现，每方固定颜色，触拍间隔仅限已核时钟的连续回击。飞行拟合到首次落地才显示。该模式省略结局、预写评语和编辑器附加图层，保留原片本来就有的计分与声音。姿态与平衡是复盘判断。需要盲测时改用[截断题片](coach-practice.md)或[触拍前数据](coach-analysis.md#逐拍原始数据与触拍前研究)。

`--point` 可重复，省略时取含合格观察的分。保留每分获分配的全部片段和原声。`--add` 仅用于多工程回放，不与分筛选混用。单文件 HTML 将片段与轨迹一起打包，在现代浏览器本地打开，绘制与旋转实时进行；如 `#0/r2` 可定位第一个工程的 r2 拍。不含历史库、工程路径或未选片段，但保留所选画面、姓名、证据、建议和可见图层，分享前检查隐私。长片优先选择少量完整代表分。reel 输出 1080p 分屏视频和仅供本地保管的审计文件。中文缺字时用 `--font` 指定可用字体。交付前检查跳转、音画、场地端、代表帧、缺值提示和分母。

### 仅在所选回放内跨场对照

用户希望交付可跨场比较的合集时使用。每场要有日期、唯一比赛 ID 及每人核准的档案 ID。不能凭同名、衣服或场地端关联。下例只读取两个已选工程。默认导出不建立跨场关系。

```sh
python scripts/coach_export.py offline MATCH1/edit PAIR.html --add MATCH2/edit --link-players --user-requested
```

勾连范围仅为此文件。包含比赛日期、工程显示姓名、两场内同一人之间的关联和已选素材。球员 ID 换成文件内代号，不导出原档案 ID、私人目标和历史库。不会写入历史库。先确认这些关联可随成片一同提供。只需单独回放时省略 `--link-players`。

用户在「趋势」按对手、场地、覆盖范围和指标查场次。在「分析」或「对照」将范围切换至「全部所选场次」。可从另一场打开单拍，或按同一名球员的触拍帧对齐两场。端点取共同可见时窗，静音同步，帧率不同时按较低帧率步进并在另一片取最近的一帧。集锦的跨场数值仍只解释所选样本，不代表技术进退。

### 第一视角试打

用[单打分析导出](match-exchange.md)生成一份 `match.json`。本地「分析 → 比赛 JSON」也可下载。助手可在 Tenmulate 打开本场、从任一端回看或直接导出影片。保留这份文件即可再做逐拍报告，经授权后将双方映射到本地球员档案。只带选中范围的已核事实，不带私有笔记、账号或录像。继续编辑需另保留原工程。

### 换电脑继续编辑

普通单源逐分工程，可以在原机保存已核版本，再在新位置用完全相同的 MP4 恢复。传给别人的只读回放仍用上面的 offline。先在教练页核对变更。工程 JSON 包含复核答案、球员档案、备注和证据，按私人资料保管。已写入的状态才随工程转移。拖动中的内容、未保存表单、批准、撤销记录、其他比赛与训练库不会带出。

```sh
python scripts/coach.py WORK/edit pack study.json
python scripts/coach.py MOVED/edit restore study.json --source ORIGINAL.mp4
python scripts/local_editor.py serve MOVED/edit --also SECOND/edit
```

用同版本分析引擎、可信工程文件和新目录。命令校验完整性、字节摘要、时间轴及画面尺寸，不接受另行转码的复盘副本。文件摘要用于发现意外改动，不能证明作者身份。原片需符合直接读取条件。多素材、变帧率、叠图、正式统计和复合工程按原有工作区方式整体迁移。恢复重算几何和统计，待复核项目仍待复核。保留比赛 ID、分号和球员 ID，工程 ID 独立。不要把两个副本在同一历史库重复发布。
