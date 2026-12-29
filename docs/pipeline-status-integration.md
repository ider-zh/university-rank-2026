# pipeline 模块状态接入说明（v1，3402663 契约）

本文件记录原版本实验。当前注册、契约和回归入口见 [模块接入说明](status-module.md)，下列旧路径仅供历史对照。

本说明记录把 v1 指标契约（`jack/unirank-status` @ `3402663`）落到
`scripts/pipeline` 模块的接入与验收结果。接收端（collector）已上线于受信采集机
`192.168.1.227`；本任务先隔离 HOME 模拟，再在生产只发送**真实事件**，并用
`--verify` 只读比对复核。

## 1. 模块与注册表核对

- 注册表 `backend/status/modules.json`（自 `3402663` 原样复制）：
  `pipeline` 已注册为 `{"path":"scripts/pipeline","mode":"events","label":"院校数据处理"}`。
  远端 collector 的 `modules.json` 中 pipeline 同样为 `label 院校数据处理`（已核对一致）。
- 适配器 `backend/status/metrics.py`（3402663，含 `output.count` 与 `--verify` 只读比对）。
- 契约校验 `schemas/status-v1.json`（output 允许可选 `count` 1–1000000）与
  `tests/status-contract.test.mjs`（3402663，含 aliases 与 count 校验）。
- 模块目录 `scripts/pipeline/`：
  - `status.py` —— 上报封装（Reporter 串行限速、指数退避、心跳优先、`at` 校时、`--verify`）
  - `runner.py` —— 统一 runner（Task/Runner，启动心跳 + 每 30 秒心跳独立于任务完成）
  - `tasks.py` —— 任务注册表 + 聚合产出推导 + 离线 demo
- `AGENTS.md` 追加「新模块监控」段（本工作区原先无 AGENTS.md，仅写入该段）。

## 2. 事件类型与稳定 ID 规则

| kind | 稳定 ID（stable_id） | 附加字段 | 说明 |
|------|---------------------|---------|------|
| `heartbeat` | 采样秒（Unix 整秒） | `active`、`backlog` | 每 30 秒一条；120 秒过期；active=执行中任务数，backlog=待执行数 |
| `task` | `批次:任务名` | `ok`(布尔) | 每个逻辑任务最终结果一次；成功率分母=当日已完成终态任务 |
| `output`（聚合） | `day:batch:partition:action` | `action`、`count` | 二选一取聚合；count=分区实际去重变更行数 1–1000000（我方始终显式给出）；空批跳过、跨日拆开、重试同 ID 幂等 |
| `usage` | 调用 ID | `tokens` | 仅计量明确模型调用；本管道无模型调用，**省略不发** |

- `id = sha256(str(stable_id)).hexdigest()`，小写 64 位，由适配器计算。
- `at` 为发生时的 Unix 整秒；聚合 `output` 的 `at` 用**提交秒**（与稳定 ID 中的北京时间
  自然日保持一致）；按北京时间（UTC+8）切日（`status.beijing_day`）。
- 每条 ≤1024 字节；字段严格等于 `schemas/status-v1.json` 允许集合；禁止文本详情、
  模型输入输出、身份信息、外部标识原文、凭据或连接参数。
- 350 校级批次不再逐行上报，聚合为 1 条 `output`（`count=350`）。

## 3. 上报通道（默认关闭）

- 受信 SSH 标准输入送入采集端：`ssh -oBatchMode=yes -oStrictHostKeyChecking=yes "$STATUS_SSH" "python3 ~/project/unirank-status/metrics.py"`；`--verify` 为同一命令加 ` --verify`。
- **默认关闭**：仅当 `STATUS_ENABLED=1` 且 `STATUS_SSH` 指向受信别名才启用；否则 dry-run（`--dry-run-path` 写 JSON lines，或标准输出）。
- 发送端自限速：每模块串行、每秒最多一次、失败指数退避（翻倍，上限 60s，成功复位）、心跳优先出队。
- 发送前校验 `at` 不晚于本地当前时间（两端校时，避免时钟偏差被拒）。
- 无任何公网写入口；凭据与连接参数不进代码、日志、事件、测试夹具或报告。

## 4. dry-run 复现命令

```sh
python scripts/pipeline/tasks.py                    # 离线 demo，打印 JSON lines
python scripts/pipeline/tasks.py --dry-run-path data/status_dryrun.jsonl

python -m unittest discover -s tests -p 'status*_test.py' -v
node --test tests/status-contract.test.mjs
```

每类一条 dry-run 样例（`at` 为运行时刻，仅演示形状）：

```json
{"v":1,"module":"pipeline","kind":"heartbeat","id":"02860e2fc2f1c39ce1521c952f981f3816f6389196a9035341d810ff4f193abf","at":1797597132,"active":0,"backlog":2}
{"v":1,"module":"pipeline","kind":"task","id":"09f7090c8016ba4e6d9e097af1eca9bb18205ded3fa162258c867e04dd2f4d9b","at":1797597133,"ok":true}
{"v":1,"module":"pipeline","kind":"output","id":"32f6ebf91d3c5748f8fe09f85582136ef33e4783d5d34dd7300c1de3d7c91768","at":1797597133,"action":"added","count":350}
```

（`usage` 省略：本管道无计量明确模型调用，不发 0 值事件。）

## 5. 测试结果

- Python 新增契约测试 `tests/status_pipeline_test.py`：**26 项全部通过**，覆盖：
  事件形状与严格字段集、未知字段被拒、kind 混合字段被拒、id 长度字符集、`at` 整数且 ≤now、
  各 kind 取值域、**output count 边界（0 拒、1 与 1000000 接受、1000001 拒）**、
  **跨日拆分**、**同 ID 重试幂等**、**空批跳过**、1024 字节上限（Reporter 拒 + 接收端 subprocess 拒）、
  **at 超前被拒**、**发送频率每秒不超过一次**、**心跳优先**、去重（INSERT OR IGNORE）、
  敏感信息禁止、故障降级（上报失败不影响任务结果、保留原 at/id、指数退避）、
  接收端 accepted/duplicate/verified 与 `--verify` 内容不一致即拒、350 批次聚合为单条 count=350。
- Python 全套 `python -m unittest discover -s tests -p '*_test.py'`：**99 项全部通过**（73 既有 + 26 新增，未破坏既有测试）。
- Node 契约测试 `tests/status-contract.test.mjs`（与 jack `44616a2` 逐字一致，见 5.1）：**2 项全部通过**。
  - 「v1 typed event, rejects extra fields and mixed kinds」：**通过**（含 count=0 拒、count=17496 接受）。
  - 「each new module has a monitoring registration」：**通过** —— 本工作区无
    `backend/news`、`scripts/news`、`scripts/campus`，按判据属单独模块工作区，
    跳过顶层扫描与 snapshot `existsSync`；`data` 已在忽略清单。wiki/pipeline/gaokao
    events 注册、路径唯一、backend/scripts 子目录漏接均通过。
- 场景覆盖（集成检出 snapshot 缺失、未注册顶层目录、`data` 忽略等 9 个隔离场景）由
  **jack 分支**承担（其在 `44616a2` 实测 Node 2/2、Python 47/47、9 个隔离场景通过），
  不在本分支重复。
- 既有 Node 测试：除 `data-contract.test.mjs` 的 5 项**既有失败**（`quality-summary.json`
  尺寸 885≠884 等数据漂移，与本接入无关、未改动任何数据文件）外，其余全部通过。

### 5.1 注册扫描适用范围裁定（jack 裁定，复制件逐字对齐 44616a2）

按 jack 裁定，本分支只做**逐字复制件对齐与本地验证**，不另造实现（我方此前的
`tests/status-contract-scope.mjs` 与 `tests/status-contract-scope.test.mjs` 已撤掉，
避免第二份口径来源）。裁定要点（已落在 `tests/status-contract.test.mjs` 与
`docs/status-module.md` 的 jack `44616a2` 版本中）：

- **`data` 不注册**：顶层 `data/` 为本地输出目录，跳过扫描和注册，不纳入 `modules.json`，
  也不把批次输出挪出仓库根。
- **完整扫描仅集成检出**：仅当 `backend/news`、`scripts/news`、`scripts/campus` 同时
  存在时（集成检出），另检查顶层目录（`data` 等忽略项除外）和全部 snapshot 路径的
  `existsSync`（snapshot 缺失必须被抓到）。
- **单独工作区保留三项检查**：wiki/pipeline/gaokao 的 events 注册、路径唯一性
  （`all.length === paths.size`）、现有 backend 与 scripts 子目录的漏接检查；
  不对本分支不存在的 snapshot 模块强制 `existsSync`。

复制件与 jack `44616a2` **逐字一致**（sha256 已比对）。复现命令：

```sh
git show 44616a2:tests/status-contract.test.mjs > tests/status-contract.test.mjs
git show 44616a2:docs/status-module.md > docs/status-module.md
```

本地复跑结果：

```sh
node --test tests/status*.test.mjs          # 2/2 通过（本工作区单独模块检出）
python -m unittest discover -s tests -p 'status*_test.py'   # 26/26 通过
python -m unittest discover -s tests -p '*_test.py'         # 99/99 通过
```

## 6. 验收实测（collector 192.168.1.227）

### 6.1 隔离 HOME 模拟（不污染生产库）

用临时 `HOME=/tmp/status-sim` 在采集机跑同一条 `metrics.py` 命令：

| 步骤 | 命令 | 输出 | 退出码 |
|------|------|------|--------|
| 首次写入 | `metrics.py` < 心跳 JSON | `accepted` | 0 |
| 重复写入 | `metrics.py` < 同一 JSON | `duplicate` | 0 |
| 只读比对 | `metrics.py --verify` < 同一 JSON | `verified` | 0 |
| 内容不一致 | `metrics.py --verify` < 同 id、at+1 | `Rejected metric` | 1 |

隔离库最终仅 **1 行**（重复不累计、verify 只读、不一致拒绝），确认未污染生产库。

### 6.2 生产真实事件（仅真实事件，最小条数）

以 `STATUS_ENABLED=1 STATUS_SSH=192.168.1.227` 通过统一 runner 跑一次真实只读任务
（`scripts/us_edu_ipeds_validate.py`，32/32 PASS），实际发出 **2 条**真实事件：

```json
{"v":1,"module":"pipeline","kind":"heartbeat","id":"884b66ca528adf12980b4c1c968ff8b772579546c230c0991fd11df5bf5cf96f","at":1797597064,"active":0,"backlog":1}
{"v":1,"module":"pipeline","kind":"task","id":"b1ac3aa9511236e9e4ba59007002a596a0beb5c6d147b9b15382426ff599e144","at":1797597064,"ok":true}
```

随后用 `metrics.py --verify` 原样提交同一份 JSON 只读比对：两者均输出 **`verified`**（退出码 0）。

## 7. 声明与上线前核对项

**声明**：未 push；生产未收到任何伪造/测试事件（隔离 HOME 在 `/tmp/status-sim`，已删除；
生产仅发上述 2 条真实事件）；未改榜单与任何 release/manifest/指针；未改
`us-edu-20261102` 与 `us-edu-item105-ipeds` 的既有产物（仅按维护者指示改
`FINDINGS.md` 一处措辞：第 78 行「20 校不一致」改为「10 校不一致（20 项校×口径值对）」
并补「对账基数 344 校／682 个数值对」，`audit.json` 的 `mismatchCount` 仍为 20、distinct
UNITID 10 校不变）。

上线前仍需与维护者核对：

1. **注册表与展示名**：3402663 共享注册表为 6 模块清单；本分支只有 `scripts/pipeline`。
   注册扫描的分支收敛已按 jack 裁定以 `44616a2` 逐字复制件落地（`data` 忽略、集成/单独
   两种适用范围，见 5.1），本工作区 node 契约测试 2/2 通过，合并到完整分支后 snapshot
   缺失仍被 `existsSync` 抓到（场景覆盖在 jack 分支）；
   上线仍需确认 pipeline 展示名「院校数据处理」与只读页面入口（无入链、禁索引）。
2. **接收端版本**：确认 collector `metrics.py` 与 `schemas/status-v1.json` 一致（远端已核对
   支持 `--verify` 与 output `count`）。
3. **`STATUS_SSH` 别名与受限命令**：`192.168.1.227`，最小权限命令仅
   `python3 ~/project/unirank-status/metrics.py` 与其 `--verify` 形式。
4. **时钟与权限**：两端校时；`at` 为 Unix 整秒、北京时间切日；接收端 `umask 0o077`。
5. **备份与回滚**：备份现有配置；先部署接收端与注册表，再 `STATUS_ENABLED=1`；保存版本与回滚步骤。

## 8. 与契约逐条对照

| 契约要求 | 本接入落点 |
|---------|-----------|
| 复用 `backend/status/metrics.py`，注册 `scripts/pipeline` events | `backend/status/*` 原样复制；`status.py` 复用 `metrics.event` |
| `event(module, kind, stable_id, at=...)`；id 为 sha256 小写 64 位 | 各 builder 委托 `metrics.event` |
| heartbeat active/backlog，每 30 秒 | `runner.Runner` 启动心跳 + 30s 线程，独立于任务完成 |
| task ok 布尔，稳定 ID = 批次+任务 | `Runner.run` 每任务完成发一条 `task_event` |
| usage 仅计量明确模型调用，无则省略 | 本管道无模型调用，不发出（builder 保留但未调用） |
| output 聚合 `day:batch:partition:action` + count，at 用提交秒 | `status.aggregated_output` + `tasks.ipeds_outputs`（count=350） |
| at 为 Unix 整秒、北京时间切日、不晚于本地 | `beijing_day`；`at_not_future` 发送前校验 |
| 每条 ≤1024 字节、字段严格、禁敏感信息 | `Reporter._encode` 超长即拒；事件仅散列/计数/布尔/枚举 |
| 受信 SSH stdin、默认关闭、STATUS_ENABLED=1 | `shipping_enabled()` + `STATUS_ENABLED`/`STATUS_SSH` |
| 发送端自限速：串行、≤1/s、指数退避、心跳优先 | `Reporter` 优先级队列 + 限速 + 退避 |
| accepted/duplicate/verified、--verify 只读比对 | 复用 collector `metrics.py`；第 6 节实测通过 |
