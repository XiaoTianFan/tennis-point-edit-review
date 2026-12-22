# 单打分析导出

用户想用 [Tenmulate Match Replay](https://tenmulate.xiaotianfanx.com/match-replay) 切换第一视角、尝试另一条线路或给一场比赛附上分析时使用。支持一份原片、单打、每分一个已知机位或未知端。换边不换人。开头可说“我会按原片顺序保留已核的击球，缺拍留空。你可以直接打开分析文件，从双方视角回看。” 继续剪辑用[工程迁移](coach-record.md#换电脑继续编辑)，逐分判定继续用[原有复核](match-edit.md)。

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

在 [Tenmulate](https://tenmulate.xiaotianfanx.com/match-replay) 选择「打开 JSON」或将 `analysis.json` 拖到复盘页。在设备上直接查看，无需 YM、视频、另附摘要或预渲染。经比赛记录下载的文件仍可用独立摘要核对。

如有晃动且已完成[双重核对](coach-measurements.md)，可在导出命令加 `--stabilize-view VIEW`，多个机位分别指定。只对该固定机位的已核观测帧和机位首帧重读原图。先核对手工确认的首帧标记，再按真实显示时间校正工作副本内的像素，重新拟合后报告 `stabilizedPictures`。不修改原标注、原始时钟或比分。未确认、切镜或配准不稳时停止本次校正，复核后重试，或按原手动流程分开导出。不要对已稳定到参考图的坐标重复校正。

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
- 交付 `r0000000001/analysis.json` 或指定版的同名文件，另行提供 `analysis.sha256` 的值。直读无需账户。经比赛服务传递时须核实权限、当事人对应关系、同意和原片身份，由服务分别处理录像与分析。下载后核对独立摘要。只分享获准的版本，不传选择文件、`private.json`、整个目录、编辑工程、个人档案或访问凭据。摘要可发现字节变化，不能证明发送者身份。导出不联网，不写比赛结果、等级或批准状态。

## 时间与证据

`tennis-match-analysis/v1-draft.1` 使用 UTF-8，最大 32 MiB。原片身份取实际字节 SHA-256 和大小。时间从原片容器起点算起，毫秒区间左闭右开。工作片裁切偏移加回一次，已核原声与原片时钟可保留帧间事件。其他标记回查实际播放画面的原始展示时间戳。变帧率不能用工作帧号直接除以标称帧率。时刻碰撞或来源不符时回原片核对，不人为平移。

只导出 `reviewed` 且有明确置信度的击球。发球须知尝试次数，擦网重发不换次，一发失误后才是二发。严格核实发球到终结拍的连续关系。逐分胜者只取已解决的本地复核，未知留空，不由最后一拍、转播、统计或模拟结果补出。剪辑、复核和训练库保持原状。

球场单位为米，原点在网中央地面，从原片近端看向远端时右为正 x、前为正 y、高为正 z。只带通过校验的地面投影和已核的首次落地。像素、区间或单独高度不能生成球路。重新拟合通过的三维样本标 `estimated`，止于首次落地。不可靠位置留空。向用户说明可复盘的分拍、缺口、换边与估计范围。区分原始证据、插值和试打。
