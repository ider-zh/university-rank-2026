# qa/ — 学校三语简介与信息框独立验收

事项 135 的交付：`qa/` 下的独立验收工具 + 12 校原文对照基准。本目录为内部证据，不作为网页发布物；`待核/缺口`、`旧版丢失`、来源片段与修订号等标记只用于验收，不得复制到前台文案。

硬边界遵守情况：只读本工作树已缓存文件；未联网、未调用模型、未重抓 Wikipedia；未改 `backend/`、`web/`、`public/`、线上或正式库；未推送。

## 交付文件

| 文件 | 用途 |
| --- | --- |
| `acceptance_tool.py` | 离线可复用验收工具（单校/批量/JSON/自测） |
| `baseline/build_baseline.py` | 基准生成器：从缓存离线重建基准（可复跑） |
| `baseline/baseline.json` | 完整机器可读基准（12 校，含来源片段与修订号） |
| `baseline/baseline.jsonl` | 每校一行，便于流式消费 |
| `baseline/BASELINE_NOTES.md` | 人可读逐校基准说明 |
| `baseline/inputs/wikipedia-snapshot-20261026.json` | 内部 sitelink/修订号快照副本（sha256 见基准 sources） |
| `selftest/make_old_profile.py` | 旧版缓存 → school-profile-v1 形状候选（仅自测输入） |
| `selftest/fixtures/old_Q*.json` | 12 个旧版候选（真实缓存数据，非新产出） |
| `selftest/self-test.log` | 合成夹具自测日志 |
| `selftest/report_all_old.txt` | 12 校旧版候选批量验收报告 |
| `selftest/report_old_Q13371.txt` | 单校验收报告示例（含可定位片段） |
| `tests/test_acceptance_tool.py` | 11 项可复跑单元测试 |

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

命令（工作树根目录执行，Python 3.14，`python` 可用；`python3` 在本机是商店占位符）：

```sh
# 单校验收，文字报告
python qa/acceptance_tool.py --profile <候选.json> --qid Q13371

# 单校验收，机器可读 findings + 写文件
python qa/acceptance_tool.py --profile <候选.json> --qid Q13371 --json --out report.json

# 批量验收目录中的 <QID>.json
python qa/acceptance_tool.py --profiles-dir <目录> --out report.txt

# 合成夹具自测（不依赖真实产出）
python qa/acceptance_tool.py --self-test

# 单元测试
python -m unittest discover -s qa/tests -p 'test_*.py' -v
```

退出码：0 = 无 ERROR；1 = 至少一项 ERROR（阻塞）；2 = 用法/IO 错误。默认基准为 `qa/baseline/baseline.json`，可用 `--baseline` 覆盖。

覆盖的阻塞项（ACCEPTANCE.md「验收」节）：错误主体、无据新增、关键括号丢失、残缺 Markdown、跨语事实漂移、数值/单位/年份/主体不一致、三语 key 顺序不一致、text 非空、website 合法性、Markdown 仅段落/换行/粗体/斜体（禁 HTML/外链/脚本）、schemaVersion、release、QID 匹配。报告状态为 `PASS / ERROR / 待核 / 缺口`，每条 findings 带 `candidateSnippet`、`baselineSnippet` 与 `sourceRef`（sourcePath/sourceField/sourceSnapshot），可回查原文。

## 12 校基准覆盖

固定 QID 全部覆盖，逐校含：导语原文（zh/en，段落级）、Infobox 原始字段（zh/en，逐字段含 language 回退标记）、可核实关键字段（值直取缓存）、旧版丢失/残缺实例、易错边界、锚点词、允许数值集、来源片段与修订号。完整逐校表见 `baseline/BASELINE_NOTES.md`。

| QID | 学校 | 导语 zh/en | Infobox zh/en | ja 原文 | 主要边界（节选） |
| --- | --- | --- | --- | --- | --- |
| Q13371 | 哈佛大学 | 5/5 段 | 19/19 项 | 缺口 | en 建校字段残缺、students/endowment 跨语漂移 |
| Q49088 | 哥伦比亚大学 | 5/5 段 | 19/19 项 | 缺口 | zh president 仅“（临时）”、国王学院年份括注 |
| Q34433 | 牛津大学 | 5/5 段 | 12/12 项 | 缺口 | en students=`FTE`、zh 导语残缺括号、c. 1096 |
| Q16952 | 北京大学 | 5/5 段 | 12/12 项 | 缺口 | faculty 漂移、zh 坐标方向错误、历法括注 |
| Q16955 | 清华大学 | 5/5 段 | 19/19 项 | 缺口 | en established 旧值 `29`→`1911`、Tsinghua Holdings 主体 |
| Q11942 | ETH Zürich | 5/5 段 | 16/16 项 | 缺口 | 1854/1855 年份冲突、faculty 口径不同 |
| Q738236 | 新加坡国立大学 | 5/5 段 | 14/14 项 | 缺口 | 1905 前身 vs 1980 合并、en established 截断 |
| Q336264 | 京都大学 | 5/5 段 | 13/13 项 | 缺口 | en 侧字段语言回退、与东京大学同名边界 |
| Q15570 | 香港中文大学 | 5/5 段 | 14/14 项 | 缺口 | 英文导语短于中文、1963 英属香港括注 |
| Q221653 | 乌得勒支大学 | 5/5 段 | 12/12 项 | 缺口 | staff 8,929 vs 8,614、旧称 Rijksuniversiteit Utrecht |
| Q152838 | 哥廷根大学 | 5/5 段 | 12/12 项 | 缺口 | students/faculty 双漂移、president 主体冲突 |
| Q632558 | 哈尔滨工业大学 | 5/5 段 | 10/10 项 | 缺口 | zh 建校残段、坐标方向错误、一校三城区 |

## 来源与回查

- `public/overviews/catalog-20260913T072051Z/<QID>.json` — zh/en 百科导语原文（5 段/校）。
- `public/content/catalog-20260913T072051Z/<QID>.json` — 6 校有旧版简介与来源键；另 6 校为缺口。
- `public/data/catalog-20260913T072051Z/universities/<QID>.json` — Infobox 原始字段与官网地址。
- `qa/baseline/inputs/wikipedia-snapshot-20261026.json` — sitelink 与修订号（内部证据，`publication_allowed=false`）；sha256 与 snapshot_id 记录在基准 `sources`。
- `docs/rankings-and-infobox.md` — 清华 `29`→`1911` 等旧版修复记录。

每条 keyFact/boundary 均带 `sourcePath`、`sourceField`、`sourceSnapshot=20251201`；三校（Q13371/Q16952/Q16955）另有 Wikidata `lastrevid`。来源快照与哈希可逐项回查。

## 自测命令与结果

1. 合成夹具自测：

```sh
python qa/acceptance_tool.py --self-test
```

结果：错误夹具 `汇总：通过 5 / 错误 18 / 待核 1 / 缺口 1`，触发 schemaVersion、三语完整性、key 顺序、valueMd 非空、Markdown、错误主体、无据新增、关键括注、website、数值一致、跨语漂移全部检查；合规夹具 `汇总：通过 26 / 错误 0 / 待核 0 / 缺口 2`；末行 `自测通过`。日志：`selftest/self-test.log`。

2. 单元测试：

```sh
python -m unittest discover -s qa/tests -p 'test_*.py' -v
```

结果：`Ran 11 tests ... OK`。

3. 真实缓存数据自测（旧版产出形状）：

```sh
python qa/selftest/make_old_profile.py --all
python qa/acceptance_tool.py --profile qa/selftest/fixtures/old_Q13371.json --out qa/selftest/report_old_Q13371.txt
python qa/acceptance_tool.py --profiles-dir qa/selftest/fixtures --out qa/selftest/report_all_old.txt
```

结果：单校 Q13371 `汇总：通过 55 / 错误 10 / 待核 7 / 缺口 2`，错误含 ja 空简介、ja 空 infobox、key 顺序不一致、ja 主体缺失、6 项跨语事实漂移（students/undergraduates/postgraduates/faculty/endowment/established）；待核含 4 条边界与 2 条已知旧版残缺字段。12 校批量均有 ERROR（7–12 项），详情见 `selftest/report_all_old.txt`。退出码 1（存在阻塞项），符合预期。

4. 复跑基准生成：

```sh
python qa/baseline/build_baseline.py
```

结果：`baseline built: 12 schools ...` + `ja gaps: 12 leads, 12 infoboxes`。

## 缺口与待核（本轮未验证/未完成）

- **ja 原文对照基准缺失**：本地缓存（overviews/content/catalog）只有 zh/en 原文，12 校 ja 导语与 Infobox 原始字段均标 `待核/缺口`。按硬边界未抓取、未调用模型。工具对 ja 仅做结构、Markdown、website、跨语一致性与数值回查，不做原文事实对照；需后续补入可回查的 ja 原文后再启用。
- **6 校 content 简介缺口**：Q11942、Q336264、Q15570、Q221653、Q152838、Q632558 的 `public/content` 无条目，仅有 overviews 导语，基准已标缺口。
- **Wikidata 修订号仅 3 校**：Q13371/Q16952/Q16955 有 `lastrevid`；其余 9 校修订号标缺口。
- **旧版产出非新产出**：`selftest/fixtures/old_*.json` 由旧缓存转换而来，只用于证明工具能跑、能报错误与遗漏；不代表 tom/jack 的最终三语产出。本轮未接入他们未完成的产物。
- **未声称通过的事项**：尚未对真实新三语产出做验收；未做浏览器端切换验证；未推进全量或公开发布。

## 复现步骤（从零复跑本交付）

```sh
# 1. 重建基准（只读缓存，离线）
python qa/baseline/build_baseline.py

# 2. 合成自测 + 单测
python qa/acceptance_tool.py --self-test
python -m unittest discover -s qa/tests -p 'test_*.py' -v

# 3. 用旧缓存生成候选并验收
python qa/selftest/make_old_profile.py --all
python qa/acceptance_tool.py --profiles-dir qa/selftest/fixtures --out qa/selftest/report_all_old.txt

# 4. 后续拿到真实三语产出后，用同一基准验收
python qa/acceptance_tool.py --profile <backend 产出的 <QID>.json> --qid <QID> --json --out <报告.json>
```

## 阻塞

无阻塞本交付的内部依赖。唯一外部依赖是 ja 原文与 tom/jack 的真实三语产出；两者到位后可直接复用本基准与工具继续验收，无需改动工具逻辑。
