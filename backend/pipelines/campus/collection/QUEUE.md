# 校园相册采集队列（多校）

队列由外部 JSON 清单驱动，不自行猜测学校名单。阶段可单独执行，支持指定校、限量、单工、失败重跑与持久化断点。未过人工审核的候选不会进入可发布清单；队列本身不自动标记审核通过，不写生产监控、存储或外部接口。

## 运行环境

- Python 标准库 + `requests`（惰性导入）+ Pillow；227 Linux 与 Windows 均可运行。
- 发现/评分/复核复用 `vision.py`：按校有界 Pydantic AI 文字发现、本地 Qwen 直连三语评分、疑难样本带图复核；与新闻共用 8 路推理槽，默认单工。
- 测试与离线流程不联网、不调真实模型、不部署、不开定时、不上传；网络抓取、模型调用均为可注入调用点。

## Commons 采集入口（commons_intake.py）

`fetch` 串行访问 Commons 官方 API，原始响应缓存到 `<root>/api/<qid>-files.json`（兼容既有缓存），过滤 JPEG/PNG/WEBP，校验作者与许可，清理 HTML 描述；输出：

- `<root>/<qid>-links.json`：纯标题数组，供 227 `vision.discover_school`。
- `<root>/manifest.json`：各校 `links` 对象数组，供 `campus_queue`；增量合并既有校，不覆盖未列学校。

`import` 读取 `<root>/discovery.json`（每校选中序号字典），按序号把已选条目并入清单，**不重新发现、不下载**；既有 `<root>/<qid>-<序号>.source` 文件供后续下载阶段复用。支持每校 `--limit`、`--qid` 重复过滤、限速、失败隔离与断点。

```sh
# 从外部学校数组采集候选（离线测试注入 mock fetcher）
python backend/pipelines/campus/collection/commons_intake.py fetch --manifest backend/pipelines/campus/collection/schools.json --root archives/campus-queue --limit 10
python backend/pipelines/campus/collection/commons_intake.py import --root archives/campus-queue --discovery archives/campus-queue/discovery.json --limit 10
```

API 参数：`action=query, generator=categorymembers, gcmtitle=Category:<类别>, gcmtype=file, gcmlimit=20, prop=imageinfo, iiprop=url|size|mime|extmetadata|sha1, iiurlwidth=1280, format=json`。

字段语义：`source` 为 Commons 文件页（descriptionurl）；`originalUrl` 为原图地址；`url` 为下载用缩略图/原图地址，必须落在图片主机白名单，HTML 页面不会被当作图片。缺失 mime 时按文件名后缀预筛，下载阶段再校验实际图像格式。

## 外部清单格式

`--manifest` 指向一个 JSON 数组，每项：

```json
{
  "qid": "Q13371",
  "name": "Harvard University",
  "commonsCategory": "Campus of Harvard University",
  "links": [
    {
      "title": "Memorial Hall exterior.jpg",
      "source": "https://commons.wikimedia.org/wiki/File:Memorial_Hall_exterior.jpg",
      "author": "Tester",
      "license": "CC BY-SA 4.0",
      "licenseUrl": "https://creativecommons.org/licenses/by-sa/4.0",
      "url": "https://upload.wikimedia.org/wikipedia/commons/thumb/x/Memorial_Hall_exterior.jpg",
      "hard": false
    }
  ]
}
```

- `links` 为离线候选表；发现返回序号按表内 0 基 id 匹配。缺省可对接 Commons 官方 API（fetcher 为注入点，测试用 mock）。
- `hard: true` 的疑难样本评分阶段带图单独复核，其余直连 Qwen。

## 状态目录与回执

状态目录由环境变量 `UNIRANK_CAMPUS_DIR` 指定，默认 `archives/campus-queue/`：

- `candidates/<qid>.json`：内部候选审计清单（含各阶段状态、评分、派生哈希、错误信息）。
- `derivatives/`：原始图、WebP 相册图、JPEG 视觉输入缓存（扁平文件）。
- 队列**不写**任何对外发布清单；正式 `campus-album-v1` 成品由 Jack 提供的转换器生成与导出，本队列不重复转换或导出。

分阶段回执为本地独立 JSONL，队列只读、按 `(qid, sha256)` 匹配（兼容旧字段 `hash`），各阶段独立去重；**同一文件按记录顺序最后一条生效**，后写的拒绝/撤回覆盖先前批准：

| 文件 | 阶段 | 计入条件 |
| --- | --- | --- |
| `audit-receipts.jsonl` | 审核通过 | `decision/status` 为 `approved/success/ok/done/verified`，且 `affiliationVerified is true`（校属通过）与 `licenseVerified is true`（许可通过）严格为真；字符串 `"false"` 不算通过 |
| `intake-receipts.jsonl` | 已入库 | 仅接受 `status=success`（不接受 `ok/done`） |
| `cdn-receipts.jsonl` | CDN 成功 | 仅接受 `status=success` |
| `publish-receipts.jsonl` | 已发布 | 仅接受 `status=success` |

每行字段：`qid`、`sha256`（或 `hash`）、`decision`/`status`，审核回执另带 `affiliationVerified`、`licenseVerified`。回执也可按校放在 `<root>/<QID>/<stage>.jsonl`；目录名与条目 `qid` 不一致的错校条目被拒绝。

阶段链：审核通过 → 入库 → CDN → 发布；下游只在上游全部具备时才计入，前序缺失不计下游。回执拒绝或撤回立即生效，不留旧导出。

## 命令

在仓库根目录执行：

```sh
# 全流程（发现 → 下载 → 派生 → 评分 → 审核 → 发布）
python backend/pipelines/campus/collection/campus_queue.py all --manifest backend/pipelines/campus/collection/schools.json

# 单阶段
python backend/pipelines/campus/collection/campus_queue.py discover --manifest backend/pipelines/campus/collection/schools.json
python backend/pipelines/campus/collection/campus_queue.py download --qid Q13371 --limit 16
python backend/pipelines/campus/collection/campus_queue.py derive
python backend/pipelines/campus/collection/campus_queue.py score --serial
python backend/pipelines/campus/collection/campus_queue.py audit
python backend/pipelines/campus/collection/campus_queue.py publish
```

参数：

- `--qid`：只处理指定学校。
- `--limit N`：每校发现候选上限。
- `--serial`：单工（默认行为，保留入口）。
- `--failed`：只重跑携带错误的候选（断点续跑）。

下载与评分门禁：

- 仅允许 HTTPS；受限域名白名单 `upload.wikimedia.org`、`thumb.wikimedia.org`、`commons.wikimedia.org`；许可无效条目禁止下载与评分。
- 单文件大小上限 `MAX_DOWNLOAD_BYTES`（默认 25 MiB），流式分块读取，HTML 响应直接拒绝；429 记录下次执行时间（`nextRunAt`）并让路，不长睡堵塞其他校；同一批次不再请求已被 429 冷却的受限域，`nextRunAt` 之前不在本批次再次调度；按链接清单与真实 SHA-256 哈希去重，不虚增发现、不重复调模型。
- 两次抓取间隔由 `UNIRANK_QUEUE_FETCH_GAP_S`（默认 1.0 秒）限速，并发下生效。

## 批量只读发现（discover_batch.py）

逐校执行 `vision.discover_school`，使用每校 `<qid>-links.json` 真实标题表，复用 `state/discovery.json` 断点；每个任务前检查共享槽位，活动任务达到上限即主动暂停；过期租位（`expires` 已过）不计入活动槽位，对新闻积压主动让行。不修改外部服务、不读取本机凭据。

```sh
python backend/pipelines/campus/collection/discover_batch.py --manifest backend/pipelines/campus/collection/schools.json --root archives/campus-queue
```

## 交付清单校验（manifest_check.py）

本模块是对 Jack 已经过 Schema 校验的 `campus-album-v1` 成品清单的**额外**校验；转换器与正式导出由 Jack 负责，本队列不重复写转换或导出。成品顶层：`version="campus-album-v1"`、`qid`、`count`、`items`；每项：`qid`、`sha256`、`key`、`commonsPage`、`license`、`licenseUrl`、`author`、`title`、`reviewed`。

校验规则：

- 文件名严格匹配 `^Q[1-9][0-9]*\.json$`；文件名、顶层与条目 `qid` 一致；`count` 与条目数一致；`(qid, sha256)` 不得重复。
- `key` 必须存在且严格等于 `QID/<sha256>.webp`，后缀为真实 `.webp`；拒绝缺键、错校、假后缀、键哈希冲突。
- Commons 页面、作者、许可 URL 相互一致；`sha256` 为全值 64 位十六进制。
- 正式清单另需：`reviewed=true`、`status=reviewed`、`affiliationVerified=true`、`storageVerified=true`、`cdnVerified=true`，且具备审核、入库、CDN 成功回执；错校、缺键、冲突、重复一律拒绝。
- 隔离预览可待审（`preview=True`），不要求回执，但不得上传。旧顶层数组仅在显式 `Q13371` 且逐行无错校时可被接受；实际 v1 封装由 Jack 转换器完成。

```sh
# 校验（回执为本地 JSONL：audit / intake / cdn）
python -c "import sys,pathlib; sys.path.insert(0,'backend/pipelines/campus/collection'); import manifest_check as m; print(m.validate_school_manifest(pathlib.Path('archives/campus-queue/Q13371.json'), {'audit': m.load_receipt_set(pathlib.Path('archives/campus-queue/audit-receipts.jsonl')), 'intake': m.load_receipt_set(pathlib.Path('archives/campus-queue/intake-receipts.jsonl')), 'cdn': m.load_receipt_set(pathlib.Path('archives/campus-queue/cdn-receipts.jsonl'))}))"
```

## 正式只读对账（reconcile.py）

独立的正式对账入口，针对 Jack 已转换且过其 Schema 的 `campus-album-v1 <QID>.json` 与只读回执根目录；与队列内部独立审计统计分开，带 `runId` 的正式回执不会混入内部批次计数。本入口不生成发布清单、不填审核、不写回执、不联网。

回执布局：`<receipts>/<QID>/intake.jsonl`、`<receipts>/<QID>/cdn.jsonl`，可选 `<receipts>/<QID>/reuse.jsonl`（intake 中 `action=reused` 的子集）。每行字段：`stage`、`qid`、`sha256`、`hash`、`key`、`runId`、`status`、`bytes`、`action`。

逐条校验：`stage` 等于文件名 stem；`qid` 与路径及清单一致；`hash == sha256 == 清单哈希`；`key == QID/sha256.webp`；`runId` 非空；`bytes` 等于清单正整数；`status` 精确 `success`；`action` 必填，`intake`/`cdn` 为 `created`/`reused`，且同一哈希的 `cdn.action` 必须与 `intake.action` 完全一致；`reuse` 为 `reused`。清单严格核对文件名、顶层 `qid`、每条目 `qid`、`key`、哈希唯一性与非空 `count`。

合并 intake + cdn + reuse 后，全局 `runId` 集合必须恰为 1（同批次单 runId，不串批）；`reuse.jsonl` 逐行 `stage=reuse`、`action=reused`，且为 intake 已复用项子集。任一缺失、失败、冲突、错校、串批即 `ok=false`，`storageVerified=cdnVerified=false`、`created=reused=0`，不允许部分成功被当成完整批次；完全相同的重复行幂等只计一次，并返回成功 `runId`。

按实际回执输出 `storageVerified`、`cdnVerified`、`created`、`reused`。`reuse.jsonl` 只列已入库复用项，不计新增；仅 `action=created` 计新增。

```sh
python backend/pipelines/campus/collection/reconcile.py \
  --manifest archives/campus-queue/Q13371.json \
  --receipts archives/campus-queue/receipts \
  --reuse archives/campus-queue/receipts/Q13371/reuse.jsonl
```

## 阶段与统计

内部处理状态：`discovered → downloaded → derived → scored`；审核/入库/CDN/发布不写内部标记，全部由独立回执判定。

- 内部候选在人工审核前可以评分；评分与派生结果保留，含小图、低分。
- 发现/审核/入库/发布分别按来源与校图哈希去重；同一批重复运行只处理一次，第二轮不重复调用模型或抓取。
- 可发布视图只计入同时满足：审核回执（校属+许可）、入库回执、CDN 回执、发布回执，且有常规直连三组分项分、三语图注完整（中/英/日均非空）、`features` 非空。复核结果不视为常规评分。
- 下游阶段上游缺失不计入；回执拒绝或撤回立即生效。队列不写「已发布」标记，不生成对外发布文件。
- 评分缓存按 `cache_key = inputHash|route` 落盘，断点复跑只复用相同输入哈希、相同路由的记录；复核与直连（Qwen）不可混用。调模型前先校验真实 JPEG：文件缺失记 `missing_jpeg`、哈希不符记 `cache_hash_mismatch`，均跳过留错、不调模型（首次调用与缓存复用同口径）。
- 评分落盘：仅真实 CLI 包装器把成功直连原始返回（含 `started`、`ms`、`sha256`、`result` 且无 `error`）追加到隔离状态目录 `ratings.jsonl`；缓存复用、失败或缺字段不写，不补造历史记录、不假时戳，无事件上报。

## 隔离专项测试

不联网、不触达真实模型：

```sh
python -m unittest tests.queue_test tests.reconcile_test tests.commons_intake_test tests.discover_batch_test tests.manifest_check_test
```

覆盖：双校走完全流程；二轮重跑零模型调用、零下载；未回执候选不进发布视图；回执按 `(qid, sha256)` 分阶段独立去重、末条生效，下游缺上游不计入，撤回立即生效；审核回执须严格校属与许可通过，`intake/cdn/publish` 仅认 `success`；同内容哈希同路由评分复用、复核与直连不混用并校验 JPEG 哈希；许可/主机/HTTPS/大小/链接与哈希去重校验；大图派生尺寸约束；发布资格（图注/features/常规分、行内许可一致）与撤销清理；Commons 采集过滤、缓存复用、索引导入与越界跳过；429 记录下次执行、冷却同域并让路；批量发现按标题表与槽位预检、过期租位让行；正式对账按 `runId/key/bytes/action/stage` 全量校验、错校/串批/缺项/矛盾关闭；`campus-album-v1` 成品文件名/qid/键/哈希/后缀/重复/回执门禁；阶段统计幂等。
