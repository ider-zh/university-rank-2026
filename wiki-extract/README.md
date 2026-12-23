# UniRank 227 Wikipedia 正文抽取（item 101）

最新标签结果见 [六项主体歧义离线复核](reports/pilot-31-review/README.md)。[事项 95 的 30 校与北邮对照](reports/pilot-31/README.md) 保留原始判定、修订绑定、回放命令与状态回执。全部候选仅供内部复核。

**真实联调**见 [227 复现与五例验收](reports/live-227/README.md) 和 [脱敏证据](reports/live-227/proof.json)。从 `live/input.json` 的五校八页取得 6 条带原文和年份的候选，全部 hold。事项 103 真实五例有 3 条双源、2 条 unknown。仓库原有 `out/` 与 `reports/` 旧日志仅作历史开发记录，不作为本次实跑证据。

## 契约与版本

- `CONTRACT.md`：`1.0.0-draft.4-item101`，基于事项 79 `1.0.0-draft.1`。
- `contract-v1-draft1/`：事项 79 ZIP 的只读解包副本。
- `schemas/`：input / output / error / tag-input / tag-output / tag-error。
- 更正：draft.2 中「Wikidata 文本抓取/证据/验收」已废弃；Wikidata 网关仅做 QID→sitelink 映射，标签另读 229 已审计的结构化投影，正文只取 Wikipedia wikitext。

## 历史夹具与规则集复现（在本目录执行）

```sh
# 单元/契约测试（含新增 227 画像与队列用例）
python -m unittest discover -s tests -p 'test_*.py' -v

# 夹具实跑：中英文 / 英语同语 / 其他主语言 / 缺页
python -m src.cli run --input fixtures/input-main.json --adapter fixture \
  --fixture fixtures/220/responses.json --extractor fixture --out out/main
python -m src.cli run --input fixtures/input-zh-en.json --adapter fixture \
  --fixture fixtures/220/responses.json --extractor fixture --out out/zh-en
python -m src.cli run --input fixtures/input-en-same.json --adapter fixture \
  --fixture fixtures/220/responses.json --extractor fixture --out out/en-same
python -m src.cli run --input fixtures/input-other-language.json --adapter fixture \
  --fixture fixtures/220/responses.json --extractor fixture --out out/other-language

# 重复执行（幂等）、离线回放、断点续跑
python -m src.cli run --input fixtures/input-main.json --adapter fixture \
  --fixture fixtures/220/responses.json --extractor fixture --out out/main-repeat
python -m src.cli idempotency --a out/main --b out/main-repeat
python -m src.cli replay --input fixtures/input-main.json \
  --source-cache out/main/cache --extractor fixture --out out/replay
python -m src.cli run --input fixtures/input-partial.json --adapter fixture \
  --fixture fixtures/220/responses.json --extractor fixture --out out/resume
python -m src.cli run --input fixtures/input-main-resume.json --adapter fixture \
  --fixture fixtures/220/responses.json --extractor fixture --out out/resume

# 缓存命中（同一目录第二次回源跳过）
python -m src.cli run --input fixtures/input-main.json --adapter fixture \
  --fixture fixtures/220/responses.json --extractor fixture --out out/cache-hit --no-resume
python -m src.cli run --input fixtures/input-main.json --adapter fixture \
  --fixture fixtures/220/responses.json --extractor fixture --out out/cache-hit --no-resume

# 标签增量（独立开关）与查询
python -m src.cli tags --enabled --out out/tags
python -m src.cli tag-query --out out/tags --qid Q16952

# 契约校验
python -m src.cli validate --out out/main
```

## 历史夹具结果摘要

- `out/main`：47 行业务记录，13 条 Observation，全部带年份与原文证据；5 类错误各自隔离（缺页、QID 不符、重复 sitelink、冲突值、不可信文本）。
- 英语同语：Q13371 主语言 = en，`deduped` 含 en，不重复生成英文主记录。
- 其他主语言：Q172713 主语言 = de，依据 P37 结构化声明。
- 中英文：Q16955 主语言 = zh。
- 缺页：Q999999 记 `MISSING_PAGE`，不构造 0 或估计值。
- 幂等：两次 main 运行 `records.jsonl`、`errors.jsonl` 与所有 `selection/*.json` 逐字节一致。
- 回放：`out/replay` 只读缓存，47 行与首次一致，`replay_consistent=true`。
- 断点续跑：20 → 47 → 47 行，重复执行不重复回源。
- 缓存：同一目录第二次运行 10 次命中、0 次回源，记录逐字节一致。
- 标签：15 例（真实 5 / 合成 10）分开统计；3 条按随附示例声明判定 supported（哈佛 ivy、北大 985/211），MIT 未检出记 unknown，清华 429 记 unknown，冲突进 review；重跑逐字段一致。

## 真实模式边界

- `--adapter http --extractor opencode` 在 227 本机运行。220 提供固定 HTTP 内容网关，仅允许 QID 映射和按修订号取 Wikipedia 正文。网关地址可由 `UNIRANK_220_BASE_URL` 指定，校验固定内网端点。忽略系统代理，不接受重定向。
- 227 缓存正文、映射和模型结构化选择。CLI 真实输入要求显式学校英文名、主语言、理由及修订号。缺失或错配时拒绝猜测。离线回放不调用 OpenCode。
- `tags --enabled --live-run` 独立读取已验证正文与 `live/snapshot.json`。不传 `--live-run` 仅运行历史规则样例，真实样例的预填声明不能代替本次双源证据。

## 227 扩展画像与可恢复消费服务

详见 [PROFILE-227.md](PROFILE-227.md)。新增建校历史、性质、校区、院系、科研机构、预算、捐赠基金、知名校友与国际联盟候选字段，逐字段保留修订、原句、主体、年份、口径与币种；持久队列提供租约、并发限速、指数退避、断点续跑、失败隔离与死信。

```sh
# 增量扫描入队（QID 排重，英文 + 主语言）
python -m src.cli queue-scan --input fixtures/profile/roster.json --batch out/profile-batch

# 消费（--once 单 pass；常驻由 Orca 周期调用，服务不自设定时器）
python -m src.cli consume --batch out/profile-batch \
  --adapter fixture --fixture fixtures/profile/responses.json --transport local --once

# 健康检查 / 校验 / 封板（基线 diff，候选与发布隔离）
python -m src.cli health --batch out/profile-batch
python -m src.cli validate-batch --batch out/profile-batch
python -m src.cli seal --batch out/profile-batch --baseline out/prior-batch

# 回滚
python -m src.cli rollback --batch out/profile-batch --scope all --baseline out/prior-batch
```

真实模式仅钉住 227 本机 `newapi/qwen4-35b-a3b`，`cloud_fallback=false`；候选只写入隔离的 `candidates/`，`release/` 不写入。

## 生产入口（227，千校第二轮）

`src/production.py` 是 227 实跑入口；旧夹具 CLI（`src.cli`）保持不变。每校一个独立的
`<batch>/schools/<qid>/<fingerprint>/` 目录，fingerprint 由 QID + 各语言修订 + 抽取版本
决定；新修订落在新目录，旧目录不覆盖，验证通过才 `ack`，因此一所学校的 `MissingPage`
不会释放或拖累另一所。缓存与全局限速跨校共享，429 按 `Retry-After` 对**全队列**限流。

```sh
# 1) 导入并自主探测：catalog.json 只用于解析 release 指针
python -m src.production scan --batch runs/227 --adapter http \
  --catalog src/data/catalog.json --baseline reports/pilot-31-review
# 也支持直接传名单（不预填任何标题/修订/语言）
python -m src.production scan --batch runs/227 --adapter http \
  --ranking ../public/data/<release>/ranking.json --limit 20
# 延迟发现：按名单去重入队，不串行探测千校；修订在消费时才探测
python -m src.production scan --batch runs/227 --adapter http --defer-discovery \
  --ranking ../public/data/<release>/ranking.json

# 2) 常驻消费（systemd 用户单元见 deploy/unirank-wiki-extract.service）
python -m src.production consume --batch runs/227 --adapter http \
  --facts-extractor opencode --profile-extractor opencode \
  --baseline reports/pilot-31-review --status

# 3) 进度 / 健康（读实时队列）/ 按 ID 归并 / 封板 / 回滚
python -m src.production progress --batch runs/227
python -m src.production health   --batch runs/227
python -m src.production merge    --batch runs/227 --baseline reports/pilot-31-review
python -m src.production seal     --batch runs/227
python -m src.production rollback --batch runs/227 --scope queue
```

说明：

- `scan` 无 `--limit` 即原地扩到全量；重复执行是幂等的（同 digest 不重置 backoff/租约/死信）。
  每轮探测开始前清理上一轮过时 pins；名单在 `importer.py` 里按 QID 去重，**重复条目直接丢弃**
  （保留首条，计入 `scan.json` 的 `duplicate_qids`），不会因为名单里重复一行就中断整批扫描。
  每所学校发现完成即入队，扫描中途被打断也保留已发现部分，常驻消费可同步开工。
- `--defer-discovery` 直接按名单去重入队，发现动作推迟到消费时；这种重扫**只插入新 QID**，
  已存在行（含 `done`）的状态、attempts、租约与 digest 一律不动，仅对仍为空的
  `expected_name`/`forced_primary_language`/`reason` 补缺，不会把已完成校重新排队，也不会
  为已确认字段再触发模型。常规扫描仍保留修订变化探测。队列库保持向后兼容（未新增列）。
- 跨进程锁按用途拆开，全部由文件描述符持有（POSIX `fcntl.flock`、Windows `msvcrt.locking`），
  进程退出或崩溃即由内核释放，遗留锁文件**不再**阻塞重启、也没有 `stale_after` 等待；
  `release` 只释放自己持有的锁，抢锁失败者无法删掉同 owner 的活锁：
  - `state/consumer.lock`：**常驻消费者**的互斥锁，`consume` 存活期间一直持有，只有它使用；
  - `state/scan.lock`：扫描互斥，避免两个 `scan` 并发（第二个返回 `{"error":"locked",
    "lock":"scan"}`、退出码 2），扫描结束即释放；
  - `state/cache.lock`：共享 220 缓存锁，**只在真正读写缓存时**持有——逐校 `discover`
    探测（扫描期与消费期共用同一把锁，拿不到就轮询等待，默认最多等 300s）与 `--seed-cache`
    复制各持有一小段，绝不持有到整批或整个服务生命周期。
  因此常驻 `consume` 运行期间仍可增量 `scan`：`--defer-discovery` 只插入新学校、不写缓存，
  可以直接与服务并行；常规逐校探测由 `cache.lock` 串行化，两者不会再互斥整批。
- 发现时把网关 QID 解析到的英语标题绑定为 `expected_name`；名单展示名与标题不一致只记待审
  标注，不据此拒绝；主语言不可用时只取英语并标待审。
- 同一指纹的首次输入快照与 `started_at` 持久化在 `run-meta.json`，重试兼容恢复首次时间，
  输入哈希保持稳定；非法/不确定选择项落盘待审，不污染其他有效条目；中途失败也记录实际新
  调用量并把学校标记 `failed`。
- 被试点的 31 校默认复用 `pilot-31-review` 基线：旧候选/标签只在 proof 中单列引用，不进入
  新封板产物；无 Evidence 绑定的孤立 Observation 不合并。`--include-pilot` 可强制重跑。
- 结构投影只有试点快照具备时标签才可双源；其余学校在 `tag-projection.json` 标记
  `projection_pending`，不伪造 Wikidata 断言。
- `--status` 仅允许 `--adapter http` + 双 opencode 抽取器的真实模式；启用显式本机生产
  transport：固定 `python3 ~/project/unirank-status/metrics.py` 标准输入 + `--verify` 复核，
  失败写入持久 outbox 退避重试，绝不直写状态库。发送互斥且真实写入**每秒最多一次**：事件先
  落 outbox，写锁非阻塞获取，心跳不会被慢发送拖住。
- 一次成功的学校会连发多个 `usage`/`task`/`output`，而每秒只允许一次真实写入，所以除首条外
  都会排队。为此 `consume --status` 生命周期内另起**独立后台 outbox drain**（`OutboxDrain`，
  `--drain-seconds` 默认 1s）：每秒尝试送**最早到期的一条**，与 emit 共用同一把写锁和同一份
  每秒一次的写预算，同样先写后 `--verify`；emit 只尝试**刚发出的那条**（`_pick` 仅由 emit
  调用），不会被积压挤掉。因此突发结束后即使不再产生新事件，积压也会被清空；重启继续发送
  上次未确认的事件；超过 `max_heartbeat_age`（默认 2 个心跳周期）的心跳视为过期、**直接丢弃
  不发送**。停机有界：先停 drain（已交给接收器的那次写允许完成）、再停心跳，join 有超时。
- 常驻 `consume` 启动即发一次心跳，之后每 30 秒由**独立后台线程**再发（`--heartbeat-seconds`
  可调），用**独立只读 sqlite 连接**读实时队列计数，因此单校模型跑几分钟也不会断心跳；
  `finally` 停止线程。心跳 id 带 30 秒时间桶，同桶重复发送是**同一 `at` 的同一事件**（被接收
  器去重），不会出现同桶不同 `at` 造成 `--verify` unconfirmed。
- 每个**真实尝试**恰好一个 `task` 事件，包括发现阶段（`MissingPage`/`AdapterError`）失败；
  稳定标识为 `qid + 本次领取的 updated_at + attempts`，重试是新领取即新事件，同一尝试重复发
  送是同一 id。已完成校复用（`reused`）不发 `task`。
- `output` 只在验证通过后、按每校**业务键 + 内容差分**上报：Observation 用记录 id、候选用
  `qid|field`、标签用 `record_id`，与基线及本校上一轮完整运行对比，只有真正新增发 `added`、
  真正变化发 `updated`，未变不发；修订升级只报增量，不会把全部条目当成 `added`。`merge` 只做
  归并，不再重报 `output`。
- **同修订号版本升级只补缺**：同一 QID、各语言修订与主语言都与本校上一轮已验证完成的运行
  完全一致时，只把缺失的字段名（`FIELD_KEYS` 减去已有有效候选）送进新的画像抽取请求；模型
  返回的越界字段直接丢弃。已有且值有效、原句仍逐字存在于本轮同语言正文、证据可解析的旧候选
  原样保留，证据 ID 重新绑定本轮（同 QID+语言稳定，故内容逐字不变、不会误报 `updated`）；
  无法复核的候选按其字段记为缺失。无缺项时不调用画像模型；主语言或任一修订变化，以及首次
  抽取，仍走完整抽取，`fields=None` 的提示词与缓存键不变。事实与标签照常复用缓存。
  离线回归：`tests/test_profile_supplement.py`。
- usage 只统计本次运行 `src.model.select` 新产生的 `provenance.call_id` 及其 input+output。
- systemd 用户单元：`WorkingDirectory=%h/.local/share/unirank/wiki-extract/thousand-a0e30d/current`，
  `python3 -B -m src.production consume --batch ../live --adapter http --facts-extractor opencode
  --profile-extractor opencode --baseline ../baseline --projection ../baseline/snapshot.json
  --status --limit 1 --idle-seconds 3`；无定时器，常驻可恢复，不再用硬编码 venv，也不设
  `ProtectHome`/`ReadWritePaths` 阻断 OpenCode 与本机接收器。
