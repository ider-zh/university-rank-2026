# qa/ — 学校三语简介与信息框独立验收（事项 150 修复版）

接续事项 135/137/138/139/142/147/148/149（提交 `71710a9`）。Wikipedia 复验仍未过：金额分项篡改漏报、半角撇号数字互换漏报、北大 review5 误判、哥廷根「一千万」错误归一。本轮以最新 review5 修订稿为准，只改 qa/，不抓网页、不调模型、不降标准。本目录为内部证据，不作为网页发布物。

硬边界：只读复用 backend profile/evidence 与本地 qa 缓存（live 20 份 + state 20 份）；未修改 backend/前端/生产/线上/榜单/正式库，未推送。

## 本轮修复

| 复验项 | 修复 | 检查 |
| --- | --- | --- |
| ETH budget 666→999、日文 5,100→5,200 / 6,600→7,600 无新 ERROR | 去除「任意子集相等即放行」枚举；按金额角色分别归一，复合单位只在同一金额内合并，双写必须一致 | `FACT.no_unsupported_addition` / `cross_language_drift` ERROR |
| 中文雇员 13,000→23,000（半角撇号 `13'000`）须拦截 | 半角/全角撇号与千分位归一；学生/雇员主体数值绑定，同一数值不得同时用于两者 | `FACT.subject_number_collision` ERROR |
| 北大 review5 三语已还原「1949 年后 / after 1949 / 1949 年以後」 | era 锚点（年后/年後/年以後/after/年代/世纪）放行；精确化「1949 年」仍为实错，由回归测试覆盖正反例 | 误报消除 |
| 哥廷根「一千万」误读为 10010000 | 修正中文数位解析（一千万=10000000=10 million）；2023 员工 13,058、3,941 不含教授、515 教授按字段语义与证据放行 | 误报消除 |
| 牛津学院制、新加坡医学校/七世、哈佛英文无 New College | 按当前原文更新锚点词（学院制/医学校）；历史年份缺口移入 `reviewTokens` 待核，不混进 ERROR | 误报消除 |

字段语义规则延续：1636 建校年不作人数、2023 统计年不当建校年、不把全文数字或引用编号放行。

## 逐项纠正与差额（以 review5 为准）

`qa/REAL_THREE_ATTRIBUTION.md` 按 review5 实际字段证据逐项记录（含修订号与可定位片段）：

- 9 校 ERROR 在 review5 下为 0；62ec0f1 的 38 条逐项归因为 review5 后同值/语义放行，非降标准。
- ETH 金额篡改、雇员数值互换均新增 ERROR；正常样本 0 ERROR。
- 北大「1949 年后」与「1949 年」正反例分别由回归测试锁定。
- 待核 34、缺口 4 保留；ETH 历史年份缺口单列为待核。

## 交付文件

| 文件 | 用途 |
| --- | --- |
| `REAL_THREE_ATTRIBUTION.md` | 三校 + 9 校逐项归因（review5 差额与依据） |
| `selftest/attribute_real_three.py` | 归因生成脚本（对比 `5ac8f12`/`62ec0f1` 与当前） |
| `acceptance_tool.py` | 工具（金额角色归一、主体碰撞、era 锚点、中文数位、reviewTokens） |
| `baseline/build_baseline.py` / `baseline.json` | 修正中文数位、德文数词、德文教职字段别名、reviewTokens |
| `tests/test_real_three.py` | 真实语料回归（金额篡改/半角撇号/北大正反例/哥廷根/牛津/新加坡/哈佛） |
| `tests/test_acceptance_tool.py`、`test_real_corpus.py`、`test_full_candidate.py` | 保留（12 反例、原 44 单测） |
| `selftest/probe_rerun.txt` / `self-test.log` / `unittest.log` | probe、自测、单测日志 |

## 验收工具用法

```sh
python -B -X utf8 qa/acceptance_tool.py --profile <候选.json> --qid Q11942 \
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
- 单测：`Ran 73 tests ... OK`（原 69 + 金额篡改 1 + 半角撇号 1 + 哥廷根 1 + 牛津/新加坡/哈佛 1）。
- 真实三校与 9 校（review5）：正常样本 0 ERROR；待核 34、缺口 4 保留。

## 缺口与待核

- 其余 11 校 ja 原文缺口；旧 sitelink 修订号 9/36（与新 live 20 份、state 20 份分列）。
- ETH 历史年份缺口单列为待核；未改 backend 产物，交 Wikipedia 判定。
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

无阻塞本交付的内部依赖。待 Wikipedia 复验 review5 归因，并补其余 11 校 ja 原文证据后继续。
