# qa/ — 学校三语简介与信息框独立验收（事项 137 修复版）

接续事项 135（提交 `a661cc9`），针对 Wikipedia 二次验收未通过项修复。本目录为内部证据，不作为网页发布物；`待核/缺口`、`旧版丢失`、来源片段与修订号只用于验收，不得复制到前台文案。

硬边界遵守：只读本工作树缓存与 227 live 缓存（只读 SSH GET）；未修改 227 任何文件、未重抓网页、未调用模型；未改 `probe.py`、`result.txt`、`independent/`、`backend/`、`web/`、`public/`、线上、榜单或正式库；未推送。

## 本轮修复（对照 result.txt）

| 失败项 | 修复 | 现检查 |
| --- | --- | --- |
| `bad_markup` 漏报 | infobox `valueMd`/`label` 也做 Markdown 检查 | `MARKDOWN.infobox_value` ERROR |
| `empty_label` 漏报 | label 非空校验 | `STRUCT.label_nonempty` ERROR |
| `duplicate_key` 漏报 | 同一 locale 内重复 key 校验 + snake_case | `STRUCT.duplicate_key` / `STRUCT.key_snake_case` ERROR |
| `evidence_leak` 漏报 | 根字段仅限四字段，内部/非契约字段泄露 | `STRUCT.internal_field_leak` ERROR |
| `currency` 漏报 | 跨语币种/单位扫描所有 infobox 字段 | `FACT.currency_drift` / `FACT.unit_drift` ERROR |
| `missing_zh` 崩溃 | key_order / cross_language 取首项改为 `next(iter(...))` | 报 ERROR 不崩溃 |
| `null_row` 崩溃 | infobox 非对象项先判类型再取字段 | `STRUCT.infobox_item` ERROR 不崩溃 |
| `version` 仅待核 | release 错配判 ERROR；新增 `--target-release` | `STRUCT.release` ERROR 阻断 |
| 合规夹具 ja 复制 en | 合成夹具 ja 改真实日文；新增 ja≠en 检查 | `FACT.ja_not_copied` |

批量模式新增单校隔离：任一校异常记录 ERROR 后继续处理其余学校，最终有 ERROR 时退出码 1，不中断。

## 交付文件

| 文件 | 用途 |
| --- | --- |
| `acceptance_tool.py` | 离线可复用验收工具（单校/批量/JSON/自测/目标版本） |
| `baseline/build_baseline.py` | 基准生成器：从缓存离线重建（含 live wikitext 解析） |
| `baseline/fetch_live_wikitext.py` | 只读 SSH GET 227 live 20 份 wikitext（逐份 sha256 校验） |
| `baseline/baseline.json` | 完整机器可读基准（12 校 + 20 份 live 对照 + 来源哈希） |
| `baseline/baseline.jsonl` | 每校一行 |
| `baseline/BASELINE_NOTES.md` | 人可读逐校基准（含 live 原文片段、关键括注、字段对照） |
| `baseline/inputs/live_wikitext.jsonl` | 20 份已验证 wikitext 本地副本（sha 全 True） |
| `baseline/inputs/wikipedia-snapshot-20261026.json` | 旧 sitelink/修订号快照副本 |
| `selftest/make_old_profile.py` | 旧缓存 → school-profile-v1 候选（仅自测输入） |
| `selftest/fixtures/old_Q*.json` | 12 个旧版候选（真实缓存数据，非新产出） |
| `selftest/probe_rerun.txt` | probe.py 复跑结果（本轮生成） |
| `selftest/self-test.log` / `unittest.log` | 自测与单测日志 |
| `selftest/report_all_old.txt` / `report_old_Q13371.txt` | 批量/单校验收报告 |
| `tests/test_acceptance_tool.py` | 25 项可复跑单元测试 |

## 验收工具用法

候选格式（结构示意，非真实校情）：

```json
{
  "schemaVersion": "school-profile-v1",
  "release": "<release>",
  "qid": "Q13371",
  "locales": {
    "zh": {"descriptionMd": "...", "infobox": [{"key": "founded", "label": "建校时间", "valueMd": "..."}]},
    "en": {"descriptionMd": "...", "infobox": [...]},
    "ja": {"descriptionMd": "...", "infobox": [...]}
  }
}
```

命令（工作树根目录，`python` 为 Python 3.14；`python3` 在本机是商店占位符，统一加 `-B -X utf8`）：

```sh
python -B -X utf8 qa/acceptance_tool.py --profile <候选.json> --qid Q13371
python -B -X utf8 qa/acceptance_tool.py --profile <候选.json> --target-release <目标版本> --json --out report.json
python -B -X utf8 qa/acceptance_tool.py --profiles-dir <目录> --out report.txt
python -B -X utf8 qa/acceptance_tool.py --self-test
python -B -X utf8 -m unittest discover -s qa/tests -p 'test_*.py' -v
```

退出码：0 = 无 ERROR；1 = 存在 ERROR（阻塞，含批量中任一校）；2 = 用法/IO 错误。报告状态 `PASS / ERROR / 待核 / 缺口`，每条 findings 带 `candidateSnippet`、`baselineSnippet`、`sourceRef`，可回查原文。覆盖的阻塞项沿用事项 135 清单（错误主体、无据新增、关键括号丢失、残缺 Markdown、跨语事实漂移、数值/单位/年份/主体不一致、三语 key 顺序、text 非空、website 合法性、schemaVersion、release、QID 匹配），本轮另加 HTML/空 label/重复 key/内部字段/币种单位/ja 复制。

## 原文对照基准（20 份 live wikitext）

通过 `fetch_live_wikitext.py` 只读 SSH GET 227 的 `~/.local/share/unirank/wiki-extract/thousand-a0e30d/live`，取 result.txt 列出的 20 份（12 校各 1 份 en，另含 zh×4、ja×1、de×2、nl×1）。逐份在远端重算 `sha256(wikitext) == body_sha256`，20/20 为 True；本地副本 `live_wikitext.jsonl`。builder 解析每份的导语片段、关键括注、Infobox 原始字段，并与旧缓存字段做对照。

- `sitelinks`（旧快照）：保留 9/36 修订号不变。
- `liveSitelinks` / `liveSources` / `liveFieldComparison`（新 live）：与旧快照分列，含 revision_id、body_sha256、cache_path、shaVerified。
- Q336264 京都大学有 ja live 原文（revision 112133968）；非日语校不强求日文原文，仍标缺口。
- 旧快照与新 live 的年份/数值差异按字段口径并陈，不互相覆盖。

逐校原文片段、括注与字段对照见 `baseline/BASELINE_NOTES.md`；机器可读见 `baseline.json` 的 `liveWikitextIndex`（20 条索引）与各校 `liveSources`（全文在 `inputs/live_wikitext.jsonl`）。12 校覆盖不变。

## 自测与 probe 复跑结果

1. 独立 probe（只读，未修改）：

```sh
python -B -X utf8 ../school-profile-134/independent/probe.py
```

结果（完整输出 `selftest/probe_rerun.txt`）：
- `baseline sitelink revisions 9 /36`（旧快照保持不变），`old profiles blocked 12`。
- `control`：0 ERROR（`PASS 29 / 错误 0 / 待核 0 / 缺口 1`）。
- 5 项漏报全部转 ERROR：`bad_markup`→`MARKDOWN.infobox_value`、`empty_label`→`STRUCT.label_nonempty`、`duplicate_key`→`STRUCT.duplicate_key`×3、`evidence_leak`→`STRUCT.internal_field_leak`、`currency`→`FACT.currency_drift`。
- 2 项崩溃消失：`missing_zh`→`STRUCT.locales_complete`+`STRUCT.locale_shape` ERROR（无 CRASH）；`null_row`→`STRUCT.infobox_item` ERROR（无 CRASH）。
- `version`：`STRUCT.release` ERROR（原仅待核）。
- 既有反例仍通过：`wrong_qid`、`wrong_school`、`numeric_drift`、`missing_parenthetical` 均 ERROR。

2. 合成自测（9 项回归反例 + 合规夹具）：

```sh
python -B -X utf8 qa/acceptance_tool.py --self-test
```

结果：错误夹具 `错误 20`；9 项回归反例全部 `OK`；合规夹具 `错误 0`，且 `FACT.ja_not_copied` PASS（ja 为真实日文：`例大学 … は1900年に創立され…`，不等于 en）。

3. 单元测试：

```sh
python -B -X utf8 -m unittest discover -s qa/tests -p 'test_*.py' -v
```

结果：`Ran 25 tests ... OK`（原 11 项 + live 基准 4 项 + 回归反例 10 项）。

4. 旧缓存候选（真实数据，非新产出）：

```sh
python -B -X utf8 qa/selftest/make_old_profile.py --all
python -B -X utf8 qa/acceptance_tool.py --profiles-dir qa/selftest/fixtures --out qa/selftest/report_all_old.txt
python -B -X utf8 qa/acceptance_tool.py --profile qa/selftest/fixtures/old_Q13371.json --out qa/selftest/report_old_Q13371.txt
```

结果：12 校均有 ERROR（9–15 项），退出码 1；详情见报告文件。批量隔离已用畸形 JSON 验证：异常校记录后继续处理其余校，退出码 1。

## 缺口与待核

- ja 原文：本地缓存仅为京都 Q336264 提供 ja live 原文；其余 11 校 ja 导语/Infobox 原仍标待核/缺口。工具对 ja 做结构、Markdown、website、跨语一致性与 ja≠en 检查，但不做原文事实对照。
- 旧版 `public/content` 6 校无条目；旧 sitelink 修订号仅 9/36（新 live 已另有 20 份修订号）。
- `selftest/fixtures/old_*.json` 由旧缓存转换，仅证明工具能跑、能报错误与遗漏，不代表 tom/jack 的真实三语产出。
- 尚未对真实新三语产出验收；未做浏览器端切换验证；未推进全量或公开发布。未验证部分不声称通过。

## 复现步骤

```sh
# 只读拉 227 live 20 份（需 SSH；已验证副本在 inputs/，离线构建无需重拉）
python -B -X utf8 qa/baseline/fetch_live_wikitext.py
python -B -X utf8 qa/baseline/build_baseline.py
python -B -X utf8 ../school-profile-134/independent/probe.py
python -B -X utf8 qa/acceptance_tool.py --self-test
python -B -X utf8 -m unittest discover -s qa/tests -p 'test_*.py' -v
python -B -X utf8 qa/acceptance_tool.py --profiles-dir qa/selftest/fixtures --out qa/selftest/report_all_old.txt
# 后续真实产出：
python -B -X utf8 qa/acceptance_tool.py --profile <产出.json> --qid <QID> --json --out <报告.json>
```

## 阻塞

无阻塞本交付的内部依赖。后续需：补其余 11 校 ja 原文证据；拿到 tom/jack 真实三语后用同一基准与 `--target-release` 复验，再交 Wikipedia 三次验证。
