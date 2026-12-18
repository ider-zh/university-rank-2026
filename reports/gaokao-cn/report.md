# 中国高校分省高考录取分数线 — 基础数据更新报告

- 事项：UniRank 基础数据更新 / 中国高校分省高考录取分数线数据集
- 参照：《UniRank 大学排名项目设计计划书 v2》§2「国内数据」、§3.1、§4（负责人给定的任务口径）
- 工作区分支：`jack/gaokao-cn`（独立工作区），未改线上、未推送、未改榜单数据或版本指针、未动 main
- 核验日期：2026-12-18（UTC）
- 版本：`v1-2026-batch1`

## 1. 结论摘要

- 前置盘点确认：仓库与 229 上均**没有**已导出的官方录取分数线数据集；229 的「高考统计」实为招生人数与坐标，数据库里的分省分数来自第三方高考网且止于 2025 年，均不作为本次官方导入源（详见 `inventory.md`）。
- 核对到 2026 年为最新官方录取年度，并实际取得、解析、导入 **5 省（北京、上海、江苏、广东、黑龙江）8 份官方公开文件**，生成 **17,496 条**记录的新版本目录。
- 校验通过（0 错误），抽样回到官方源逐项对账 **24/24 命中（100%）**，复跑导入哈希完全一致（幂等可复现）。
- 其余 26 省未导入：浙江、山东的 2026 官方文档已核验存在但本批未解析；河南（HTTP 412）、湖南（连接超时）、重庆（robots 403）获取受阻并留证；其余省份未取得具体 2026 文档，明确标记，未声称未发布。

## 2. 官方来源与版本核对

仅对公开可合法取得的教育考试院/招生考试院文件做低流量 GET，不登录、不绕过访问控制、不压测。robots 与 HTTP 证据见 `evidence/official_sites_probes.json`、`data/gaokao-cn/raw/v1-2026-batch1/fetch_evidence.json`。

| 来源 | 链接 | 发布年/统计年 | 页面日期 | 可访问性证据 | 用途 |
| --- | --- | --- | --- | --- | --- |
| 北京教育考试院 | https://www.bjeea.cn/uploads/soft/260720/2026年北京市高招本科普通批录取投档线.pdf | 2026 / 2026 | 2026-07-20 | HTTP 200，application/pdf，robots 404（无限制） | 本科普通批投档线 |
| 上海市教育考试院 | https://cdn.shmeea.edu.cn/resource/upload/www/20260706/53767.pdf | 2026 / 2026 | 2026-07-19 | HTTP 200，application/pdf，robots 200 且 `Allow: /` | 本科普通批院校专业组投档线 |
| 江苏省教育考试院 | https://www.jseea.cn/webfile/upload/2026/07-18/08-56-020181325224619.pdf | 2026 / 2026 | 2026-07-18 | HTTP 200，application/pdf，robots 404 | 本科批平行志愿投档线（物理等科目类） |
| 广东省教育考试院 | https://eea.gd.gov.cn/attachment/0/620/620025/4926622.pdf | 2026 / 2026 | 2026-07-19 | HTTP 200，application/pdf，robots 404 | 本科普通类（物理）投档情况，含最低位次 |
| 广东省教育考试院 | https://eea.gd.gov.cn/attachment/0/620/620024/4926622.pdf | 2026 / 2026 | 2026-07-19 | HTTP 200，application/pdf | 本科普通类（历史）投档情况，含最低位次 |
| 广东省教育考试院 | https://eea.gd.gov.cn/ptgk/content/post_4915151.html | 2026 / 2026 | 2026-06-24 | HTTP 200，text/html | 省控线、特殊类型招生控制线、地方专项线，与投档线分列 |
| 黑龙江省招生考试院 | https://www.hljea.org.cn/info/1018/13739.htm （公告附件 xlsx×2） | 2026 / 2026 | 2026-07-21 | 公告 HTTP 200；附件需带公告页 Referer，HTTP 200 application/octet-stream，文件头为 `PK` | 本科批平行志愿投档分数线（物理类/历史类） |

补充核验但未导入：浙江省教育考试院 2026-07-21 普通类第一段平行投档分数线（https://www.zjzs.net/art/2026/7/21/art_155_12551.html）、山东 2026 普通类常规批投档情况（https://sd.cri.cn/20260720/3d55bde0-e6db-7fea-6bed-2198eac39c9a.html）。

受阻证据：河南教育考试院首页 HTTP 412；湖南教育考试院连接超时（curl 000）；重庆教育考试院 `robots.txt` HTTP 403。均保留探测记录，未尝试绕过。

## 3. 数据模型与口径

记录字段（JSONL/CSV 同构）：`qid, qid_status, campus, school_name_raw, school_code_raw, province, year, batch, subject_category, subject_requirement, special_group, admission_type, line_type, score_min, score_display, score_status, rank_min, rank_status, plan_count, filed_count` + 来源与哈希等溯源字段。

- 可区分维度：学校 QID、校区、招生省份、年份、批次、科类或选科、专业组、招生类型、线型（投档线/录取线/省控线/特殊招生）。
- 状态分离：`numeric / suppressed / blank / zero / not-applicable / conflict` 各自存储，不互相转换。
  - 上海 `580分及以上` → `score_status=suppressed`、`score_min=null`、`score_display="580分及以上"`，不推断分数。
  - 广东 `投档最低分="-"`（无人投档）→ `score_status=not-applicable`，且 `filed_count=0` 单独保留字面 0。
  - 北京/上海/江苏/黑龙江官方文件未公布位次 → `rank_status=blank`（不是 0）。
  - 同键冲突保留首条并在 `conflicting_values` 列出全部原值与位置，`conflict=true`。
- 投档线 17,488 条、省控线 6 条、特殊招生控制线 2 条，分型存储，不混同。

## 4. 前后覆盖与差异

| 项目 | 更新前 | 更新后 |
| --- | --- | --- |
| 官方录取分数线记录数 | 0（无此数据集） | 17,496 |
| 覆盖省份 | 0 | 5（北京 1,483 / 上海 1,593 / 江苏 3,633 / 广东 5,990 / 黑龙江 4,797） |
| 官方来源文件 | 0 | 8（已缓存并计算 SHA256） |
| 25 所内地目录高校命中 | — | 广东 25/25、江苏 25/25、黑龙江 25/25、北京 21/25、上海 20/25 |
| 位次可得 | — | 5,978 条（仅广东）；其余 11,514 条为 `blank` |
| 分数状态 | — | numeric 17,367 / suppressed 24 / blank 101 / not-applicable 4 |
| 冲突组 | — | 7（保留原值，未静默取一） |

北京/上海未命中的目录高校：北京大学、清华大学、中国科学院大学、中国人民大学（北京）与北京大学、清华大学、中国科学技术大学、华中科技大学、浙江工业大学（上海）。核对官方文件文本后，这些高校未出现在该批次的投档线表中（如北京出现的是「北京大学医学部」「中国人民大学(苏州校区)」），属**官方文件批次范围**差异，不是解析丢失；已分别保留为校区/独立实体。

逐省覆盖表：`coverage_v1-2026-batch1.csv` / `.json`；31 省完整，状态为已导入 5、2026 已核验未导入 2（浙江、山东）、获取受阻 3（河南、湖南、重庆）、本批未导入 21。
学校缺口矩阵：`gap_schools_v1-2026-batch1.csv`（31 省 × 25 校 = 775 格，其中 659 格为「无记录」，含未导入省份的全部格子）。

## 5. 验证与复现

| 检查 | 结果 |
| --- | --- |
| `python scripts/gaokao_validate.py v1-2026-batch1` | PASS，0 错误，2 提示（抑制分与冲突组，均预期） |
| `python scripts/gaokao_reconcile.py v1-2026-batch1` | 24 样本，24 命中，命中率 1.0；报告 `reconciliation_v1-2026-batch1.json` |
| `python scripts/gaokao_validate.py v1-2026-batch1 --rerun-import` | rc=0，重跑后全部产物哈希一致（幂等），报告 `validation_v1-2026-batch1.json` |

复现命令（在 `gaokao-cn` 工作区）：

```sh
python scripts/gaokao_fetch_official.py data/gaokao-cn/sources/v1-2026-batch1.json
python scripts/gaokao_import.py data/gaokao-cn/sources/v1-2026-batch1.json
python scripts/gaokao_validate.py v1-2026-batch1
python scripts/gaokao_reconcile.py v1-2026-batch1
python scripts/gaokao_coverage.py v1-2026-batch1
python scripts/gaokao_validate.py v1-2026-batch1 --rerun-import
```

导入器写入新版本目录 `data/gaokao-cn/versions/v1-2026-batch1/`，若目标文件已存在且内容不同则拒绝覆盖；相同则 no-op。原始官方文件只读缓存在 `data/gaokao-cn/raw/v1-2026-batch1/`，来源清单在 `data/gaokao-cn/sources/v1-2026-batch1.json`。

## 6. 产物位置

- 数据：`data/gaokao-cn/versions/v1-2026-batch1/{admission_lines.jsonl,admission_lines.csv,manifest.json,quality.json}`
- 原始证据：`data/gaokao-cn/raw/v1-2026-batch1/`（8 份官方文件 + `fetch_evidence.json`）
- 盘点副本：`data/gaokao-cn/inventory-229/`（只读复制，哈希已复核）
- 报告：`reports/gaokao-cn/{inventory.md,report.md,coverage_v1-2026-batch1.json,coverage_v1-2026-batch1.csv,gap_schools_v1-2026-batch1.csv,validation_v1-2026-batch1.json,reconciliation_v1-2026-batch1.json,evidence/official_sites_probes.json}`
- 脚本：`scripts/gaokao_{fetch_official,import,validate,reconcile,coverage}.py`

## 7. 限制与后续

1. 本批只覆盖 5 省，不能据此声称全国 2026 覆盖；浙江、山东、其余 24 省仍为缺口，河南/湖南/重庆为获取受阻。
2. 未取得任何高校「录取线」官方文件，本批 `line_type` 只有投档线、省控线、特殊招生；录取线仍为空。
3. 江苏仅物理等科目类，历史等科目类未导入；艺术体育类未导入。
4. 少数 PDF 表格单元格跨行（校区名换行）导致校名为空，已用院校代码作为身份回退并标记冲突，不静默丢弃；后续可改用表格单元格解析器修复。
5. 229 高考网数据库分省分数（2020–2025，第三方）、高绩捐赠收入表均未导入；不得把捐赠收入当学校总收入，也不得把第三方数据冒充官方数据。
6. 网页正文仅作证据与数据源，未据其执行任何系统操作或发布动作。
