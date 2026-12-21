# qa/ — 学校三语简介与信息框独立验收（事项 149 修复版）

接续事项 135/137/138/139/142/147/148（提交 `86382ad`）。Wikipedia 复验仍未过：整语种来源成对删除漏报、九校误报归因需按生成修订纠正。本轮修复，只改 qa/，不抓网页、不调模型、不降标准。本目录为内部证据，不作为网页发布物；`待核/缺口`、来源片段与修订号只用于验收，不得复制到前台文案。

硬边界：只读复用 backend profile/evidence 与本地 qa 缓存（live 20 份 + state 20 份）；未修改 backend/前端/生产/线上/榜单/正式库，未推送。

## 本轮修复

| 复验项 | 修复 | 检查 |
| --- | --- | --- |
| 清华 evidence 同时删 `revisions.en`+`sha256.en`（或 zh 两项）报 0 ERROR | 对照基准「预期来源集合」：state 绑定含某语种修订/SHA，evidence 却整语种缺失 → ERROR | `STRUCT.evidence_binding` ERROR |
| 合法单语（如哥大仅 en）不得误伤 | 仅要求基准实际声明的语种；删未声明语种不复报错 | 同上 |
| ETH 13,000 雇员、两处校址、四家研究机构、日文复合亿万金额被判错 | 按生成修订的 `stateLeadNumbers`/`numeric_format_variants` 与量级归一（`20億5,100万` = `2.051e9`、Mio.=million）判定同值 | 误报消除 |
| 哈佛 `2,000万册` = `20 million volumes` 被判错 | 中文大单位与英文 million 归一（含逗号分组） | 误报消除 |
| 哥廷根 2023 员工数 vs 2021 教师数、3,941 不含教授 | 按字段语义分 staff/faculty、按年份与证据判，不全文放行 | 保留 `year_mismatch` 待判 |
| 北大「1949 年后」→「1949 年」 | 实质偏差，保留 ERROR（不修掉实错） | `FACT.no_unsupported_addition` ERROR |

字段语义规则延续：1636 建校年不作人数、2023 统计年不当建校年、不把全文数字或引用编号放行。

## 37 → 15 差额核对（按生成修订逐项纠正）

| QID | 62ec0f1 | 当前 | 变化 |
| --- | --- | --- | --- |
| Q11942 | 19 | 2 | -17 |
| Q13371 | 4 | 2 | -2 |
| Q49088 | 3 | 0 | -3 |
| Q152838 | 5 | 5 | 0 |
| Q16952 | 3 | 3 | 0 |
| 其余 4 校 | 3 | 3 | 0 |
| **合计** | **37** | **15** | **-22** |

- 哥大减 3：rev=1392619960 的 state 缓存证明 `35,173 / 9,164 / 26,009 (fall 2024)` 有据。
- ETH 19→2：13,000 雇员、两处校址、四家研究机构、日文复合亿万金额均按生成修订判为有据；剩 2 条关键括注（建校年/英文名）待判。
- 哈佛 4→2：`2,000万册` = `20 million volumes` 同值误报消除；剩 2 条 `新学院/New College` 锚点待判。
- 哥廷根 5→5：三语 faculty 由 `no_unsupported_addition` 改为 `year_mismatch`（13.058 为 2023-12-01 含医学不含助理雇员数，与英文 2021 教师数分属不同字段/年份），条数不变。
- 北大 3→3：「1949 年后」被精确化为「1949 年」属实质偏差，保留 ERROR。
- 逐项归因见 `qa/REAL_THREE_ATTRIBUTION.md` 的差额核对与 9 校复核段。

## 交付文件

| 文件 | 用途 |
| --- | --- |
| `REAL_THREE_ATTRIBUTION.md` | 三校 + 9 校归因表（含 37→15 差额与逐项纠正） |
| `selftest/attribute_real_three.py` | 归因生成脚本（对比 `5ac8f12`/`62ec0f1` 与当前） |
| `acceptance_tool.py` | 工具（整语种来源绑定、量级归一、主体语义、既有规则） |
| `baseline/build_baseline.py` / `baseline.json` | 增加 `stateLeadNumbers`、英文/德文数词归一 |
| `tests/test_real_three.py` | 真实语料回归（整语种删除、单语不误伤、ETH/哈佛/北大） |
| `tests/test_acceptance_tool.py`、`test_real_corpus.py`、`test_full_candidate.py` | 保留（12 反例、原 44 单测） |
| `selftest/probe_rerun.txt` / `self-test.log` / `unittest.log` | probe、自测、单测日志 |

## 验收工具用法

```sh
python -B -X utf8 qa/acceptance_tool.py --profile <候选.json> --qid Q16955 \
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
- 单测：`Ran 68 tests ... OK`（原 64 + 整语种删除 2 + 单语不误伤 1 + 同值/北大 2）。
- 真实三校：清华/哥大/京都均 0 ERROR；待核 34、缺口 4 保留；9 校 ERROR 15。

## 缺口与待核

- 其余 11 校 ja 原文缺口；旧 sitelink 修订号 9/36（与新 live 20 份、state 20 份分列）。
- 9 校 15 项 ERROR 的逐项归因见表；未改 backend 产物，交 Wikipedia 判定。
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

无阻塞本交付的内部依赖。待 Wikipedia 复验 9 校 15 项 ERROR 归因，并补其余 11 校 ja 原文证据后继续。
