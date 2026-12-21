# qa/ — 学校三语简介与信息框独立验收（事项 142 归因版）

接续事项 135/137/138/139（提交 `5ac8f12`）。Wikipedia 独立复验通过，真实三校 profile 已到 backend。本轮对照真实 profile 与 evidence 做误报归因，仅修工具误判、保留实错。本目录为内部证据，不作为网页发布物；`待核/缺口`、来源片段与修订号只用于验收，不得复制到前台文案。

硬边界：只读复用 backend 三份 profile/evidence、本地 qa 20 份 live wikitext 与独立 probe 缓存；未修改 backend/前端/生产/线上/榜单/正式库，未重抓网页、未调用模型、未推送。

## 完整归因结论

`qa/REAL_THREE_ATTRIBUTION.md`（由 `qa/selftest/attribute_real_three.py` 生成，可复跑）：

- 原始 ERROR 55 项：**误报 52 项（已修正）**、**实错 3 项（保留 ERROR）**；待核 6、缺口 4 均保留不降级。
- 清华 Q16955：原始 12 ERROR → 0 ERROR；`12月` = `December`、`310.7亿` = `31.07 billion`、`580.68万册` = `5.8068 million volumes`、`1911年4月29日` = `April 29, 1911` 均为同值跨语表达。
- 哥大 Q49088：原始 20 ERROR → 3 ERROR；`179亿美元` = `17.9 billion`（1.79e10）、`King's College` 为 `国王学院` 的英文原名（evidence aliases 引文），均非漂移/错译；残留 3 项为实错。
- 京都 Q336264：原始 23 ERROR → 0 ERROR；`7.49 million` = `749万册`、`three main campuses` = `3`、`Kansai Big Six` = `6`、`former Imperial Universities` 大小写与沿革表述差异均归因。

**实错（未改 backend，交 Wikipedia 判定）**：哥大三语 descriptionMd 写本科生 `9,164`、研究生 `26,009`，但 evidence `field_evidence.students` 仅 `35,173 (fall 2024)`，227 live en infobox 为 `undergrad=9,761 / postgrad=26,888`。`9,164+26,009=35,173` 属自行拆分，无字段证据，工具保留 `FACT.no_unsupported_addition` ERROR。

## 误报修正（仅修工具判定）

| 误报 | 修正 | 依据 |
| --- | --- | --- |
| 同值跨语表达误判漂移/无据 | 金额量级归一：179亿/17.9 billion、310.7亿/31.07 billion；中文大单位与 million/billion 归一；月份词与英文数词归一 | evidence `numeric_format_variants` 与 `field_evidence` 引文 + 修订号 |
| `founded` 与 `established` 不同名 | `FIELD_ALIASES` 同义映射；`aliases`/`formerNames`、`alliance`/`affiliations`、`campusSize`/`campus` 同理 | 字段语义一致 |
| 旧快照数值当唯一基准 | `--evidence-dir` 只读合并 evidence 的 claim/field 引文、numeric variants、conflicts 为可定位证据；仅同字段证据互证，不放行全文数字 | evidence revision_id 可回查 |
| `国王学院`/`Imperial Universities` 锚点 | `TOKEN_ALIASES` 接受英文原名与大小写/沿革等价形式 | evidence aliases 引文 |
| 字段细分误判 | 子集 + 相关字段证据判定：students 可含 undergrad/postgrad 细分，但额外数值必须有相关字段证据 | live infobox 字段 |
| `***` 三星号 | 前端/后端已在消毒阶段展平为 `**…**`；当前 profile 无 `***`，本轮无此项 finding | backend 复验报告 |

## 交付文件

| 文件 | 用途 |
| --- | --- |
| `acceptance_tool.py` | 工具（evidence overlay、量级/月份归一、字段别名、同字段证据） |
| `REAL_THREE_ATTRIBUTION.md` | **真实三校逐项归因表**（55 项，实错/待核/误报 + 依据） |
| `selftest/attribute_real_three.py` | 归因生成脚本（对比提交 `5ac8f12` 的原判定，可复跑） |
| `tests/test_real_three.py` | 10 项真实三校回归（含实错保留与不削弱断言） |
| `baseline/*`、`tests/test_acceptance_tool.py`、`test_real_corpus.py`、`test_full_candidate.py` | 全部保留（12 反例、44 单测、20 份原文对照） |
| `selftest/probe_rerun.txt` / `self-test.log` / `unittest.log` | probe、自测、单测日志 |

## 验收工具用法

```sh
python -B -X utf8 qa/acceptance_tool.py --profile <候选.json> --qid Q16955 \
  --evidence-dir ../school-profile-134/backend/evidence/catalog-20260913T072051Z
python -B -X utf8 qa/acceptance_tool.py --profiles-dir <目录> --out report.txt --evidence-dir <目录>
python -B -X utf8 qa/acceptance_tool.py --self-test
python -B -X utf8 -m unittest discover -s qa/tests -p 'test_*.py' -v
```

`--evidence-dir` 只读：按 `<QID>.json` 合并可定位字段证据，不写回、不调模型。退出码 0=无 ERROR；1=存在 ERROR；2=用法/IO 错误。

## 自测与 probe 复跑结果

```sh
python -B -X utf8 ../school-profile-134/independent/probe.py
python -B -X utf8 qa/acceptance_tool.py --self-test
python -B -X utf8 -m unittest discover -s qa/tests -p 'test_*.py' -v
python -B -X utf8 qa/selftest/attribute_real_three.py
```

- probe：`control` 0 ERROR，12 反例全部按预期 ERROR，旧样本 12 校仍阻断。
- 合成自测：错误夹具 `错误 23`、9 项回归全 OK、合规夹具 `错误 0`。
- 单测：`Ran 54 tests ... OK`（原 44 + 真实三校 10）。新增断言含实错保留、量级/月份等价、founded 别名、不削弱（999999 与跨语漂移仍 ERROR）。
- 真实三校：归因后清华/京都 0 ERROR，哥大 3 ERROR（实错）；冲突仍待核、缺口仍保留。

## 缺口与待核

- 哥大 `9,164/26,009` 实错未改 backend，需后端据 evidence/live 字段修正后复验。
- 其余 11 校 ja 原文缺口；旧 sitelink 修订号仍 9/36（与新 live 20 份分列）。
- 未做浏览器端切换验证；未推进全量或公开发布。未验证部分不声称通过。

## 复现步骤

```sh
python -B -X utf8 qa/baseline/build_baseline.py
python -B -X utf8 ../school-profile-134/independent/probe.py
python -B -X utf8 qa/acceptance_tool.py --self-test
python -B -X utf8 -m unittest discover -s qa/tests -p 'test_*.py' -v
python -B -X utf8 qa/selftest/attribute_real_three.py
python -B -X utf8 qa/acceptance_tool.py --profile <产出.json> --qid <QID> --evidence-dir <evidence目录> --json --out <报告.json>
```

## 阻塞

无阻塞本交付的内部依赖。待 Wikipedia 复验哥大 3 项实错，并补其余 11 校 ja 原文证据后继续。
