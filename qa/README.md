# qa/ — 学校三语简介与信息框独立验收（事项 139 修复版）

接续事项 135/137/138（提交 `922f36d`）：Wikipedia 再验确认 34 单测、12 反例、40 条冲突可复现，但完整候选仍漏报跨语人数漂移、京都日文导语丢英文校名、港中大中文无据新增简体校名。本轮修复。本目录为内部证据，不作为网页发布物；`待核/缺口`、来源片段与修订号只用于验收，不得复制到前台文案。

硬边界遵守：只读复用本地 qa 缓存与 227 live 缓存（后者由只读 SSH GET 取得）；未修改 227 任何文件、未重抓网页、未调用模型；未改 `probe.py`、`result.txt`、`independent/`、`backend/`、`web/`、`public/`、线上、榜单或正式库；未推送。

## 本轮修复（事项 139）

| 失败项 | 修复 | 落点 |
| --- | --- | --- |
| Q221653 zh=39,008、en/ja=999999 漏报 | `_cross_language` 不再因「有冲突」跳过；同字段跨语数值不同一律 `FACT.cross_language_drift` ERROR | `acceptance_tool.py` |
| 三语全 38,493 反误报 zh | 冲突字段（任一语种有冲突即按 key 处理）改为 `FACT.value_consistency` 待核，不判错 | `acceptance_tool.py` |
| 999999 等无据新值漏报 | 新增 `_infobox_numbers`：infobox 数值只用 `numberEvidenceByKey[同字段]` 判定，跨字段数字不得互证 | `acceptance_tool.py` + `baseline.json` |
| 1636 当人数、2023 当建校年 | 新增 `foundingYears` / `statisticalYears` 与 `FACT.field_semantics` ERROR | `acceptance_tool.py` + `baseline.json` |
| 京都 ja 丢英文校名 | `{{Lang-en-short|Kyoto University}}` 纳入语言模板显示提取，现为 `（きょうとだいがく、Kyoto University）` | `build_baseline.py` |
| 港中大 zh 无据新增简体校名 | `{{Chinese|t=…|s=…}}` 脚本转换模板不再作为导语文本注入，现仅保留 `香港中文大學` | `build_baseline.py` |
| 20 份括注逐份检查 | 新增 `parentheticalIssues`（空括号、仅剩分隔符、丢语言标签/英文校名、无据新增），20/20 通过 | `LEAD_EXCERPT_TABLE.md` |

## 交付文件

| 文件 | 用途 |
| --- | --- |
| `acceptance_tool.py` | 离线验收工具（跨语一致性、字段语义、同字段数值证据、冲突待核） |
| `baseline/build_baseline.py` | 基准生成器：导语/括注解析 + 按字段语义证据生成 |
| `baseline/fetch_live_wikitext.py` | 只读 SSH GET 227 live 20 份 wikitext（逐份 sha256 校验） |
| `baseline/baseline.json` / `.jsonl` | 基准（12 校 + 20 份 live + `numberEvidenceByKey` + 冲突） |
| `baseline/BASELINE_NOTES.md` | 人可读逐校基准（含括注检查结果、字段证据、冲突） |
| `baseline/LEAD_EXCERPT_TABLE.md` | 20 份导语对照表：原句、关键括注、修订号、sha256、**括注检查** |
| `baseline/inputs/live_wikitext.jsonl` | 20 份已验证 wikitext 本地副本（sha 全 True） |
| `selftest/probe_rerun.txt` / `self-test.log` / `unittest.log` | probe、自测、单测日志 |
| `selftest/report_all_old.txt` / `report_old_Q13371.txt` | 旧缓存候选批量/单校报告 |
| `tests/test_acceptance_tool.py` | 25 项（保留 12 独立反例与既有回归） |
| `tests/test_real_corpus.py` | 9 项真实语料回归 |
| `tests/test_full_candidate.py` | 10 项完整候选真实语料回归（人数漂移/反误报/字段语义/两份括注） |

## 人数漂移与字段语义逻辑（Utrecht）

- `allowedNumbers`（旧快照）+ `currentRevisionFieldNumbers`（当前 live infobox 字段）用于 descriptionMd 的「无据新增」判定。
- `numberEvidenceByKey` 按字段语义隔离：infobox 的 valueMd 只与该字段证据比对。三语全 `38,493` 时 `students` 有据；`999999` 无据 ERROR。
- 跨语一致性不被冲突抑制：`zh=39,008 / en=ja=999999` 报 `FACT.cross_language_drift` ERROR + 无据 ERROR；`zh=39,008 / en=ja=38,493` 同样报跨语漂移 ERROR（输出必须自洽）。
- `foundingYears`（如 `1636`）不得作为人数证据；`statisticalYears`（如 `2023`）不得作为建校年；两者误用报 `FACT.field_semantics` ERROR。`38,493 (2023)` 合法。
- 冲突仍写入 `snapshotCurrentConflicts`（40 条）并报 `FACT.snapshot_conflict` 待核；冲突字段的 value 一致性为待核，不判错也不自动放行。括注检查另见 `LEAD_EXCERPT_TABLE.md`。

## 验收工具用法

```sh
python -B -X utf8 qa/acceptance_tool.py --profile <候选.json> --qid Q221653
python -B -X utf8 qa/acceptance_tool.py --profile <候选.json> --target-release <目标版本> --json --out report.json
python -B -X utf8 qa/acceptance_tool.py --profiles-dir <目录> --out report.txt
python -B -X utf8 qa/acceptance_tool.py --self-test
python -B -X utf8 -m unittest discover -s qa/tests -p 'test_*.py' -v
```

退出码 0=无 ERROR；1=存在 ERROR（含批量中任一校）；2=用法/IO 错误。状态 `PASS / ERROR / 待核 / 缺口`，findings 带产出片段、原文片段与 `sourceRef`，可回查。

## 自测与 probe 复跑结果

```sh
python -B -X utf8 ../school-profile-134/independent/probe.py
python -B -X utf8 qa/acceptance_tool.py --self-test
python -B -X utf8 -m unittest discover -s qa/tests -p 'test_*.py' -v
```

- probe：`baseline sitelink revisions 9 /36`、`old profiles blocked 12`、`control` 0 ERROR；12 反例全部按预期 ERROR。
- 合成自测：错误夹具 `错误 23`，9 项回归反例全 OK，合规夹具 `错误 0` 且 ja≠en。
- 单测：`Ran 44 tests ... OK`（原 34 + 完整候选 10）。新增测试断言：人数漂移 ERROR / 全 38,493 无 ERROR / 冲突不抑制跨语检查 / 1636 与 2023 字段语义 ERROR / 京都 ja 保留 `Kyoto University` / 港中大 zh 无 `香港中文大学` / 20 份括注检查全通过。
- 旧缓存候选：`--profiles-dir qa/selftest/fixtures` 12 校均阻断，退出码 1。

## 缺口与待核

- 其余 11 校 ja 原文仍标待核/缺口（仅 Q336264 有 ja live 原文，revision 112133968）。
- 旧版 `public/content` 6 校无条目；旧 sitelink 修订号仍为 9/36（与新 live 20 份分列）。
- `selftest/fixtures/old_*.json` 由旧缓存转换，仅证明工具能跑、能报错误与遗漏，不代表真实新产出。
- 尚未对真实新三语产出验收；未做浏览器端切换验证；未推进全量或公开发布。未验证部分不声称通过。

## 复现步骤

```sh
python -B -X utf8 qa/baseline/build_baseline.py
python -B -X utf8 ../school-profile-134/independent/probe.py
python -B -X utf8 qa/acceptance_tool.py --self-test
python -B -X utf8 -m unittest discover -s qa/tests -p 'test_*.py' -v
python -B -X utf8 qa/acceptance_tool.py --profiles-dir qa/selftest/fixtures --out qa/selftest/report_all_old.txt
# 后续真实产出：
python -B -X utf8 qa/acceptance_tool.py --profile <产出.json> --qid <QID> --json --out <报告.json>
```

## 阻塞

无阻塞本交付的内部依赖。后续需补其余 11 校 ja 原文证据；拿到 tom/jack 真实三语后用同一基准与 `--target-release` 复验，再交 Wikipedia 复验。
