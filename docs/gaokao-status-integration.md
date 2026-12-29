# gaokao 模块状态接入说明（v1，3402663 契约）

本文件记录原版本实验。当前注册、契约和回归入口见 [模块接入说明](status-module.md)，下列旧路径仅供历史对照。

本说明记录把 UniRank v1 指标契约（`jack/unirank-status` @ `3402663`）落到
`scripts/gaokao` 模块的接入与离线联调结果。接收端（collector）已上线于受信采集机。
本任务先隔离 HOME 模拟三态，再在生产只发送**真实事件**，并用 `--verify` 只读比对复核。
全程未 push、未改线上、未改榜单及 ranking/manifest/release 指针、未动 main。

## 1. 模块与注册表核对

- 注册表 `backend/status/modules.json`（3402663 原样）：`gaokao` 注册为
  `{"path":"scripts/gaokao","mode":"events","label":"高考录取线"}`。
  远端 collector 的 `modules.json` 同样注册 gaokao 为 events、 label 高考录取线（已只读核对一致）。
- 适配器 `backend/status/metrics.py`（含 `output.count` 与 `--verify`）本地与远端
  sha256 均为 `0a205199ba9ae5fadebe35e450ce1ee4b45d851b1925012dd564f47016357c7f`，版本一致。
- 契约 `schemas/status-v1.json` 与 `tests/status-contract.test.mjs` 采用 3402663 最新版。
- 模块目录 `scripts/gaokao/`：
  - `status.py` —— 上报封装（复用 `backend.status.metrics.event`；Reporter 串行限速、
    指数退避、心跳优先、`at` 校时、`--verify`、批量聚合推导）
  - `runner.py` —— 统一 runner（Task/Runner，启动心跳 + 每 30 秒心跳，独立于任务完成）
  - `tasks.py` —— 任务注册表 + 聚合产出推导 + 离线 demo
  - `__init__.py` —— 包标记

## 2. 事件类型与稳定 ID 规则

| kind | 稳定 ID（stable_id） | 附加字段 | 说明 |
|------|---------------------|---------|------|
| `heartbeat` | 采样秒（Unix 整秒） | `active`、`backlog` | 每 30 秒一条；120 秒过期；active=执行中任务数，backlog=待执行数 |
| `task` | `批次:任务名` | `ok`(布尔) | 每个逻辑任务最终结果一次；成功率分母=当日已完成任务 |
| `output`（聚合） | `day:batch:partition:action` | `action`、`count` | 大批量按北京时间自然日、不可变导入批次、互斥稳定分区、action 聚合；count=分区实际去重变更行数 1–1000000；空批跳过、跨日拆开、重试同 ID、不逐行上报 |
| `output`（逐条） | `稳定记录ID:变更版本` | `action` | 每次新增/修改业务记录一笔，修改用 updated，省略 count（按 1 条） |
| `usage` | 调用 ID | `tokens` | 仅计量明确模型调用，tokens=输入+输出；gaokao 构建/审计任务无模型调用来源，**省略不发** |

- `id = sha256(str(stable_id)).hexdigest()`，小写 64 位，由共享适配器计算。
- `at` 为发生时的 Unix 整秒；聚合 `output` 的 `at` 用**提交秒**（与稳定 ID 中的北京时间
  自然日一致）；按北京时间（UTC+8）切日。
- 每条 ≤1024 字节；字段严格等于 `schemas/status-v1.json` 允许集合；禁止文本详情、
  模型输入输出、身份信息、外部标识原文、凭据或连接参数。
- 按模块、类型、摘要首次入账，重复重放不累计。

## 3. 上报通道（默认关闭）

- 受信 SSH 标准输入送入采集端：`ssh -oBatchMode=yes -oStrictHostKeyChecking=yes "$STATUS_SSH" "python3 ~/project/unirank-status/metrics.py"`；`--verify` 为同一命令加 ` --verify`。
- **默认关闭**：仅当 `STATUS_ENABLED=1` 且 `STATUS_SSH` 指向受信别名才启用；否则 dry-run
  （`--dry-run-path` 写 JSON lines，或标准输出）。
- 发送端自限速：每模块串行、每秒最多一次、失败指数退避（翻倍，上限 60s，成功复位）、心跳优先出队。
- 发送前校验 `at` 不晚于本地当前时间（两端校时，拒绝未来时间）。
- 无任何公网写入口；凭据与连接参数不进代码、日志、事件、测试夹具或报告。

## 4. 可复现自测命令

```sh
# Python 契约/行为单测（34 项，含隔离 HOME 接收端三态）
python -m unittest discover -s tests -p 'status*_test.py' -v

# 全量 Python 回归（81 项）
python -m unittest discover -s tests -p '*_test.py'

# Node 契约测试（2+2 项；ajv 需在 node_modules）
node --test tests/status-contract.test.mjs tests/status-campus-contract.test.mjs

# 离线 dry-run demo（打印四类事件 JSON lines，不发送）
python scripts/gaokao/tasks.py
python scripts/gaokao/tasks.py --dry-run-path data/status_gaokao_dryrun.jsonl
```

脱敏事件样例（聚合量级用 count 表达，稳定 ID 为 SHA-256 摘要，无业务主键原文）：

```json
{"v":1,"module":"gaokao","kind":"heartbeat","id":"1117755d300ef4c68fa5cc5776a00b9135594fd4de1fd661a29e10b6cb2f3a07","at":1797669453,"active":0,"backlog":2}
{"v":1,"module":"gaokao","kind":"task","id":"d5d894f4febad32d79b639e436c8bc3ccad68f074a9bc6367bfad1e4c289947b","at":1797669454,"ok":true}
{"v":1,"module":"gaokao","kind":"output","id":"bbb30b7d3a60f2e2eef2e7aab487ee624e09257111a484258401d4481a6c0ba7","at":1797669454,"action":"added","count":17496}
{"v":1,"module":"gaokao","kind":"output","id":"ab2dc62629d7f1aef3947f08870717b5b827c27c1f03267aa18bb2a689fe2a91","at":1797669454,"action":"added","count":3}
{"v":1,"module":"gaokao","kind":"output","id":"c7e736591d3832ad83cfe9609dc9c3cbc87fa5d38b8dfc4bad0cc7412e82a5e1","at":1797669454,"action":"updated","count":2}
```

`usage` 省略：gaokao 构建/审计任务无计量明确的模型调用来源，不发 0 值事件。

## 5. 测试结果

- `tests/status_gaokao_test.py`：**34 项全部通过**，覆盖四类事件严格字段集、未知字段/混合字段/错误版本与模块被拒、
  取值域、output count 边界（0/1000001 拒，1/1000000 接受）、id 为稳定 ID 的 SHA-256、
  at 整数且不超前、同 ID 去重不累计、跨日拆分、`17496` 单条聚合、混合 added/updated 两条、
  逐条记录版本区分、空批跳过、1024 字节上限、限速每秒一次、心跳优先、失败降级保留原 at/id 并退避、
  敏感信息隔离、接收端 accepted/duplicate/verified 与内容不一致拒绝。
- 全量 Python：`81 项全部通过`（既有测试无回归）。
- Node 契约：`tests/status-contract.test.mjs` 2/2、`tests/status-campus-contract.test.mjs` 2/2，共 6/6 通过
  （含 3402663 的 count=17496、gaokao events 注册、路径唯一性、目录漏接检查）。

## 6. 验收实测（受信采集机）

### 6.1 隔离 HOME 三态（不污染生产库）

用 `mktemp -d` 建立临时 HOME，只在该目录生成事件库，跑与生产相同的 `metrics.py` 命令。
以批量聚合事件（count=17496）为例：

| 步骤 | 命令要点 | 输出 | 退出码 |
|------|---------|------|--------|
| 首次写入 | `printf '%s' "$PAYLOAD" \| HOME="$T" python3 .../metrics.py` | `accepted` | 0 |
| 重复写入 | 同一 JSON 再送一次 | `duplicate` | 0 |
| 只读比对 | 同一 JSON 加 `--verify` | `verified` | 0 |
| 内容不一致 | 同 id 但 at+1 加 `--verify` | `Rejected metric` | 1 |

隔离库最终仅 **1 行**（重复不累计、verify 只读、不一致拒绝），临时目录已删除。

### 6.2 生产真实事件（仅真实事件，最小条数）

以 `STATUS_ENABLED=1 STATUS_SSH=<受信别名>` 通过统一 runner 跑一次真实只读任务
（`scripts/gaokao/layer-coverage.mjs`，只读审计 2025/2026 已发布录取线数据集，结果 ok=true），
实际发出 **2 条**真实事件：

```json
{"v":1,"module":"gaokao","kind":"heartbeat","id":"b46813c39fe562e657430f825b823e247a41ada039c25d499587d122fb15ecd2","at":1797669384,"active":0,"backlog":1}
{"v":1,"module":"gaokao","kind":"task","id":"d5d894f4febad32d79b639e436c8bc3ccad68f074a9bc6367bfad1e4c289947b","at":1797669403,"ok":true}
```

随后将同一份 JSON 原样加 `--verify` 只读比对：两者均输出 **`verified`**（退出码 0）。
再将这 2 条原样重放：均返回 **`duplicate`**（重复不累计）。

## 7. output 聚合量级说明

- **17,496 条单日单分区全新增**：按北京时间自然日、不可变导入批次、互斥分区 `all`、action `added`
  聚合为 **1 条** `output`（`count=17496`），不逐行上报；稳定 ID 为
  `day:gaokao-cn-20261219:all:added` 的 SHA-256 摘要，`at` 为提交秒。
- **混合更新**：同一批次下新增与修改分属互斥分区，分别发 `added` 与 `updated` 各一条
  （demo 中各 count=3 与 count=2，重复行按 `记录ID+版本` 去重）。
- **逐条业务记录**：每次新增/修改按稳定记录 ID + 变更版本发 `output`，`action=added/updated`，
  省略 count（按 1 条计）；变更版本变化即产生不同稳定 ID。
- 空批跳过；跨日按北京时间拆成不同稳定 ID；同批重试沿用原分区与原 ID，幂等不累计。

## 8. 声明与上线前核对项

**声明**：未 push；生产未收到任何伪造/测试事件（三态测试在隔离 HOME，已删除；生产仅发上述 2 条真实事件）；
未改线上、未改榜单与任何 release/manifest/指针、未动 main、未改既有榜单产物。
凭据、连接参数、模型输入输出、外部标识原文未写入事件、代码、日志或报告。

上线前仍需与维护者核对：

1. **注册表与展示名**：gaokao 已注册 events，展示名「高考录取线」；确认只读页面入口（无入链、禁索引）。
2. **接收端版本**：远端 metrics.py 与本地 3402663 一致，支持 `--verify` 与 output `count`（已核对）。
3. **STATUS_SSH 别名与受限命令**：使用已有受信别名，最小权限命令仅
   `python3 ~/project/unirank-status/metrics.py` 与其 `--verify` 形式。
4. **时钟与权限**：两端校时（实测相差约 2 秒）；`at` 为 Unix 整秒、北京时间切日；接收端 `umask 0o077`。
5. **备份与回滚**：备份现有配置；先部署接收端与注册表，再 `STATUS_ENABLED=1`；保存版本与回滚步骤。

## 9. 与契约逐条对照

| 契约要求 | 本接入落点 |
|---------|-----------|
| 复用 `backend/status/metrics.py`，注册 `scripts/gaokao` events | `backend/status/*` 原样；`status.py` 复用 `metrics.event`；gaokao 已注册 |
| `event(module, kind, stable_id, at=...)`；id 为 sha256 小写 64 位 | 各 builder 委托 `metrics.event` |
| heartbeat active/backlog，每 30 秒，120 秒过期 | `runner.Runner` 启动心跳 + 30s 线程，独立于任务完成 |
| task ok 布尔，稳定 ID = 批次+任务 | `Runner.run` 每任务完成发一条 `task_event` |
| usage 仅计量明确模型调用，无则省略 | 本模块无模型调用来源，不发出（builder 保留但未调用） |
| output 聚合 `day:batch:partition:action` + count，at 用提交秒 | `status.aggregate_outputs` / `aggregated_output`；count=17496 单条 |
| 逐条 output 稳定 ID=记录ID+变更版本 | `status.record_output` |
| at 为 Unix 整秒、北京时间切日、不晚于本地 | `beijing_day`；`at_not_future` 发送前校验 |
| 每条 ≤1024 字节、字段严格、禁敏感信息 | `Reporter._encode` 超长即拒；事件仅摘要/计数/布尔/枚举 |
| 受信 SSH stdin、默认关闭、STATUS_ENABLED=1 | `shipping_enabled()` + `STATUS_ENABLED`/`STATUS_SSH` |
| 发送端自限速：串行、≤1/s、指数退避、心跳优先 | `Reporter` 优先级队列 + 限速 + 退避 |
| accepted/duplicate/verified、--verify 只读比对 | 复用 collector `metrics.py`；第 6 节实测通过 |
