# UniRank 227 Wikipedia 正文抽取 · 数据契约补齐稿

- 契约版本：`1.0.0-draft.3-item101`（本地补齐稿，非冻结正式版）
- 基线：事项 79 `UniDataPipeline-Contract-v1-draft1.zip` / `README.md` 的 `1.0.0-draft.1 · 2026-12-18`
- 适用范围：227 侧「按 QID 与 sitelink 定位英文及学校主语言 Wikipedia 条目 → 经 220 HTTP CONNECT 代理取正文 → 227 请求层缓存/限速/回放 → 227 本地模型仅做抽取 → 候选事实与校验报告」
- 边界：本稿不修改事项 79 的 `university.schema.json`、`valid.jsonl`、`invalid.jsonl`、`policy-cases.jsonl`、`metrics.csv`；原本解包在 `contract-v1-draft1/` 仅供只读核对。

## 0 更正记录（相对 draft.2）

- **废弃**：draft.2 中「抓取 Wikidata 文本、将 Wikidata 标签文本作为证据/抽取输入」的做法全部作废，不继续投入；此前夹具中的 wikidata 标签证据标为 deprecated。
- Wikidata 仅用于 QID → sitelink 的必要条目映射，以及主语言选择所需的结构化声明（不下载正文文本）。
- 正文抓取目标仅为英文与学校主语言的 Wikipedia 条目正文（wikitext 或可追溯到修订 ID 的正文）。
- 220 不解密隧道、不缓存正文；内容缓存放在 227 请求层，按（语言、条目、修订 oldid）键控。

## 1 版本与兼容性

1. 业务记录（`records.jsonl` 每行）严格遵循事项 79 封闭字段集合与 `schema_version = 1.0.0-draft.1`，只允许：`Evidence`、`Identity`、`Name`、`Observation`、`Review`。不追加自定义字段。
2. run 元数据、语言选择依据、缓存/限速统计、校验汇总、错误明细分别放 `manifest.json`、`selection/<qid>.json`、`validation-report.json`、`errors.jsonl`，使用本稿版本。
3. 任何字段增改、单位变化、主语言策略变化或传输/缓存口径变化必须提升版本并隔离迁移。
4. Wikipedia 来源的 `Review.verdict` 一律 `hold`：抽取者不得批准自己的高风险变更；需授权复核。

## 2 输入 schema（`schemas/input.schema.json`）

- `items[].qid`：必填，`^Q[1-9][0-9]*$`。
- `forced_primary_language` 可选，须同时给 `reason`，且 sitelink 中存在才生效。
- `wikipedia.body_format`：仅允许 `wikitext`；`cache.key` 固定 `["language","title","oldid"]`；`transport.proxy_source = env`，`rate_limit` 为保守默认值。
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

## 6 标签增量（独立开关 `--tags`）

标签字典与判定见 `schemas/tag-*.json` 与 `src/tags.py`。稳定 ID：`label:ivy_league:v1`、`label:project_985:v1`、`label:project_211:v1`。Wikidata 通道只读已核实结构化声明（P463→Q49113；P1416→Q2502602/Q1970502），不抓正文，有效期 `verified:false`。Wikipedia 通道记录原句/主体/语言/修订号。985/211 独立判定。仅提及、否定、校区隶属、别校比较不推为成员。合成夹具与真实证据分开统计，重跑逐字段一致。

每条案例用**两个语义不混用的轴**描述，字段名从 draft.2 的 `outcome` / `evidence_status` 更名为 `decision` / `evidence_state`（取值集合不变，判定结果一字不改）：

- `decision`（结论轴）：`supported` / `unknown` / `conflict`。`unknown` 表示「结论未成立」，绝非「已证实不成立」。
- `evidence_state`（证据轴）：`single_source` / `dual_source` / `review` / `unknown`。`unknown` 表示「无证据」。

判定规则不变：直接证据单源采信 `single_source`；两源一致 `dual_source`；缺失 `unknown`；冲突或主体歧义 `review`。

### 6.1 与验收集 `expected` 的对应（机器可读，见产物 `tag-report.json` 的 `vocabulary` 段）

| 本分支 `decision` | 验收集 `expected` | 判定规则 | 说明 |
| --- | --- | --- | --- |
| `supported` | `supported` | 至少一路直接证据采信 | 规则性成立 |
| `unknown` | `not_supported` | 无直接证据 / 仅否定 / 仅歧义且无对向声明 | `not_supported` 表示规则性**未成立**，**不得**读作已证实不成立；缺失/否定/歧义均不证反例 |
| `conflict` | `review` | 两路证据冲突或主体歧义 | 进入人工复核 |

注：验收集 `expected` 还含 `unknown`（仅提及、完全无证据的合成例），本分支同样输出 `decision=unknown`；即本分支 `decision=unknown` 覆盖验收集 `not_supported` 与 `unknown` 两类。

### 6.2 两轴交叉取值组合表（当前规则实际产生）

| `decision` | `evidence_state` | 含义 |
| --- | --- | --- |
| `supported` | `single_source` | 单路直接证据（Wikidata 声明或 Wikipedia 正例其一） |
| `supported` | `dual_source` | Wikidata 与 Wikipedia 两路一致 |
| `unknown` | `unknown` | 结论未成立且无证据 |
| `conflict` | `review` | Wikidata 声明与 Wikipedia 否定/歧义冲突 |

其余 8 种 `decision × evidence_state` 组合（如 `supported×review`、`conflict×single_source`、`unknown×single_source`）当前判定规则不产生。`unknown` 一词在两轴上各自是合法取值，但语义分属不同键，不得跨轴混用。

### 6.3 联调分支词表与接口兼容层

227 联调分支 `jack/wiki-gate-integration`（提交 `018269352cbc9ce4c0ff6521094d061fcc4ef8cd`，契约 `1.0.0-draft.4-item101`）的标签记录使用旧词表，本分支在 `afd83f7` 已将其改为无歧义新名。读取外部标签记录时，`src/tag_normalize.py` 同时接受两套词表与两种 period 形态，统一输出到本分支规范轴（机器可读映射见 `src/tags.py` 的 `VOCABULARY`，并镜像于 `tag-report.json` 的 `vocabulary` 段与 `schemas/tag-output.schema.json`）：

| 本分支规范名 | 联调旧名 | 取值（不变） | 语义 |
| --- | --- | --- | --- |
| `decision` | `outcome` | `supported` / `unknown` / `conflict` | 结论轴 |
| `evidence_state` | `evidence_status` | `single_source` / `dual_source` / `review` / `unknown` | 证据轴 |
| 统计键 `decisions` / `evidence_states` | `outcomes` / `statuses` | 同名计数 | report 内 `real`/`fixture` 的分布统计 |

period 两种形态：

| 形态 | 字段 | 出现位置 |
| --- | --- | --- |
| `period` 对象 | `{start, end, verified}` | 联调 live `tag-records.jsonl`、本分支 `aggregate()` 的记录级 |
| 扁平字段 | `period_from` / `period_to` / `period_verified` | `judge()`/`decide()` 的案例级 |

正规化器把 `period` 对象展开为 `period_from`/`period_to`/`period_verified`，两轴字段改写为规范名，其余字段（`qid`、`label`、`stable_id`、`relation_type`、`wikidata_evidence`、`wikipedia_evidence`、`record_id` 等）原样保留。快照字段差异见 6.4。

### 6.4 快照字段与发布口径（20261026）

联调分支 live 记录的 Wikidata 通道来自 229 已审计投影快照 `20261026`（`snapshot_verified=true`），`lastrevid`/`target_lastrevid`/`claim_id`/`property`/`object`/`qualifiers`/`rank` 均已对齐；本分支历史规则集仍用 `20261207-incomplete`（`snapshot_verified=false`）。二者分属不同来源：`20261026` 的 `publication_allowed=false`，仅供内部核验，不进入发布；`20261207` 当时 `scan_complete=false`，未读取其批次。`period_verified=false`（无 P580/P582），`20261026` 与 Wikipedia 修订时间不同，`dual_source` 只表示关系吻合，不证明同一日期状态。
