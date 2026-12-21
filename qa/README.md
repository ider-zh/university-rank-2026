# qa/ — 学校三语简介与信息框独立验收（事项 148 修复版）

接续事项 135/137/138/139/142/147（提交 `4ef5d09`）。Wikipedia 复验仍未通过：描述文本内 undergrad/postgrad 互换漏报、source.qid/sha256/revisions 缺失漏报。本轮修复，只改 qa/，不抓网页、不调模型、不降标准。本目录为内部证据，不作为网页发布物；`待核/缺口`、来源片段与修订号只用于验收，不得复制到前台文案。

硬边界：只读复用 backend profile/evidence 与本地 qa 缓存（live 20 份 + state 20 份）；未修改 backend/前端/生产/线上/榜单/正式库，未推送。

## 本轮修复

| 复验漏报 | 修复 | 检查 |
| --- | --- | --- |
| 英文 descriptionMd 交换 9,164/26,009 报 0 ERROR | 正文按主体标签绑定数值：`本科生/学部生/undergraduate` ↔ undergraduates，`研究生/大学院生/postgraduate` ↔ postgraduates；数值与当前修订字段语义不符即 ERROR。数字集不变也拦。 | `FACT.field_semantics` ERROR |
| 中文、日文同类互换 | 同上（CJK 标签取「标签后数字」，英文取「数字前标签」；排除 `undergraduate faculties` 等非人数搭配） | `FACT.field_semantics` ERROR |
| 删 source.qid / sha256 / revisions 各报 0 ERROR | 给定 evidence 时 source.qid、revisions、sha256 必填；revisions 与 sha256 语种必须配套；缺失/错配一律 ERROR 而非待核 | `STRUCT.evidence_binding` ERROR |
| 缺对应语言字段 | revisions 有而 sha256 无（或反之）判 ERROR；仅要求契约实际声明的语种，不误伤合规样本 | `STRUCT.evidence_binding` ERROR |

字段语义规则延续：1636 建校年不作人数、2023 统计年不当建校年、不把全文数字或引用编号放行；互换/错配不因两数都在 evidence 出现而放行。

## 37 → 36 差额核对（Wikipedia 口径）

| QID | 62ec0f1 | 当前 | 变化 |
| --- | --- | --- | --- |
| Q49088 | 3 | 0 | -3 |
| Q11942 | 19 | 21 | +2 |
| 其余 7 校 | 15 | 15 | 0 |
| **合计** | **37** | **36** | **-1** |

- 哥大减 3：rev=1392619960 的 state 缓存证明 `35,173 / 9,164 / 26,009 (fall 2024)` 有据。
- Q11942 19→21：日文原 `['13000','23000']` 并为仅 `13000`（德文「约 23,000 学生 / 超过 13,000 雇员」按主体语义与限定词核对），中英文各新增 `13000` 一条，净 +2。
- Q152838：三语 faculty 由 `no_unsupported_addition` 改为 `year_mismatch`（13.058 雇员数，2023-12-01，含医学不含助理），条数不变。
- 逐项差额与 9 校 36 条归因见 `qa/REAL_THREE_ATTRIBUTION.md` 的「37 → 36 差额核对」段。

## 交付文件

| 文件 | 用途 |
| --- | --- |
| `REAL_THREE_ATTRIBUTION.md` | 三校 + 9 校归因表（含 37→36 差额、Q11942/Q152838 变化） |
| `selftest/attribute_real_three.py` | 归因生成脚本（对比 `5ac8f12`/`62ec0f1` 与当前） |
| `acceptance_tool.py` | 工具（正文主体语义、source 字段完整性、既有规则） |
| `tests/test_real_three.py` | 真实三校回归（新增正文互换三语 + source 缺失四类反例） |
| `tests/test_acceptance_tool.py`、`test_real_corpus.py`、`test_full_candidate.py` | 保留（12 反例、原 44 单测） |
| `baseline/*`、`selftest/probe_rerun.txt` / `self-test.log` / `unittest.log` | 基准与日志 |

## 验收工具用法

```sh
python -B -X utf8 qa/acceptance_tool.py --profile <候选.json> --qid Q49088 \
  --evidence-dir ../school-profile-134/backend/evidence/catalog-20260913T072051Z
python -B -X utf8 qa/acceptance_tool.py --profiles-dir <目录> --out report.txt --evidence-dir <目录>
python -B -X utf8 qa/acceptance_tool.py --self-test
python -B -X utf8 -m unittest discover -s qa/tests -p 'test_*.py' -v
```

退出码 0=无 ERROR；1=存在 ERROR；2=用法/IO 错误。

## 自测与 probe 复跑结果

```sh
python -B -X utf8 ../school-profile-134/independent/probe.py
python -B -X utf8 qa/acceptance_tool.py --self-test
python -B -X utf8 -m unittest discover -s qa/tests -p 'test_*.py' -v
python -B -X utf8 qa/selftest/attribute_real_three.py
```

- probe：`control` 0 ERROR，12 反例全部按预期 ERROR，旧样本 12 校仍阻断。
- 合成自测：错误夹具 `错误 23`、9 项回归全 OK、合规夹具 `错误 0`。
- 单测：`Ran 64 tests ... OK`（原 59 + 互换三语 3 + source 缺失 4，部分合并）。
- 真实三校：清华/哥大/京都均 0 ERROR；待核 34、缺口 4 保留；9 校 ERROR 36。

## 缺口与待核

- 其余 11 校 ja 原文缺口；旧 sitelink 修订号 9/36（与新 live 20 份、state 20 份分列）。
- 9 校 36 项 ERROR 的逐项归因见表；未改 backend 产物，交 Wikipedia 判定。
- 未做浏览器端切换验证；未推进全量或公开发布。未验证部分不声称通过。

## 复现步骤

```sh
python -B -X utf8 ../school-profile-134/independent/probe.py
python -B -X utf8 qa/acceptance_tool.py --self-test
python -B -X utf8 -m unittest discover -s qa/tests -p 'test_*.py' -v
python -B -X utf8 qa/selftest/attribute_real_three.py
python -B -X utf8 qa/acceptance_tool.py --profile <产出.json> --qid <QID> --evidence-dir <evidence目录> --json --out <报告.json>
```

## 阻塞

无阻塞本交付的内部依赖。待 Wikipedia 复验 9 校 36 项 ERROR 归因，并补其余 11 校 ja 原文证据后继续。
