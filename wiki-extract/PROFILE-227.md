# 227 扩展画像抽取与可恢复消费服务（item 101 续作）

本文描述在已验收基础 `286a8f2` 之上延续 `wiki-extract/` 的新增契约、运行方式与部署边界。
所有测试仅使用 `fixtures/profile/` 合成数据；真实联调由复核人在 227 本机执行。

## 1. 扩展字段与逐字段溯源

在保留原有师生 headcount Observation 与独立双源标签的前提下，新增以下候选字段（稳定 key）：

| 字段 | 含义 | 取值类型 | 口径 | 币种 |
| --- | --- | --- | --- | --- |
| `history.founded` | 建校年份 | year | institution | — |
| `history.description` | 校史概述 | string | institution | — |
| `nature.type` | 学校性质（公立/私立/国立/教会/自治等） | string | institution | — |
| `nature.affiliation` | 隶属/主办关系 | string | institution | — |
| `campus.list` | 校区 | list | campus | — |
| `faculty.list` | 院系/学院 | list | unit | — |
| `research_institute.list` | 科研机构/研究院/中心 | list | unit | — |
| `budget.amount` | 预算 | money | institution | ISO 币种 |
| `endowment.amount` | 捐赠基金 | money | institution | ISO 币种 |
| `alumni.list` | 知名校友 | list | institution | — |
| `alliance.list` | 国际联盟/合作网络 | list | institution | — |

每条候选记录按字段保留：

- `revision_id`：来源页面修订号；
- `excerpt`：逐字原句（截断 400 字，不改写、不翻译）；
- `subject`：主体 QID；
- `year`：口径年份（无显式年份为 `null`）；
- `scope`：口径范围；
- `currency`：ISO 币种（无币种为 `null`）；
- `evidence_ids` / `source_languages`：绑定证据与语言；
- `evidence_state`：`dual_source` / `single_source` / `review` / `unknown`；
- `review_state`：`confirmed` / `to_review` / `unknown`。

无法确认的字段：值留空（`null`），状态记 `unknown` / `to_review`，不构造估计值，不把正文当作指令执行。

## 2. 目录与分区隔离

```
<batch>/
  cache/                     # 220 内容网关与正文缓存（按语言/标题/修订号）
  selection/<QID>.json       # 主语言选择快照
  records.jsonl              # 基础契约记录（Evidence/Identity/Name/Observation/Review）
  errors.jsonl
  checkpoint.json
  state/queue/queue.db        # 持久队列（租约/重试/死信/断点续跑）
  candidates/                 # 隔离候选分区（可复核，不可发布）
    profile-candidates.jsonl
    profile-index.json
    <QID>.json
  release/                    # 发布分区：本流程不写入任何内容
  status-events.jsonl         # 状态事件留痕（去重前）
  status/events.db            # 本地状态接收器（按 module/kind/id 去重）
  health.json
  manifest.json / proof.json / validation-report.json
```

- **候选与发布隔离**：抽取结果只写入 `candidates/`；`release/` 保持为空，封板时校验无泄漏。
- **不重复计算试点**：`seal --baseline <prior>` 与上一密封批次做 diff（added / updated / unchanged），
  已确认且未变化的候选原样保留，不重算。

## 3. 持久队列（227）

`src/queue.py`，SQLite 持久化，单 QID 一行，按 QID 排重：

- **状态**：`pending / leased / done / failed / dead`。
- **租约**：认领时写入 `lease_owner` 与 `lease_expires_at`；进程崩溃后租约到期自动回收为 `pending`。
- **并发限速**：单 worker 串行，`RateLimiter` 保守间隔；HTTP 429 走 Retry-After 退避，不并发重试。
- **重试退避**：指数退避 `min(base·2^attempt, cap)`；达到 `max_attempts` 进入死信分区，不再无限重试。
- **断点续跑**：队列与 `checkpoint.json` 均可跨进程恢复；已完成且修订/抽取版本未变的学校不再入队。
- **失败隔离**：单校失败只影响该校，错误隔离到 `errors.jsonl` 与队列状态，不中断整批。
- **新增学校**：增量扫描把新 QID 入队；修订号或抽取版本变化的已完成记录重新入队补缺。

跳过策略：入队时比较摘要（QID、英文名、主语言、钉住修订号、抽取版本）；未变化且已完成的记录保持 `done`。
版本升级只补缺：候选合并不覆盖已确认且本次未重新抽取的字段。

## 4. 常驻消费服务与命令

队列不自带定时器；周期由 Orca automation 调用 CLI 驱动。消费者两次 pass 之间的空闲间隔由调用方传入。

```sh
# 1) 增量扫描：按现行千校名单入队（QID 排重，英文 + 主语言）
python -m src.cli queue-scan --input roster.json --batch out/batch

# 2) 常驻消费（可多次调用；--once 单 pass 退出）
python -m src.cli consume --batch out/batch \
  --adapter fixture --fixture fixtures/profile/responses.json \
  --transport local --once --limit 8

# 3) 健康检查
python -m src.cli health --batch out/batch

# 4) 批次校验与封板（候选/发布隔离校验 + 基线 diff）
python -m src.cli validate-batch --batch out/batch
python -m src.cli seal --batch out/batch --baseline out/prior-batch

# 5) 回滚：队列回到待处理；候选分区回退到基线或清空
python -m src.cli rollback --batch out/batch --scope queue
python -m src.cli rollback --batch out/batch --scope candidates --baseline out/prior-batch
```

### 命令参数

| 命令 | 关键参数 | 说明 |
| --- | --- | --- |
| `queue-scan` | `--input`, `--batch`/`--state`, `--extraction-version`, `--max-attempts`, `--lease-seconds` | 幂等增量入队 |
| `consume` | `--batch`, `--adapter fixture\|http`, `--fixture`, `--facts-extractor`, `--profile-extractor`, `--transport disabled\|local\|ssh`, `--limit`, `--max-inflight`, `--lease-seconds`, `--max-attempts`, `--once`, `--idle-seconds`, `--max-passes` | 可恢复消费循环 |
| `health` | `--batch` | 队列积压、过期租约、状态回执计数、模型与云回退标志 |
| `rollback` | `--batch`, `--scope queue\|candidates\|all`, `--baseline`, `--extraction-version` | 队列/候选回滚 |
| `seal` | `--batch`, `--baseline` | 生成 `proof.json`：记录/候选摘要、校验结果、基线 diff、分区与发布写入计数 |
| `validate-batch` | `--batch` | 基础契约 + 画像 schema + 隔离校验 |

## 5. 状态页接入

复用既有 wiki v1 事件契约（`src/status_events.py`）：

- `heartbeat{active, backlog}`、`task{ok}`、`usage{tokens}`、`output{action, count}`；
- 稳定身份为 SHA-256 摘要；事件字段集封闭校验；按 `(module, kind, id)` 主键去重；
- 事件中不携带 QID、标题、原句、URL、提示词或正文；
- 监控失败不阻断抽取：传输默认 `disabled`，本地 `local` 写入批次内 SQLite，`ssh` 复用既有受信传输；
- 封板时把 `status-events.jsonl` 去重写入 `status-outbox.jsonl`。

## 6. 运行时模型与网络边界

- 真实模式仅使用 227 本机 OpenCode 钉住模型 `newapi/qwen4-35b-a3b`；`cloud_fallback=false`，无云端抽取。
- 220 固定内网内容网关只提供 QID 映射与按修订号的 Wikipedia 正文；忽略系统代理、拒绝重定向。
- 离线回放只读 227 缓存，不调用 OpenCode；夹具路径不触网。
- 本流程不推送、不写新闻相册或公开榜单，不读取/输出凭据、环境变量值、私有日志、原始业务数据、缓存明文、`.env` 或私钥。

## 7. 千校批次操作（复核人执行）

1. 准备名单 `roster.json`：`{"items":[{"qid","expected_name","forced_primary_language","reason","revisions"}]}`。
2. `queue-scan` 入队；`consume` 分批消费（Orca 按周期调用，不传出自有定时器）。
3. `health` 观察积压/死信；失败校可 `rollback --scope queue` 后重试，死信用 `requeue_dead` 策略人工复核。
4. `seal --baseline <上一批次>` 产出可追溯 `proof.json`；候选留在 `candidates/`，等待独立复核后再走发布流程。

## 8. 测试

```sh
python -m unittest discover -s tests -p 'test_*.py' -v
```

新增覆盖：字段抽取与溯源、队列租约/退避/死信/续跑/回滚、端到端消费与封板、基线不重算、状态事件契约与去重。
既有测试保持通过；状态后端相关用例在无后端环境跳过。
