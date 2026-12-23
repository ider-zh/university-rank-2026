# 事项 119 · 美国专业收入、债务与学位授予

本地冻结批次 `us-edu-programs-20261219`。按北京时间 2026-12-18 至 19 日检索，19 日生成。仅用于数据接入评估，未接入榜单、网页或 API。

## 覆盖与缺口

分母为事项 98 的 350 个 QID。有效指该校至少一条可关联的数值，含来源明确的 0。表中行数按指标计数，未分配的系统数据另列。不同列的毕业队列、定义和币值基年有差异，不能串成同一届人的收入轨迹。

| 指标文件名（省略 .jsonl） | 毕业学年（起始年） | 观测日历年／美元基年 | 有效校数 | 校覆盖 | 可关联有效行 | 未分配有效行 |
|---|---|---|---:|---:|---:|---:|
| EARN_MDN_1YR | 2020、2021 | 2022、2023／2024 | 296 | 84.57% | 14,248 | 3,485 |
| EARN_MDN_HI_1YR | 2016、2017 | 2018、2019／2020 | 297 | 84.86% | 13,162 | 3,099 |
| EARN_MDN_HI_2YR | 2014、2015 | 2017、2018／2019 | 297 | 84.86% | 14,170 | 3,257 |
| EARN_NE_MDN_3YR | 2014、2015 | 2018、2019／2020 | 294 | 84.00% | 11,094 | 2,640 |
| EARN_MDN_4YR | 2017、2018 | 2022、2023／2024 | 298 | 85.14% | 14,117 | 3,432 |
| EARN_MDN_5YR | 2016、2017 | 2022、2023／2024 | 297 | 84.86% | 14,048 | 3,403 |
| EARN_MDN_7YR | 2014、2015 | 2022、2023／2024 | 297 | 84.86% | 12,590 | 2,986 |
| DEBT_ALL_STGP_ANY_MDN | 2022、2023 | 完成时 | 281 | 80.29% | 8,628 | 2,281 |
| DEBT_ALL_STGP_EVAL_MDN | 2022、2023 | 完成时 | 295 | 84.29% | 12,038 | 3,000 |
| CTOTALT_1 | 2024 | 主修授予数 | 344 | 98.29% | 75,430 | — |
| CTOTALT_2 | 2024 | 第二专业 | 273 | 78.00% | 8,979 | — |

- 共 639,106 条含缺失和抑制状态的指标记录。任一收入指标有效 299 校，任一债务指标有效 295 校。主修 75,430 行含 16,518 个真实零，第二专业单列。没有数据行不能推断为 0。
- 唯一映射来源见 [baseline_mapping.json](../us-edu-20261102/reports/baseline_mapping.json)。350 校中 347 有单一 UNITID，Q4114428、Q499451、Q6423659 无 UNITID，沿用空映射。Q3443159（215132）、Q5021159（211361）在两表均未找到，Q5330559（231970）在本期 IPEDS 无行。原映射缺校名时保留原空值。
- 345 校有 FOS 行。以全量 FOS 和同包 Most-Recent-Cohorts-Institution 的 UNITID 并集核对 OPEID6。仅在名录匹配、MAIN=1、NUMBRANCH=1 且集合唯一时建立一对一关联（301 校）。另 44 校涉及 43 个共享 OPEID6，105,138 条记录留在系统层，含抑制和缺失，qid、unitid 均为 null。覆盖范围只包括基线校出现过的项目。对同一 OPEID6、CIP、CREDLEV 逐字段核对，24 行重复副本合并并保留全部来源位置。冲突即停止。校区从不继承系统数据。
- [coverage.json](generated/coverage.json) 给出各状态、链接后有效率、去重及排除数量。[gaps.json](generated/gaps.json) 的 reason 表示匹配情况，noValid 列出无有效值指标，具体抑制、缺失或无行由逐校 ranges 对照。未映射 CIP 见 rejected，本期为 0。

## 官方依据与使用限制

1. [Scorecard 下载](https://collegescorecard.ed.gov/data/)和[变更记录](https://collegescorecard.ed.gov/data/changelog/)显示专业最近队列包为 2026-10-15。逐字节核对其 CSV 与 2026-11-02 全量包同名成员的 SHA-256 相同。复用事项 98 的全量包，仅读机构标识与分支信息。最新可用的收入观测年为 2023，债务队列到 2023–24。使用 [2026-10-15 字典](raw/CollegeScorecardDataDictionary.xlsx) 的 FieldOfStudy_Data_Dictionary 和 FieldOfStudy_Cohort_Map **K 列**。 [技术说明](raw/FieldOfStudyDataDocumentation.pdf) 为 October 2026 版，见第 1–5 页、隐私保护与数据匹配章节。
2. 收入为获得联邦资助的完成者年收入中位数，税务工资、递延报酬及正自雇收入按字典调整币值。排除观测期在读及期末前已故者。通常只看工作者，3 年 NE 保留未工作者。HI 和这里的 NE 排除已取得更高层次资格者。两种 1 年指标分开。隐私处理包括加噪及抑制，公开值不可还原为个人收入。
3. 债务为联邦借款完成者同一学习层级的 Stafford 与 Grad PLUS 累计发放额中位数（USD）。ANY 涵盖曾就读各校，EVAL 仅本机构。排除 Parent PLUS、Perkins、私人贷款及利息。官方未公开具体债务抑制阈值。PS、PrivacySuppressed、suppressed 记 suppressed，空白、NULL、NA、N/A 记 missing，数值 0 单列 zero，其余数值为 value。未知符号拒绝导入。
4. FOS 按 OPEID6、四位 CIP 和八档 CREDLEV 报告。技术说明未逐队列指定历史 NSLDS 的 CIP 年版，将本期词表命名为 FOS20261015。全部 397 个四位代码和原名逐项等于 [NCES CIP 2020](https://nces.ed.gov/ipeds/cipcode/resources.aspx?y=56) 目录对应项。这仅验证发布标签，不能推定历史填报年份。未做跨版本转码、六位拆解、两位补零或学位跨表换算。
5. [IPEDS 最新 Completions](https://nces.ed.gov/ipeds/datacenter/DataFiles.aspx?gotoReportId=7&surveyNumber=3&year=2025) 的 C2025_A 为 2024-07-01 至 2025-06-30 暂定版。核对 [官方字典](raw/C2025_A_Dict.zip) Varlist、Description、Frequencies、Imputation values。按 UNITID、2020 版六位 CIP、十二档 AWLEVEL 和 MAJORNUM 分行，排除 2,514 行 CIP=99 总计。CTOTALT 覆盖所有族裔及性别，单位是授予次数。**该表不提供按专业去重的毕业人数**，第二专业不可叠加到主修，B/C 表的学生人数无相同专业粒度。保留 XCTOTALT 插补码，本批均为 R（报告值）。

## 读取与重跑

[本地验收](verification.json) 保留两次脱敏事件、测试计数与产物清单摘要。首次 17 个事件在隔离库逐条 accepted → duplicate → verified，最长 162 字节。第二次任务 ID 一致、产物逐字节相同，新增 output 为 0。

[索引](generated/index.json) 提供双向映射，unallocatedOpeid6 为独立的系统索引。逐校 `generated/schools/Q*.json` 中 directory 依次为 OPEID6、NUMBRANCH、MAIN。ranges 为每指标的零基字节偏移、连续行数，按二进制读取 UTF-8 LF 文件。valid 是各指标非空数值行数。

```python
import json
from pathlib import Path
g = Path("data/updates/us-edu-programs-20261219/generated")
school = json.loads((g / "schools/Q49108.json").read_bytes())
offset, n = school["institutions"][0]["ranges"]["EARN_MDN_1YR"]
with (g / "records/EARN_MDN_1YR.jsonl").open("rb") as f:
    f.seek(offset)
    rows = [json.loads(f.readline()) for _ in range(n)]
```

- key 依次连接来源层级、机构标识、CIP 命名空间、代码、原学位码、指标（含专业顺序）、队列、观测期、币值基年。原始值 raw、规范值 value、原始代码 cipRaw、规范代码 cip 均可查。degree 按 scope 查 CREDLEV 或 AWLEVEL。metric 查 [dictionary.json](generated/dictionary.json)，field 为源列，sourceRows 每项为源 UNITID 和含表头从 1 起算的 CSV 逻辑行号。由字典 source/member 关联 [sources.json](sources.json) 中的 URL、日期、文件哈希。verification-only 是核对材料，重跑无需下载。映射哈希统一 LF，其余按原字节。
- [抽样对账](generated/reconciliation.json) 的 59 条样本从原 ZIP 二次读取，逐项核对机构、专业、层级、字段、原串及适用的主次和插补码。MIT（Q49108）FOS 第 79403 行四位 0403、CREDLEV 5 的 1 年收入 89,910 美元，本机构债务 38,500 美元。IPEDS 第 116157 行 04.0201、AWLEVEL 17 主修授予 6 次，两者独立。
- 仓库根目录使用 Python 3.11+ 和 openpyxl 3.1.5，运行 `python -m scripts.pipeline.programs`。固定输入和日期，离线生成、全量验键及索引，暂存目录通过后才发布。已有版本逐文件比对 [manifest.json](generated/manifest.json) 及所有文件，不同即拒绝，历史批次不覆盖。新来源需新建日期目录并固定证据、版本、口径和生成日，沿用旧批次代码可从提交重放。
- 事项 110 的 pipeline 注册不变。import、validate 任务按 us-edu-us-program 加完整发布目录隔离。本地命令强制关闭 SSH，`--dry-run-log <本地路径>` 记录 Reporter 事件。首次发布按实际提交的北京时间日期和 11 个互斥指标分区汇总 added，不计索引或重复记录，未发生变更不发 output。无模型调用。未改动状态页面或接收端。
