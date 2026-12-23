# item 98 美国教育部数据更新结论（2026-12-18）

工作区：`unirank-us-edu`（分支 `jack/unirank-us-edu`）。所有下载均官方公开渠道，
HTTP 200，无凭据/认证绕过；229 仅 SSH 只读核对，未写入。

## ① College Scorecard / NCES

- 事项：98。官方页 https://collegescorecard.ed.gov/data/ ，数据最后更新 **2026-11-02**。
- 发布/统计年份：发布年 2026；MERGED 文件对应 2025–26 采集年；MRC 为合并最新群体，
  **不发布各指标独立观测年**（按计划书标为未知，不用下载时间冒充）。
- 现有输入（229 只读）：`MERGED2023_24_PP.csv` 6,430 行 sha256 `8855d9cf…`；
  `Most-Recent-Cohorts-Institution.csv` 6,430 行 sha256 `458657d8…`。
- 最新可合法取得：
  - `College_Scorecard_Raw_Data_11022026.zip` sha256 `ec66842e4c788a77818b81f23f2262020127d0524cc7132cf96e3207da463ec7`
    （562 MB，含 `MERGED2025_26_PP.csv` 6,272 行 sha256 `04b7a4e4…`）；
  - `Most-Recent-Cohorts-Institution_11022026.zip` sha256 `4c31be45bb6defc17a972a8084a88d3d7ba4a4044884ea9529c03c7570a7305d`
    （解出 CSV 6,272 行 sha256 `f6337c00…`）。
- 前后差异：机构覆盖 347→347 不变；**1,987 处指标值变化**（收入/债务/还款/Pell/捐赠
  基金余额），主要来自 MRC 更新；缺失率 median6/10 4.9%、debt 5.19%、repayment3
  5.48%、pellPct 4.61%、endow 1.73%。
- 异常：`MERGED2025_26_PP.csv` 与新版归档中的 2023-24 再导出文件均保留列名但
  `MD_EARN_WNE_P6/P10`、`GRAD_DEBT_MDN`、`RPY_3YR_RT` **全为 NA**；导入器按计划书
  “MERGED 有效值优先，否则 MRC”回退，并显式记录来源与未知观测年，未把 MRC 写成
  MERGED；229 旧 MERGED 为 67.8 MB，而 2026-11-02 归档内的同名文件为 82.5 MB，
  视为上游再导出差异，旧文件完整保留。
- 产物：`data/updates/us-edu-20261102/generated/us-data/<QID>.json`、
  `reports/batch_manifest.json`、`reports/audit.json`。
- 复现：`py -3 scripts/us_edu_update_import.py`。

## ② IPEDS 财务口径核实

- 事项：98。官方入口 https://nces.ed.gov/ipeds/use-the-data ；完整数据包
  https://nces.ed.gov/ipeds/tablefiles/zipfiles/IPEDS_2024-25_Provisional.zip
  （发布 2026-03-02，sha256 `ef134955ba5003a07d37e46fae6286a76dca4c15767c3c4cd9086b1887896713`）。
- 发布/统计年份：采集年 2024–25（临时版）；Finance `F2324_F1A/F2/F3` 为**财年 2024**，
  Student Aid `SFA2324` 为**学年 2023–24**。
- 三类字段严格分开（详见 `ipeds_field_candidates.json` 与 `STRUCTURE.md`）：
  - 捐赠基金**余额**（存量）：IPEDS `F1H02`/`F2H02`（年末）、`F1H01`/`F2H01`（年初）；
    Scorecard 中为 `ENDOWEND`/`ENDOWBEGIN`。F3（营利）表中**不存在**捐赠基金余额字段。
  - 捐赠**收入**（流量）：`F1B16`(GASB)、`F2D08`/`F2D08A`(FASB)、`F3D04`(营利)；
    Scorecard **无 GIFT 列**，不得用 ENDOW 余额代替。
  - 学生资助：`SFA2324` 的 `PGRNT_N/P/A/T`(Pell)、`FGRNT_*`、`ANYAIDN/P` 等；
    Scorecard 仅有 `PCTPELL` 占比结果，与 IPEDS 获助人数/金额非同一口径。
- 前后差异/异常：旧版未区分三类口径，本批把 ENDOW 余额单列；礼品收入与学生资助
  仅做字段映射与口径核实，未在本批生成值（IPEDS 完整值存于 Access 库，需数据中心
  导出 CSV，列为缺口）。互代检查：三集合核心字段互不重合，已由测试断言。
- 产物：`reports/ipeds_field_candidates.json`、`imported/IPEDS202425Tablesdoc.xlsx`
  （sha256 `e5c2197f…`）、`generated/*` 的 `endowBegin`/`endowEnd`。
- 复现：`py -3 scripts/us_edu_update_import.py`；字典解析见 `STRUCTURE.md` 字段表。

## ③ OPE 校园安全及火灾

- 事项：98。官方页 https://ope.ed.gov/campussafety/ ；自定义数据 API
  `https://ope.ed.gov/campussafety/api/customData/files`
  （URL、时间、HTTP 200、文件名见 `reports/ope_download_evidence.json`）。
- 发布/统计年份：导出时间 **2026-12-18**；申报年 **2001–2024**（最新申报年 2024，
  对应完整包 Calendar 2022–24）；旧版归档 `OPE CSS Custom Data 2025-07-02 093604.zip`
  sha256 `fea561a5…`。最新导出 sha256 `a551998e560cd48b9bff0b3a4ca8a8f09d8a2d4e81a3c8d04d87ca2ebd4284d2`。
- 前后差异：校园安全机构覆盖 **343→346**（新增 2024 年数据）；438,343 条范围内记录，
  28 个源文件中 17 个按规则解析（地方警察另报与 Unfounded 文件按既有规则不重复叠加）。
- 异常：冲突由 1 增至 2。① UNITID **211440** 2023 Fifth Neville Apartments 火灾仍为
  0/1 冲突，值已置 null 并标 `conflict`，原始值保留（回归通过）；② 新发现 UNITID
  **110705** 2024 SANTA YNEZ APARTMENTS 火灾 0/1 冲突，同样隔离。
  宿舍(geography=housing)与校内(campus)分开存储，从不跨地点求和；空白、PrivacySuppressed、
  真 0 分别标为 missing/suppressed/zero。
- 产物：`generated/us-data/<QID>.json` 的 `safety[]`、`reports/audit.json`。
- 复现：`py -3 scripts/us_edu_update_import.py`。

## 共同核对

- UNITID↔QID：沿用旧版映射（350 QID / 347 UNITID，3 个未匹配 Q4114428、Q499451、
  Q6423659），本批无一对多，不自动摊分。
- 覆盖对照：350/347/343 → 350/347/346；批次护栏 `accepted`（见 batch_manifest.json）。
- 验证：`py -3 scripts/us_edu_update_validate.py`（19/19 PASS）与
  `py -3 -m unittest discover -s tests -p 'us_edu_update_test.py'`（17/17 OK）。

## 阻塞与缺口

1. IPEDS Finance/SFA 数值存于 Access 数据库，未在本批落地为按校值；需数据中心 CSV 导出。
2. Scorecard MRC 不发布各指标独立观测年，6/10 年群体观测年只能标未知。
3. 地方警察另报与 Unfounded 文件沿用旧规则未导入（不重复叠加）。
4. 旧 MERGED 与新版同名文件大小不一致，未覆盖旧文件，仅记录差异。
