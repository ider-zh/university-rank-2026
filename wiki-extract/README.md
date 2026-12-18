# UniRank 227 Wikipedia 正文抽取（item 101）

本目录是 worker 新建的独立工作区产物，不覆盖原契约 ZIP 或仓库文件；不 push、不部署、不改榜单与发布指针。

## 契约与版本

- `CONTRACT.md`：`1.0.0-draft.3-item101`，基于事项 79 `1.0.0-draft.1`。
- `contract-v1-draft1/`：事项 79 ZIP 的只读解包副本。
- `schemas/`：input / output / error / tag-input / tag-output / tag-error。
- 更正：draft.2 中「Wikidata 文本抓取/证据/验收」已废弃；Wikidata 仅做 QID→sitelink 映射，正文只取 Wikipedia wikitext。

## 复现命令（在本目录执行）

```sh
# 单元/契约测试（19 项）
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

## 结果摘要

- `out/main`：47 行业务记录，13 条 Observation，全部带年份与原文证据；5 类错误各自隔离（缺页、QID 不符、重复 sitelink、冲突值、不可信文本）。
- 英语同语：Q13371 主语言 = en，`deduped` 含 en，不重复生成英文主记录。
- 其他主语言：Q172713 主语言 = de，依据 P37 结构化声明。
- 中英文：Q16955 主语言 = zh。
- 缺页：Q999999 记 `MISSING_PAGE`，不构造 0 或估计值。
- 幂等：两次 main 运行 `records.jsonl`、`errors.jsonl` 与所有 `selection/*.json` 逐字节一致。
- 回放：`out/replay` 只读缓存，47 行与首次一致，`replay_consistent=true`。
- 断点续跑：20 → 47 → 47 行，重复执行不重复回源。
- 缓存：同一目录第二次运行 10 次命中、0 次回源，记录逐字节一致。
- 标签：15 例（真实 5 / 合成 10）分开统计；3 条最小实跑 supported（哈佛 ivy、北大 985/211），MIT 未检出记 unknown，清华 429 记 unknown，冲突进 review；重跑逐字段一致。

## 标签字段命名与迁移（item 101 增量）

标签产物的两个轴字段名已统一为语义无歧义的名字，取值集合与判定结果一字不改：

| 旧字段 | 新字段 | 取值（不变） | 语义 |
| --- | --- | --- | --- |
| `outcome` | `decision` | `supported` / `unknown` / `conflict` | 结论轴：规则性是否成立 |
| `evidence_status` | `evidence_state` | `single_source` / `dual_source` / `review` / `unknown` | 证据轴：证据强弱 |

- **旧名不再产出**：`tag-records.jsonl`、`tag-report.json`、`tag-query.json` 现在只写 `decision` / `evidence_state`，不再写 `outcome` / `evidence_status`；消费方请直接改读新名。
- **两轴的 `unknown` 语义不同**：`decision=unknown` 是「结论未成立」（绝非已证实不成立）；`evidence_state=unknown` 是「无证据」。二者分属不同键，不得跨轴混用。
- **与验收集对齐**：`decision` 与 `validation-examples.jsonl` 的 `expected` 对应关系、两轴交叉组合表，机器可读地写在 `tag-report.json` 的 `vocabulary` 段与 `CONTRACT.md` 第 6 节。
- **接口兼容层**：`src/tag_normalize.py` 读取外部标签记录时同时接受两套词表（本分支 `decision`/`evidence_state` 与联调分支 `outcome`/`evidence_status`）与两种 period 形态（`period` 对象 vs 扁平 `period_from`/`period_to`/`period_verified`），统一输出到本分支规范轴；联调词表见 `VOCABULARY` 的 `period_forms`/`integration_vocabulary` 段。五例 live 记录在 `out/tags/live-cases.jsonl`（`python -m src.cli live-cases --out out/tags/live-cases.jsonl`），与 15 例样例分开统计。

## 220 适配器与配置

- `Http220Adapter` 经 220 HTTP CONNECT 代理；仅允许 `*.wikipedia.org` 与 `www.wikidata.org`。
- 配置项（仅环境变量）：`UNIRANK_220_BASE_URL`、`HTTPS_PROXY`、`UNIRANK_220_UA`、`UNIRANK_220_MIN_INTERVAL`、`UNIRANK_220_ALLOW_ONE_RETRY`。凭据只读本地环境变量，不写消息/事项/代码/日志。
- 缓存：`cache/wikipedia/<lang>/<sha256(language|title|oldid)>.json`，含 wikitext、内容哈希、抓取时间、修订号；`_index.json` 记录请求标题到修订号，支持重定向与离线回放。
- 429：单队列、`Retry-After` 退避、最多一次重试，禁止并发重试。

## 缺口（未伪装为成功）

1. 220 的具体 host/port/协议与认证方式待 220 侧确认；夹具模式已实现同形接口，live 适配器未实跑。
2. 227 本地模型已核实 `newapi/qwen4-35b-a3b` 配置与 CLI，但非交互实调仅返回 `step_start`、未返回文本；抽取仍用确定性夹具适配器，未宣称完成真实正文抽取。
3. 229 `20261207` 快照 `scan_complete=false`、`publication_allowed=false`，标签声明的 claim id 未与快照对齐，有效期 `verified:false`。
4. Wikipedia 侧原句/主体/修订号对 5 条真实标签样例仍待回填（验收集标注 pending/blocked_429）。
5. 标签验收集 15 条中合成 10 条为夹具，不与真实证据混算；NEG-IVY-MIT-01 只能记 unknown，不能当反例。
