# item 101 标签字段命名统一与机器比对映射 · 交付对照表

分支 `jack/unirank-wiki-extract`（基线提交 `1ab5fd9`）。仅做命名、映射与产物重生成，未 push、未改榜单、未改判定语义、未动 `jack/wiki-gate-integration`。

## 1 字段对照表（我方字段 ↔ 验收集 expected ↔ 判定规则）

| 我方字段（新） | 旧字段（不再产出） | 取值（不变） | 验收集 `expected` | 判定规则 |
| --- | --- | --- | --- | --- |
| `decision` | `outcome` | `supported` | `supported` | 至少一路直接证据采信，规则性成立 |
| `decision` | `outcome` | `unknown` | `not_supported` | 结论未成立（无直接证据 / 仅否定 / 仅歧义且无对向声明）；`not_supported` 表示规则性**未成立**，**不得**读作已证实不成立 |
| `decision` | `outcome` | `unknown` | `unknown` | 仅提及 / 完全无证据的合成例，验收集也标 `unknown` |
| `decision` | `outcome` | `conflict` | `review` | 两路证据冲突或主体歧义，进入人工复核 |
| `evidence_state` | `evidence_status` | `single_source` | （无独立列） | 仅一路直接证据 |
| `evidence_state` | `evidence_status` | `dual_source` | （无独立列） | Wikidata 与 Wikipedia 两路一致 |
| `evidence_state` | `evidence_status` | `review` | `review`（验收集以 review 表达冲突） | 证据冲突 / 主体歧义 |
| `evidence_state` | `evidence_status` | `unknown` | （无独立列） | 无证据（缺失），不推断 |

## 2 两轴交叉取值组合表（当前规则实际产生）

| `decision` | `evidence_state` | 含义 |
| --- | --- | --- |
| `supported` | `single_source` | 单路直接证据（Wikidata 声明或 Wikipedia 正例其一） |
| `supported` | `dual_source` | Wikidata 与 Wikipedia 两路一致 |
| `unknown` | `unknown` | 结论未成立且无证据 |
| `conflict` | `review` | Wikidata 声明与 Wikipedia 否定/歧义冲突，进入复核 |

其余 8 种 `decision × evidence_state` 组合（`supported×review`、`supported×unknown`、`unknown×single_source`、`unknown×dual_source`、`unknown×review`、`conflict×single_source`、`conflict×dual_source`、`conflict×unknown`）当前判定规则不产生。`unknown` 一词在两轴上各自合法但语义不同、分属不同键，不得跨轴混用。

## 3 新产物哈希（sha256）

| 文件 | sha256 |
| --- | --- |
| `out/tags/tag-records.jsonl` | `8e08675fc33b8292fd3954be7fc250c8ab742d1a1c7d8277819e0f651b6a73b9` |
| `out/tags/tag-report.json` | `adbcb8f0ed7b61b5ef6af28f62cf8873c245fc3dac87d36c51fa9ecff80463e2` |
| `out/tags/tag-query.json` | `2c0c832474ce922d7246f93e7c5a81924197578fc3c7a54cb1dc262170f7f17a` |
| `schemas/tag-output.schema.json` | `b262073dabdbc67147df93bc80df0ef55fc25e6199cc247032018b7c367a1d3b` |
| `src/tags.py` | `2447f487adea9f2933d725e1056c12b3e3eb366c90db671893f953cc4c577580` |

`reports/artifacts.sha256` 已同步更新。

## 4 测试

`python -m unittest discover -s tests -p 'test_*.py'`：**24 项全部通过**（原 19 + 新增 5 项映射/两轴不混淆断言）。

## 5 声明

- 未 push。
- 未改榜单与 ranking / manifest / release 指针。
- 未改判定语义：哈佛 ivy 与北大 985/211 仍 `supported`；MIT 与清华仍 `unknown`；冲突仍 `review`；985/211 独立判定；真实 5 例与合成 10 例仍分开统计。
- 真实 3 条正例 Wikipedia 侧 quote/revision_id 仍为 `null`；快照 `20261207-incomplete` 未绑定（`snapshot_verified=false`、有效期 `verified=false`），保持为缺口，未写成双源通过。
