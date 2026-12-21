# qa/ — 学校三语简介与信息框独立验收（事项 147 修正版）

接续事项 135/137/138/139/142（提交 `62ec0f1`）。Wikipedia 独立复验指出事项 142 哥大归因错误：此前误用旧修订（undergrad 9,761 / postgrad 26,888）否定当前修订（9,164 / 26,009）。本轮改为只读复用 227 state 缓存的权威修订核验，三校全部归因。本目录为内部证据，不作为网页发布物；`待核/缺口`、来源片段与修订号只用于验收，不得复制到前台文案。

硬边界：只读复用 backend profile/evidence 与本地 qa 缓存（live 20 份 + state 20 份，均由只读 SSH GET 取得）；未修改 backend/前端/生产/线上/榜单/正式库，未重抓网页、未调用模型、未推送。

## 事项 147 核验结论

- 只读 SSH 核验 227 `school-profile-134/state/cache/wikipedia/en/4f2fd5e3…json`：qid=Q49088、rev=1392619960、sha=7de0c1dd…、`sha_ok=True`，与 evidence.source 的修订/SHA/QID 完全一致；Infobox 明列 `students 35,173 (fall 2024)`、`undergrad 9,164 (fall 2024)`、`postgrad 26,009 (fall 2024)`。
- 因此哥大 3 条由实错改判**误报**；未改写哥大人数本身（backend 产物只读）。
- 原始 ERROR 55 项全部为误报（已修正）；**实错 0 项**。三校待核 **12+15+7=34**、缺口 **1+2+1=4**，如实保留不降级。
- 9 校复核：当前工具 + evidence 下 ERROR 36 项（handoff 记 37，为本轮修正后重新计数），逐项归因见归因表。

## 修正与新增反例

| 项 | 修正 | 检查 |
| --- | --- | --- |
| 修订绑定 | evidence.source 的 QID/修订/SHA 与 state 缓存绑定；field_evidence 引文 revision_id 须与 source 一致 | `STRUCT.evidence_binding` ERROR |
| 权威字段证据 | 20 份 state wikitext 只读入 `stateFieldEvidence`，按字段 key 精确授权；旧 live 修订仅作 provenance | `numberEvidenceByKey` |
| 人数互换 | undergrad/postgrad 数值对调时，同字段证据未命中 → ERROR | `FACT.no_unsupported_addition` |
| 错年/学期 | 产出年份与当前修订字段证据年份无交集 → ERROR | `FACT.year_mismatch` |
| 无据数值 | 仅同字段证据互证；全文数字、引用编号不放行 | `FACT.no_unsupported_addition` |

## 交付文件

| 文件 | 用途 |
| --- | --- |
| `REAL_THREE_ATTRIBUTION.md` | 真实三校 + 9 校逐项归因表（55 项 + 36 项 + 依据） |
| `selftest/attribute_real_three.py` | 归因生成脚本（对比 `5ac8f12` 工具与 `62ec0f1` 基准） |
| `baseline/fetch_state_wikitext.py` | 只读 SSH GET 227 state 20 份 wikitext（sha 校验） |
| `baseline/inputs/state_wikitext.jsonl` | 20 份权威修订 wikitext 本地副本（sha 全 True） |
| `baseline/build_baseline.py` / `baseline.json` | 合并 state 修订绑定、字段证据、冲突 |
| `acceptance_tool.py` | 工具（修订绑定、字段证据、错年、量级归一） |
| `tests/test_real_three.py` | 真实三校回归（含 4 项新反例） |
| `tests/test_acceptance_tool.py`、`test_real_corpus.py`、`test_full_candidate.py` | 保留（12 反例、原 44 单测） |
| `selftest/probe_rerun.txt` / `self-test.log` / `unittest.log` | probe、自测、单测日志 |

## 验收工具用法

```sh
python -B -X utf8 qa/acceptance_tool.py --profile <候选.json> --qid Q49088 \
  --evidence-dir ../school-profile-134/backend/evidence/catalog-20260913T072051Z
python -B -X utf8 qa/acceptance_tool.py --profiles-dir <目录> --out report.txt --evidence-dir <目录>
python -B -X utf8 qa/acceptance_tool.py --self-test
python -B -X utf8 -m unittest discover -s qa/tests -p 'test_*.py' -v
```

`--evidence-dir` 只读：按 `<QID>.json` 合并可定位字段证据并校验修订绑定。退出码 0=无 ERROR；1=存在 ERROR；2=用法/IO 错误。

## 自测与 probe 复跑结果

```sh
python -B -X utf8 ../school-profile-134/independent/probe.py
python -B -X utf8 qa/acceptance_tool.py --self-test
python -B -X utf8 -m unittest discover -s qa/tests -p 'test_*.py' -v
python -B -X utf8 qa/selftest/attribute_real_three.py
```

- probe：`control` 0 ERROR，12 反例全部按预期 ERROR，旧样本 12 校仍阻断。
- 合成自测：错误夹具 `错误 23`、9 项回归全 OK、合规夹具 `错误 0`。
- 单测：`Ran 59 tests ... OK`（原 54 + 真实三校 5 项新反例/统计）。新增断言含修订错配、人数对调、错年、无据数值、待核 34/缺口 4。
- 真实三校：清华/哥大/京都均 0 ERROR；待核 34、缺口 4 全部保留。

## 缺口与待核

- 其余 11 校 ja 原文缺口；旧 sitelink 修订号 9/36（与新 live 20 份、state 20 份分列）。
- 9 校复核中 36 项 ERROR 的逐项归因见表；未改 backend 产物，交 Wikipedia 判定。
- 未做浏览器端切换验证；未推进全量或公开发布。未验证部分不声称通过。

## 复现步骤

```sh
python -B -X utf8 qa/baseline/fetch_state_wikitext.py
python -B -X utf8 qa/baseline/build_baseline.py
python -B -X utf8 ../school-profile-134/independent/probe.py
python -B -X utf8 qa/acceptance_tool.py --self-test
python -B -X utf8 -m unittest discover -s qa/tests -p 'test_*.py' -v
python -B -X utf8 qa/selftest/attribute_real_three.py
python -B -X utf8 qa/acceptance_tool.py --profile <产出.json> --qid <QID> --evidence-dir <evidence目录> --json --out <报告.json>
```

## 阻塞

无阻塞本交付的内部依赖。待 Wikipedia 复验 9 校 36 项 ERROR 归因，并补其余 11 校 ja 原文证据后继续。
