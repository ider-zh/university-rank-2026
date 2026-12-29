# qa/ — 学校三语简介与信息框独立验收（事项 152 修复版）

接续事项 135…150（提交 `a743881`）。Wikipedia 复验 73 测/12 反例/12 旧样本通过，另报 16 项变异中 4 项语义漏检。本轮补四类语义漏检，只改 qa/，不抓网页、不调模型、不降标准。本目录为内部证据，不作为网页发布物。

硬边界：只读复用 backend profile/evidence 与本地 qa 缓存（内存副本仅供测试）；未修改 backend/前端/生产/线上/榜单/正式库，未推送。

## 本轮修复（四类语义变异）

| 变异 | 修复 | 检查 |
| --- | --- | --- |
| ETH budget 把 2.051 billion 与 666 million 连同括注整组互换 | 按金额角色有序比对（总额 vs 外部资金），集合相等不再放行 | `FACT.money_role_mismatch` ERROR |
| 哥廷根 faculty 3,941 科研人员与 515 教授对调 | 按人员角色（academic/professor）绑定人数并对照 state 字段证据 | `FACT.role_number_mismatch` ERROR |
| 哥廷根 excluding professors → including professors | 包含/排除限定词与证据比对 | `FACT.inclusion_mismatch` ERROR |
| 北大 after 1949 → after 1948 / 1987 | 时间锚点年份按基准 `eraAnchors` 校验，不豁免任意年份 | `FACT.era_anchor_mismatch` ERROR |

合法同值/同义改写仍 0 ERROR：ETH 换成 `CHF 2.051 billion` 等写法、哥廷根 `without professors`、北大 `since 1949`。

## 复现与修复结果

`qa/MUTATION_REGRESSION.md`（由 `qa/selftest/mutation_regression.py` 生成）：

- ETH budget 互换：原始 0 ERROR → 变异后 `FACT.money_role_mismatch`；同值改写 0 ERROR。
- 哥廷根人数对调：原始 0 ERROR → 变异后两条 `FACT.role_number_mismatch`。
- 哥廷根 including：变异后 `FACT.inclusion_mismatch`；`without professors` 改写 0 ERROR。
- 北大 after 1948 / 1987：变异后 `FACT.era_anchor_mismatch`；`since 1949` 改写 0 ERROR。

## 交付文件

| 文件 | 用途 |
| --- | --- |
| `MUTATION_REGRESSION.md` | 四类变异复现/修复结果（含合法改写对照） |
| `selftest/mutation_regression.py` | 内存副本变异复现脚本（可复跑） |
| `acceptance_tool.py` | 工具（金额角色有序、人员角色、包含排除、时间锚点） |
| `baseline/build_baseline.py` / `baseline.json` | 增加 `fieldRoleEvidence` / `eraAnchors`、德文千分位归一 |
| `tests/test_real_three.py` | 真实语料回归（四类变异 + 合法改写） |
| `REAL_THREE_ATTRIBUTION.md`、`selftest/attribute_real_three.py` | 归因表与生成脚本（保留） |
| `tests/test_acceptance_tool.py`、`test_real_corpus.py`、`test_full_candidate.py` | 保留（12 反例、原单测） |
| `selftest/probe_rerun.txt` / `self-test.log` / `unittest.log` | probe、自测、单测日志 |

## 验收工具用法

为原始档案回归设置绝对目录 `UNIRANK_QA_ROOT`。其下按版本 `catalog-20260913T072051Z` 放置只读的 `public/school-profiles/v1/<版本>/<QID>.json` 与 `evidence/<版本>/<QID>.json`。九校编号见 `tests/test_real_three.py`。另在验收检出预置 `qa/baseline/baseline.json`。校验学校、版本和证据对应的公开文件 SHA-256，缺件直接失败。公开仓库不保存证据。

只有获授权重新准备历史输入时，才运行 `baseline/fetch_*_wikitext.py`。显式指定 `UNIRANK_QA_SSH_HOST`。远端绝对目录 `UNIRANK_QA_LIVE_CACHE` 下包含 `cache/wikipedia/`，`UNIRANK_QA_STATE_CACHE` 直接指向按语言分目录的缓存。普通离线验收无需 SSH。

```sh
python -B -X utf8 qa/acceptance_tool.py --profile <候选.json> --qid Q152838 \
  --evidence-dir "$UNIRANK_QA_ROOT/evidence/catalog-20260913T072051Z"
python -B -X utf8 qa/acceptance_tool.py --profiles-dir <目录> --out report.txt --evidence-dir <目录>
python -B -X utf8 qa/acceptance_tool.py --self-test
python -B -X utf8 -m unittest discover -s qa/tests -p 'test_*.py' -v
```

退出码 0=无 ERROR；1=存在 ERROR；2=用法/IO 错误。

## 自测与 probe 复跑结果

以下为历史记录。独立 probe 为原验收工具，仓库内复验只含现行脚本。

```sh
python -B -X utf8 qa/acceptance_tool.py --self-test
python -B -X utf8 -m unittest discover -s qa/tests -p 'test_*.py' -v
python -B -X utf8 qa/selftest/mutation_regression.py
```

- probe：`control` 0 ERROR，12 反例全部按预期 ERROR，旧样本 12 校仍阻断。
- 合成自测：错误夹具 `错误 23`、9 项回归全 OK、合规夹具 `错误 0`。
- 单测：`Ran 77 tests ... OK`（原 73 + 四类变异 4 项，均含合法改写对照）。
- 9 校正常样本 0 ERROR；待核 34、缺口 4 保留。

## 缺口与待核

- 其余 11 校 ja 原文缺口；旧 sitelink 修订号 9/36（与新 live 20 份、state 20 份分列）。
- ETH 历史年份缺口单列为待核；未改 backend 产物，交 Wikipedia 判定。
- 未做浏览器端切换验证；未推进全量或公开发布。未验证部分不声称通过。

## 复现步骤

```sh
python -B -X utf8 qa/acceptance_tool.py --self-test
python -B -X utf8 -m unittest discover -s qa/tests -p 'test_*.py' -v
python -B -X utf8 qa/selftest/mutation_regression.py
python -B -X utf8 qa/acceptance_tool.py --profile <产出.json> --qid <QID> --evidence-dir <evidence目录> --json --out <报告.json>
```

## 阻塞

无阻塞本交付的内部依赖。待 Wikipedia 复验四类语义变异修复，并补其余 11 校 ja 原文证据后继续。
