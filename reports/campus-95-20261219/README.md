# 校园相册 30 校采集与验收

2026 年 12 月 19 日，事项 95。基线 `04127c5`。本批目标是 30 校各有一份可复核的相册候选。按 [逐校覆盖表](coverage.csv) 统计，共 48 个不同的 WebP，全部位于隔离预览。哈佛 16 张沿用原记录，MIT 2 张、斯坦福 3 张，其余 27 校各 1 张。保留 7 张小图和 4 张低分图。没有新增上传或发布。

## 采集与审阅

- [学校清单](schools.json) 的 30 个 QID 来自事项清单，覆盖中国 7 校、美国 16 校、英国 7 校。哈佛不重复搜图。其余 29 校按 Wikidata 图片和 Commons 分类整理标题表，227 上的 OpenCode 按学校选出 99 个候选，标题表共 115 项。校属、署名、许可和文件页逐条保留。Commons 分类与模型判断不能代替独立审核。
- 先核验哈佛的 16 个旧对象，再验收 MIT 和斯坦福，之后分批处理其余学校。每轮最多一条发现任务和一条视觉任务，复用新闻服务的 8 个共享槽，实测相册同时占用不超过 2 个。执行前见繁忙槽位达到 6 个即让行。原服务配置、定时和站点均未改动。
- 直连本地 Qwen 共 33 张，保留原始评分、三语描述和分析用 JPEG 的哈希。自查人员根据实际画面和 Commons 原始资料修订三语图注。入选预览的 32 张中，17 张复用同名、同许可、校验过哈希的项目图片缓存，另外 15 张从 Commons 获取。各项评分使用直连结果和相册现有多样性规则，未补造缺失值。许可署名与来源供内部复核及授权专页使用。
- 单独以 OpenCode 带图复核 MIT 树木和吉林大学纪念碑。前者的校属视觉证据低，后者中等。两个样本均保留来源证据、等待独立复核。Johns Hopkins 医院图虽获评分，未计入 48 张，另选 AMR I 宿舍楼。伦敦大学改从 Senate House 专类选建筑，牛津选 Radcliffe Camera。详见 [例外与失败清单](exceptions.json)。
- 保留原 `scripts/campus/harvard.json` 和 `pilot-qa.json`。按 Jack 的 `interface.mjs` 显式指定旧数组学校为 Q13371，所有新图逐项带 qid。文件名、顶层、每图、键前缀、键哈希、拒绝正式准入共 180 项异常校验通过。另用存储端 `66a58c4` 的离线校验器逐图核对 schema、署名、校属字段、对象键、字节、解码尺寸和 SHA-256。所有 32 张待审图在审核门禁处得到 `E_REVIEW`。未启动签名程序。

## 状态与回执

- 按同一 runId `20261218T235345670175Z-c4b762c25344`、QID、SHA-256、对象键、阶段、字节数和成功状态逐个比对。哈佛 16 个入库回读与 16 个 CDN 成功记录覆盖相同 16 个对象，均为复用。复用回执不另加，新增 0，发布 0。哈佛沿用历史 reviewed 标志并保留 reviewer、reviewedAt、affiliationVerified 三项缺失。没有正式发布清单。审核通过、存储验证、CDN 验证、发布各自按其证据计数。
- 227 原日志目录的 `photos.total` 为 14，哈佛 7、16 两个 id 仅有 bench，未补跑。隔离目录有 2 张真实带图复核。两目录按现有日志契约离线合并得 16，重放后仍为 16。这个值与存储复用数恰好相同，统计对象不同。真实直连评分保留在 candidates 文件中，本次执行时未留完整 ratings 日志，未据此回填时间或生产事件。
- 227 于 08:00:59 复跑全部 29 校，按同一标题表、提示和候选状态断点检查。禁用新推理后仍命中 29 校全部发现缓存，33 张已评分候选均跳过，原发现日志和各校候选记录的文件哈希不变。两次补选使发现日志共 31 条，汇总只取每校当前表。离线重跑与审计统计不触达生产。

## 交接与重跑

本地数据根目录为 `archives/campus-95/`，不进版本库。哈佛 WebP 在 `archives/harvard/`，其他校在根目录下的 `derivatives/`。同级工作区中的回执根目录为 `../campus-upload-receipts/reports/campus-storage-20261219/`。

| 位置 | 用途 |
| --- | --- |
| `preview/<QID>.json` | 每校一份 campus-album-v1，隔离预览 |
| `api/`、`wikidata-campuses.json`、`evidence.json` | 原始 API 记录、署名许可、校属核对和哈希 |
| `manifest.json`、`<QID>-links.json`、`discovery.json` | 29 校来源表、顺序稳定的标题表及 OpenCode 发现断点 |
| `queue.json` | 65 条尚未处理的标题候选，含 MIT 限流的一条，逐条核对校属和许可后再决定是否下载 |
| `candidates/`、`*-qa.json`、`verified.jsonl` | 原始评分、审阅结果、疑难复核。最终选图以 preview 为准，batch3 的医院记录仅留档 |
| `coverage.json`、`rerun.json`、`status-snapshot.json`、`receipt-check.json` | 逐校统计、复跑指纹、监控快照与回执核验 |

[采集命令与回执格式](../../scripts/campus/QUEUE.md) 提供按校操作方式。后续从校验过的标题表和候选索引开始，每次使用独立的状态目录，保留原始证据。按学校选定续跑子集，严禁将整份候选队列视为通过审核的名单。定时由协调端安排。以下为本次只读对账入口。

```powershell
python -B scripts/campus/reconcile.py --manifest archives/campus-95/preview/Q13371.json --receipts ../campus-upload-receipts/reports/campus-storage-20261219 --reuse ../campus-upload-receipts/reports/campus-storage-20261219/Q13371/reuse.jsonl
```

## 复验

- 逐一检查三语描述、来源标题与文件页的一致性。预览 48 张没有重复的 WebP 哈希，29 校新增采集的 JPEG、源文件和 WebP 均与记录哈希一致。119 个本地文件的校验值见 `archives/campus-95/handoff.sha256`，以仓库根目录为基准。
- 临时复制已完成的 29 校断点，关闭下载和模型入口，重跑发现、评分、审核及发布资格统计。匹配 29 校、33 条已评分、1 条限流延期记录。候选文件哈希未变，审核和发布新增均为 0。后续 CLI 仅对实际成功的直连返回在隔离目录追加完整评分日志，复用不另记。
- 原始回执与本地临时副本共 20 个对照用例，覆盖相同行重复、同一对象动作冲突、跨校、错名、跨批次、缺项和失败记录。原始回执未改动。

后续运行请显式传递实际清单路径。首次建队列使用本目录 `schools.json`，已有候选的队列使用数据根目录下的 `manifest.json`。把 `UNIRANK_CAMPUS_DIR` 指向独立状态目录，再将 `discover_batch.py --root` 指向同一批标题表目录。正式历史核验只走上面的只读对账命令。下例对本地数据做只读统计。

```powershell
$env:STATUS_ENABLED = '0'
$env:UNIRANK_CAMPUS_DIR = (Resolve-Path archives/campus-95).Path
python -B scripts/campus/campus_queue.py audit --manifest archives/campus-95/manifest.json
```

2026 年 12 月 19 日独立回归通过 119 项 Python 测试和 44 项校园、新闻及状态契约 Node 测试。使用临时目录复现首轮 JPEG 缺失和输入哈希不符，均在调用模型前拒绝。原 Doubao CLI 会话负责采集程序和测试开发，调度端独立执行取样、验收和对账。
