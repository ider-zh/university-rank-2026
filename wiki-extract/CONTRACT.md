# UniRank 227 Wikipedia 正文抽取 · 数据契约补齐稿

独立标签报告使用 `f74df60` 的 `schemas/tag-output.schema.json`（`1.0.0-draft.3-item101`），事实清单沿用 draft.4。新记录使用 `decision`、`evidence_state` 和 `period.{start,end,verified}`，报告中的 `period_verified` 对未经核验的时期为 false。词表新增 `period_forms` 和 `integration_vocabulary`，后者描述 0182693 历史接口。原 `afd83f7` 报告保持原样。

- 契约版本：`1.0.0-draft.4-item101`（本地补齐稿，非冻结正式版）
- 基线：事项 79 `UniDataPipeline-Contract-v1-draft1.zip` / `README.md` 的 `1.0.0-draft.1 · 2026-12-18`
- 适用范围：227 侧「按 QID 与 sitelink 定位英文及学校主语言 Wikipedia 条目 → 经 220 HTTP 内容网关取正文 → 227 请求层缓存/限速/回放 → 227 本地模型仅做抽取 → 候选事实与校验报告」
- 边界：本稿不修改事项 79 的 `university.schema.json`、`valid.jsonl`、`invalid.jsonl`、`policy-cases.jsonl`、`metrics.csv`；原本解包在 `contract-v1-draft1/` 仅供只读核对。

## 0 更正记录（相对 draft.2）

- **废弃**：draft.2 中「抓取 Wikidata 文本、将 Wikidata 标签文本作为证据/抽取输入」的做法全部作废，不继续投入；此前夹具中的 wikidata 标签证据标为 deprecated。
- Wikidata 网关仅用于 QID → sitelink 映射。标签独立读取 229 已审计快照中的结构化声明，禁止下载 Wikidata 正文文本。
- 正文抓取目标仅为英文与学校主语言的 Wikipedia 条目正文（wikitext 或可追溯到修订 ID 的正文）。
- 事项 100 落地为 220 内容网关。220 持久缓存并按域限速，227 另按（语言、条目、修订 oldid）缓存。draft.4 兼容 draft.3 的夹具输入，真实运行使用新目录。
- draft.4 真实输入为每项增加 `revisions` 正整数映射，要求英文和主语言各一项（同语去重），并校验 `expected_name`、`forced_primary_language` 和 `reason`。抓取时刻来自网关 fetched_at 转 UTC Z，timestamp 单列为修订时间。
- 真实 Evidence 保留每页记录，另为每个 Observation 绑定事实原句记录。两者共享正文哈希与修订号。标签用独立 JSONL 和原句偏移，附声明 ID、rank、qualifiers 及实体 lastrevid。

## 1 版本与兼容性

1. 业务记录（`records.jsonl` 每行）严格遵循事项 79 封闭字段集合与 `schema_version = 1.0.0-draft.1`，只允许：`Evidence`、`Identity`、`Name`、`Observation`、`Review`。不追加自定义字段。
2. run 元数据、语言选择依据、缓存/限速统计、校验汇总、错误明细分别放 `manifest.json`、`selection/<qid>.json`、`validation-report.json`、`errors.jsonl`，使用本稿版本。
3. 任何字段增改、单位变化、主语言策略变化或传输/缓存口径变化必须提升版本并隔离迁移。
4. Wikipedia 来源的 `Review.verdict` 一律 `hold`：抽取者不得批准自己的高风险变更；需授权复核。

## 2 输入 schema（`schemas/input.schema.json`）

- `items[].qid`：必填，`^Q[1-9][0-9]*$`。
- 夹具的 `forced_primary_language` 可选，真实模式必填，须同时给 `reason`，且 sitelink 中存在才生效。
- `wikipedia.body_format`：仅允许 `wikitext`；`wikipedia.cache_key` 固定 `["language","title","oldid"]`；网关固定为事项 100 指定的内网地址，`rate_limit` 为保守默认值。
- 输入不得含任何代理凭据、API key、token；凭据只在 220 侧/本地环境变量。

## 3 输出 schema（`schemas/output.schema.json`）

- `Evidence`：每条 Wikipedia 正文一条，`origin = wiki`，必含 `language`、`page_id`、`revision_id`；`uri` 必须带 `oldid=<revision_id>`；`sha256` 为正文 UTF-8 字节哈希；`captured_at` 为 UTC；`excerpt` 为原文片段。Wikidata 不产生 Evidence。
- `Observation`：比较键 `entity_id + metric + definition_version + scope + dimensions + period`；`value=null` 必填 `missing_reason`；`method=reported`；`evidence_ids` 至少一条指向正文 Evidence。
- `manifest.json`：新增 `wikipedia_body_binding`、`cache_hits`、`cache_misses`、`rate_limit_events`、`replay_consistent`；`model` 固定 `newapi/qwen4-35b-a3b`，`cloud_fallback=false`。
- `selection/<qid>.json`：`en_sitelink`、`primary_language`、`reason`、`evidence`、`redirects`、`deduped`、`status`。
- `validation-report.json`：新增/cache 命中、限速事件、回放一致性计数与 `idempotent`。

## 4 错误 schema（`schemas/error.schema.json`）

保留 `MISSING_EN_SITELINK`、`NO_PRIMARY_SITELINK`、`MISSING_PAGE`、`REDIRECT_UNRESOLVED`、`QID_MISMATCH`、`DUPLICATE_SITELINK`、`AMBIGUOUS_PRIMARY_LANGUAGE`、`CONFLICTING_VALUES`、`MISSING_EXCERPT`、`MISSING_PERIOD`、`CHECKPOINT_SKIPPED`、`ADAPTER_ERROR`、`UNTRUSTED_CONTENT_IGNORED`；新增 `RATE_LIMITED`（429 退避后仍失败）、`CACHE_MISS`、`WIKIDATA_MAPPING_ONLY`（拒绝把 Wikidata 文本当正文）。错误只允许隔离/暂停，禁止用 0 或估计值补缺；冲突候选各自保留。

## 5 验收规则

1. **结构**：`records.jsonl` 每行通过事项 79 Schema；新增文件通过本稿 Schema；哈希与 manifest 一致。
2. **正文绑定**：Wikipedia Evidence 必含语言/页面/修订号，`uri` 绑定 oldid，`sha256` 可从缓存原始 wikitext 复算；`captured_at` 为抓取时间而非统计期。
3. **缓存**：键为（语言、条目、oldid）；缓存命中跳过回源；离线 `replay` 不访问网络且逐字段与首次一致。
4. **限速**：单队列、保守默认间隔；遇 429 按 `Retry-After` 退避，禁止并发重试；限速事件写入报告。
5. **证据**：每条事实至少一条正文 Evidence 且含原文 `excerpt`；网页内指令性文本仅作数据记录，不执行；每项事实有年份/范围，缺失标 unknown，冲突隔离。
6. **语言**：必须解析英文 sitelink；主语言选择可追溯到结构化声明或显式策略；英语同语不重复生成两条主记录。
7. **模型**：仅抽取环节调用 227 本地 OpenCode 的 `newapi/qwen4-35b-a3b`，禁云端回退；夹具模式不触发网络模型。
8. **发布**：候选与报告不写 ranking/manifest/release 指针，不改 sourceRank/sourceScore，不进入发布目录。

## 6 标签增量（独立开关 `tags --enabled --live-run`）

标签字典与判定见 `schemas/tag-*.json` 与 `src/tags.py`、`src/live_tags.py`。稳定 ID：`label:ivy_league:v1`、`label:project_985:v1`、`label:project_211:v1`。Wikidata 通道只读已核实结构化声明（P463→Q49113；P1416→Q2502602/Q1970502），不抓正文，有效期 `verified:false`。Wikipedia 通道记录原句/主体/语言/修订号。判定：直接证据单源采信并标注 `single_source`；两源一致 `dual_source`；缺失 `unknown`；冲突或主体歧义 `review`。985/211 独立判定。仅提及、否定、校区隶属、别校比较不推为成员。合成夹具与真实证据分开统计，重跑逐字段一致。

## 7 扩展画像字段与 227 持久队列（draft.5 续作）

基础业务记录封闭字段集合不变（`Evidence/Identity/Name/Observation/Review`，`schema_version=1.0.0-draft.1`）。扩展画像候选写入隔离的 `candidates/` 分区，遵循 `schemas/profile.schema.json`；队列消息遵循 `schemas/queue.schema.json`。

- **字段**：`history.founded`、`history.description`、`nature.type`、`nature.affiliation`、`campus.list`、`faculty.list`、`research_institute.list`、`budget.amount`、`endowment.amount`、`alumni.list`、`alliance.list`。
- **逐字段溯源**：每条候选保留 `revision_id`、`excerpt`、`subject`、`year`、`scope`、`currency`、`evidence_ids`、`source_languages`；不可确认值为 `null`，`evidence_state/review_state` 记 `unknown`/`to_review`，不构造估计值。
- **队列**：SQLite 持久化，按 QID 排重；状态 `pending/leased/done/failed/dead`；租约到期回收；指数退避封顶；超限死信；跨进程断点续跑；单校失败隔离。
- **跳过与补缺**：按修订号 + 抽取版本比较摘要，未变化且已完成不入队；版本升级只补缺，保留已确认候选。
- **批次追溯**：`proof.json` 记录记录/候选摘要哈希、基础与画像校验结果、基线 diff、队列计数、分区与 `release_writes=0`；候选与发布隔离，不重算已密封试点。
- **状态事件**：复用 wiki v1 契约 `heartbeat/task/usage/output`，身份为摘要哈希，按 `(module,kind,id)` 去重；事件不含 QID/标题/原句/正文。
- **运行边界**：真实模式仅钉住 227 本机 `newapi/qwen4-35b-a3b`，`cloud_fallback=false`；消费周期由 Orca 调用驱动，服务不自设定时器；离线回放只读缓存。
