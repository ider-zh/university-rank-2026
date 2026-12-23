# item 118 美国高校招生、标化、毕业率与就读成本批次结论（2026-12-19）

工作区：`unirank-us-edu`（分支 `jack/unirank-us-edu`）。本项为独立批次，**只新增**
`data/updates/us-edu-admissions-20261102/`，不改 `us-edu-20261102`、`us-edu-item105-ipeds`，
不改榜单与任何 release/manifest/指针。所有下载均为官方公开渠道（HTTP 200，无凭据/认证绕过）。

## ① 存量盘点（step 1）

- **映射复用**：item 98 的 `baseline_mapping.json`（350 QID / 347 UNITID，3 个未匹配
  Q4114428、Q499451、Q6423659，无一对多，不自动摊分）。
- **已有能力**：item 98 已下载 Scorecard `MERGED2025_26_PP.csv`、
  `MERGED2023_24_PP_official_reexport.csv`、`Most-Recent-Cohorts-Institution_20261102.csv`
  （MRC，含全部 3379 列）；item 105 已建立 IPEDS Finance/SFA 下载与导入框架。
- **可复用处**：`us_edu_update_lib.classify_raw`（值状态分类）、
  `us_edu_ipeds_lib.imputation_flag`（插补标记）、`baseline_mapping.json`、下载 URL 模式、
  `scripts/pipeline` 状态契约。
- **差异判定**：`MERGED2025_26_PP.csv`（最新）的录取/SAT/留存列**全空**（仅毕业/净价/
  学费有值），而 **MRC** 与 `MERGED2023_24` 再导出**全有值**。故本批以 **MRC 为值来源**，
  与 item 98「MERGED 有效值优先、否则 MRC」回退方向一致，并显式标注 MRC 观测年未知。

## ② Scorecard 已有 vs 必须走 IPEDS

| 指标 | Scorecard(MRC) | IPEDS 分表 | 结论 |
|---|---|---|---|
| 录取率 | `ADM_RATE`/`ADM_RATE_ALL`（比率） | ADM2024 `ADMSSN/APPLCN`（计数） | 两者同口径（对账差 0.005pp），并列保留 |
| 申请/录取/入学**人数** | 无 | ADM2024 `APPLCN/ADMSSN/ENRLFT/ENRLPT` | **必须走 IPEDS** |
| SAT 分数 | `SAT_AVG`(新SAT总分)、`SATVR/MT25/75`(新SAT ERW/数学)、`SATWR25/75`(旧SAT写作) | ADM2024 `SATVR/MT25/75`(新SAT) | MRC 与 ADM 的 SATVR/SATMT **逐值相等**（差异对 0） |
| ACT 分数 | `ACTCMMID`(中位)、`ACTCM25/75` | ADM2024 `ACTCM25/50/75` | `ACTCMMID`==`ACTCM50` |
| SAT/ACT 提交率 | 无 | ADM2024 `SATPCT`/`ACTPCT` | **必须走 IPEDS** |
| 毕业率 | `C150_4/C200_4`(比率)、`D150_4`(队列) | GR2024 队列/完成人数、EF2024D `GRCOHRT` | **两种口径不同，并列保留** |
| 留存率 | `RET_FT4/RET_PT4` 等 | EF2024D `RET_PCF/RET_PCP` | 两种口径并列保留 |
| 净价/学费/食宿/书本 | `NPT4*`、`NPT41-45`(分收入段)、`TUITIONFEE_IN/OUT`、`COSTT4_A`、`BOOKSUPPLY`、`ROOMBOARD_ON/OFF` | —（SFA 是助学金口径，非同一） | Scorecard 已有，无需 IPEDS |

## ③ 官方分表（2024-25 临时版，与 item 105 同发布）

| 表 | 口径 | 统计年份 | CSV 行数 | SHA256 |
|---|---|---|---|---|
| ADM2024 | 录取与标化 | Fall 2024 | 6,251 | 26ac2aa1… |
| GR2024 | 毕业率 150% | 2024-08-31 队列 | 40,748 | 7cd2cc6b… |
| EF2024D | 入学班/留存 | Fall 2024 | 6,252 | cfe8f596… |

字典 `adm2024.xlsx`/`gr2024.xlsx`/`ef2024d.xlsx` 逐项核实了字段口径与插补标记
（`R`=申报、`Z`=隐含零、`A`=不适用、`S`=按性别分层不适用）。

## ④ 覆盖统计（347 UNITID × 50 指标 = 17,350 记录）

| 指标组 | 有效 | 零值 | 缺失 | 说明 |
|---|---|---|---|---|
| 录取率 `admit_rate` | 312 | 0 | 35 | 3 未匹配 QID + 32 无本科新生(开放录取/纯研究生) |
| 申请/录取/入学人数 | 312 | 0 | 35 | 同录取率；`enrolled_parttime` 另有 17 零值 |
| SAT 平均/ERW/数学 | 264 / 258 | 0 | 83 / 89 | test-optional/blind 校缺报 |
| ACT 中位/25/75 | 243 / 254 | 0 | 104 / 93 | 同上 |
| SAT/ACT 提交率 | 260 / 255 | 6 / 11 | 81 | 提交率可为 0（test-blind） |
| 毕业率 4 年(150%/200%) | 315 | 0 | 32 | Scorecard 与 IPEDS 各 315 |
| 毕业率 <4 年 `C150_L4` 等 | 0 | 0 | 347 | 本宇宙 344 校全为 4 年制 |
| 净价(公立/私立) | 202 / 115 | 0 | 145 / 232 | 219 公立 + 125 私立(3 无数据) |
| 分收入段净价 | 196–201 / 108–114 | 0 | — | 按官方 NPT41-45 收入段 |
| 学费/成本/书本/食宿 | 301–317 | 3 | 30–46 | 州内/州外分列，不推算 |
| 留存率(全职/兼职) | 315 / 249 | 0 / 8 | 32 / 90 | Scorecard 与 IPEDS 各一套 |

## ⑤ 例校逐值对账（8 校，88 项检查全一致）

`reports/reconciliation.json`：Harvard、Carnegie Mellon、Stanford（私立）、
UT Austin、UC Berkeley（公立，test-blind 无 SAT/ACT）、Alabama、Kent State、
Clark Atlanta（HBCU，毕业率与 IPEDS 有差异）。每校 11 项原始 CSV↔生成 JSON 逐值相等。

## ⑥ 口径对账（`reports/audit.json`）

- **录取率**：312 校 Scorecard `ADM_RATE` vs IPEDS `ADMSSN/APPLCN`，最大差 **0.005 pp**
  （完全一致，同一口径）。
- **毕业率**：315 校 Scorecard `C150_4` vs IPEDS 完成/队列，最大差 **12.69 pp**
  （Kent State 51.03% vs 63.72%）。原因：Scorecard MRC「最新队列合并」与 IPEDS
  GR2024「单年 2024 队列」的队列定义/年份不同。**两种口径并列保留、不混算**。

## ⑦ 重跑幂等

重复 `py -3 scripts/us_edu_admissions_import.py` 两次，`generated/` 与 `reports/`
共 **359 个文件逐字节一致**（SHA256 全同）；清单无时间戳字段，事件统计按稳定 ID 幂等。

## ⑧ 测试与校验

- `py -3 scripts/us_edu_admissions_validate.py` → **41/41 PASS**。
- `py -3 -m unittest discover -s tests -p 'us_edu_admissions_test.py'` → **21/21 OK**。
- 全套 `py -3 -m unittest discover -s tests -p '*_test.py'` → **120/120 OK**
  （99 既有 + 21 新增，含更新后的 status_pipeline 注册表断言）。

## ⑨ 状态契约接入（dry-run）

`scripts/pipeline/tasks.py` 注册 `us-edu-admissions-20261102` 的
download/import/reconcile/validate 四任务；`admissions_outputs` 聚合为单条
`output`（count=350，稳定 ID `day:us-edu-admissions-20261102:all:added`）。
**本轮未上报生产事件**：仅 dry-run（`STATUS_ENABLED`/`STATUS_SSH` 未设，通道默认关闭）。

## ⑩ 缺口清单

1. **3 个未匹配 QID**（Q4114428、Q499451、Q6423659）无 UNITID，无法采集。
2. **3 个 UNITID 不在 MRC**：211361、215132、231970（Eastern Virginia Medical School）
   —— 无 Scorecard 机构级数据。
3. **32 校无录取率/申请数**：开放录取（Alaska Fairbanks、Albany State、Idaho State、
   Park 等）或纯研究生/医学院（UC-San Francisco、Rush、Icahn、Morehouse 医学院等）。
4. **test-optional/test-blind 校缺 SAT/ACT**（UC Berkeley 等 83–104 校），如实缺失不推算。
5. **旧 SAT 写作 `SATWR25/75` 仅 180 校**（2016 年后停考，新 SAT 无写作必考段）。
6. **2 年制指标全空**：本 350 校宇宙全为 4 年制（`C150_L4`/`C200_L4`/`RET_FTL4` 等
   无适用校）。
7. **IPEDS 为 2024-25 临时版（Provisional）**：最终版发布后需复核是否重述。
8. **净价与 SFA 助学金口径不可互算**：净价是「成本−助学金」的定义队列值，SFA 是
   发放助学金人数/金额，未做换算。
9. **学费/食宿 30–46 校缺报**：州内/州外/在校/走读分列，缺报不推算。

## ⑪ 声明

未 push；未改线上、榜单与任何 ranking/manifest/release 指针；未改两个既有批次产物；
未上报生产事件（仅 dry-run）。交付 `generated/field_dictionary.json`（字段字典）与
本报告 + `STRUCTURE.md`（映射与字段契约要点），供协调方交给 jack。
