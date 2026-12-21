# qa/ — 学校三语简介与信息框独立验收（事项 138 修复版）

接续事项 135/137（提交 `8f96132`）：Wikipedia 再验确认 25 单测、12 独立反例、12 校旧样本阻断、20 份原文身份与哈希均通过，但原文基准未过。本轮修正导语摘录与数值证据判定。本目录为内部证据，不作为网页发布物；`待核/缺口`、来源片段与修订号只用于验收，不得复制到前台文案。

硬边界遵守：只读复用本地 qa 缓存与 227 live 缓存（前者由只读 SSH GET 取得）；未修改 227 任何文件、未重抓网页、未调用模型；未改 `probe.py`、`result.txt`、`independent/`、`backend/`、`web/`、`public/`、线上、榜单或正式库；未推送。

## 本轮修复（事项 138）

| 失败项 | 修复 | 落点 |
| --- | --- | --- |
| 6 份 leadExcerpt 从 Infobox/句子中段开始 | `lead_excerpt` 改为括号平衡扫描：逐条剥离前导模板（含 `{{Infobox…}}`），保留含主语的名称模板（`nihongo`/`lang`/`native name` 等），再取正文引导段首句；自闭合 `<ref name="x"/>` 先剥离，避免吞掉模板括号；去掉 `Datei/File` 图片链接与嵌套图注残留 | `baseline/build_baseline.py`，20 份全检 |
| Utrecht 38,493 被误报「无据」 | 区分「当前修订字段证据」与「旧快照」；`_numbers` 允许集合并入 `currentRevisionFieldNumbers`（仅 live infobox 字段数值，不放行全文/引用编号）；冲突另报待核 | `acceptance_tool.py` + `baseline.json` |
| 需要真实语料回归 | 新增 `tests/test_real_corpus.py`（真实缓存，非合成夹具），覆盖 6 份点名 + 另查出 1 份（Q152838 de）+ 全部 20 份结构 + Utrecht 数值 | 34 项单测 |

另查出并修复第七处同类问题：Q152838 de 原以 `mini|Siegel…` 图片模板残留开头；Q11942 de 原以 `{{Infobox Hochschule…}}` 开头。现 20 份全部从含主语的完整首句开始。

## 交付文件

| 文件 | 用途 |
| --- | --- |
| `acceptance_tool.py` | 离线验收工具（含 `currentRevisionFieldNumbers`、冲突待核、批量隔离） |
| `baseline/build_baseline.py` | 基准生成器：括号平衡导语解析 + 字段证据/冲突生成 |
| `baseline/fetch_live_wikitext.py` | 只读 SSH GET 227 live 20 份 wikitext（逐份 sha256 校验） |
| `baseline/baseline.json` / `.jsonl` | 机器可读基准（12 校 + 20 份 live 对照 + 字段证据 + 冲突） |
| `baseline/BASELINE_NOTES.md` | 人可读逐校基准（含 live 原句、括注、字段对照、冲突） |
| `baseline/LEAD_EXCERPT_TABLE.md` | **20 份导语对照表**：原句、关键括注、修订号、sha256 逐条 |
| `baseline/inputs/live_wikitext.jsonl` | 20 份已验证 wikitext 本地副本（sha 全 True） |
| `selftest/probe_rerun.txt` | probe.py 复跑结果 |
| `selftest/self-test.log` / `unittest.log` | 自测与单测日志 |
| `selftest/report_all_old.txt` / `report_old_Q13371.txt` | 旧缓存候选批量/单校报告 |
| `tests/test_acceptance_tool.py` | 25 项（12 独立反例 + 13 其他） |
| `tests/test_real_corpus.py` | 9 项真实语料回归（非合成夹具） |

## 导语对照表（20 份逐条）

见 `baseline/LEAD_EXCERPT_TABLE.md`：每行含 QID、语言、revision_id、body_sha256、导语完整首句（含主语）、关键括注。修复后被点名的 6 份现为：

- Q49088 en：`Columbia University in the City of New York, commonly referred to as Columbia University, is a private Ivy League research university …`
- Q11942 de：`Die Eidgenössische Technische Hochschule Zürich, kurz ETH Zürich (…), ist eine Hochschule …`
- Q221653 nl：`De Universiteit Utrecht (UU) is een Nederlandse universiteit in de stad Utrecht …`
- Q336264 en：`Kyoto University, or KyotoU, is a national research university in Kyoto, Japan.`
- Q16952 zh：`北京大学，简称北大，是位于中华人民共和国北京市海淀区燕园街道的公立大学。`
- Q15570 en：`The Chinese University of Hong Kong (CUHK) is a public research university in Sha Tin …`

另修复 Q152838 de：`Die Georg-August-Universität (Georgia Augusta) in Göttingen wurde 1732/1734 …`。括注如 `(PKU)`、`(CUHK)`、`(UU)`、`(Georgia Augusta)`、`（燕园）` 均保留。

## 数值证据逻辑（Utrecht）

- `allowedNumbers`：旧快照（overviews / content / catalog profile）数值。
- `currentRevisionFieldNumbers`：当前修订（227 live infobox 字段）数值，逐字段去 `<ref>`、模板、URL 后提取；不是全文数字白名单。
- `_numbers` 用两者并集判定「无据新增」：`38,493` 在 Q221653 en `students` 的 live 字段证据中存在，报 PASS；`999999` 不存在，仍报 ERROR。
- 旧快照与当前修订数值冲突写入 `snapshotCurrentConflicts`（本基准 40 条），Checker 报 `FACT.snapshot_conflict` 待核，不判错也不自动放行；对应字段不再重复报 `FACT.value_consistency` / `FACT.cross_language_drift` ERROR。例：Q221653 `students` 旧 `39,008` → live `38,493`。

## 验收工具用法

```sh
python -B -X utf8 qa/acceptance_tool.py --profile <候选.json> --qid Q221653
python -B -X utf8 qa/acceptance_tool.py --profile <候选.json> --target-release <目标版本> --json --out report.json
python -B -X utf8 qa/acceptance_tool.py --profiles-dir <目录> --out report.txt
python -B -X utf8 qa/acceptance_tool.py --self-test
python -B -X utf8 -m unittest discover -s qa/tests -p 'test_*.py' -v
```

退出码 0=无 ERROR；1=存在 ERROR（含批量中任一校）；2=用法/IO 错误。状态 `PASS / ERROR / 待核 / 缺口`，findings 带产出片段、原文片段与 `sourceRef`（sourcePath / sourceField / sourceSnapshot），可回查。

## 自测与 probe 复跑结果

```sh
python -B -X utf8 ../school-profile-134/independent/probe.py
python -B -X utf8 qa/acceptance_tool.py --self-test
python -B -X utf8 -m unittest discover -s qa/tests -p 'test_*.py' -v
```

- probe：`baseline sitelink revisions 9 /36`、`old profiles blocked 12`、`control` 0 ERROR；12 反例全部按预期 ERROR（5 项漏报与 2 项崩溃的修复未回退）。完整输出 `selftest/probe_rerun.txt`。
- 合成自测：错误夹具 `错误 20`，9 项回归反例全 OK，合规夹具 `错误 0` 且 ja≠en。
- 单测：`Ran 34 tests ... OK`（原 25 + 真实语料 9）。真实语料测试断言 20 份导语均含主语、从缓存原文可回查、6+1 份点名原句、关键括注保留；Utrecht `38,493` 不报无据、`999999` 仍报无据、冲突为待核。
- 旧缓存候选：`--profiles-dir qa/selftest/fixtures` 12 校均阻断，退出码 1（报告已更新）。

## 缺口与待核

- 其余 11 校 ja 原文仍标待核/缺口（仅 Q336264 有 ja live 原文，revision 112133968）。
- 旧版 `public/content` 6 校无条目；旧 sitelink 修订号仍为 9/36（与新 live 20 份分列）。
- `selftest/fixtures/old_*.json` 由旧缓存转换，仅证明工具能跑、能报错误与遗漏，不代表真实新产出。
- 尚未对真实新三语产出验收；未做浏览器端切换验证；未推进全量或公开发布。未验证部分不声称通过。

## 复现步骤

```sh
python -B -X utf8 qa/baseline/build_baseline.py          # 离线重建基准（含 20 份导语表）
python -B -X utf8 ../school-profile-134/independent/probe.py
python -B -X utf8 qa/acceptance_tool.py --self-test
python -B -X utf8 -m unittest discover -s qa/tests -p 'test_*.py' -v
python -B -X utf8 qa/acceptance_tool.py --profiles-dir qa/selftest/fixtures --out qa/selftest/report_all_old.txt
# 后续真实产出：
python -B -X utf8 qa/acceptance_tool.py --profile <产出.json> --qid <QID> --json --out <报告.json>
```

## 阻塞

无阻塞本交付的内部依赖。后续需补其余 11 校 ja 原文证据；拿到 tom/jack 真实三语后用同一基准与 `--target-release` 复验，再交 Wikipedia 复验。
