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
# 单元/契约测试（26 项）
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
