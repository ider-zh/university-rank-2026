# US-EDU 招生/标化/毕业/净价批次 数据结构与接入说明（item 118）

本目录是**独立新目录**，只展示、不参与计分。旧批次 `us-edu-20261102`、
`us-edu-item105-ipeds`、`public/us-data/<release>/`、`src/data/release.json`、
榜单与指针均未改动。

## 目录

```
data/updates/us-edu-admissions-20261102/
├── raw/                 官方 IPEDS 分表下载（HTTP 200 证据 + SHA256）
│   ├── ADM2024.zip / ADM2024_Dict.zip        录取与标化成绩（Fall 2024）
│   ├── GR2024.zip / GR2024_Dict.zip          毕业率 150%（2024 队列）
│   └── EF2024D.zip / EF2024D_Dict.zip        入学班/留存率/毕业队列（Fall 2024）
├── imported/            解出的 CSV 与字段字典（adm2024/gr2024/ef2024d + .xlsx）
├── generated/
│   ├── us-data/<QID>.json           350 个可接入记录（只展示）
│   ├── records.jsonl                逐校逐指标 17,350 条（可接入 JSONL）
│   ├── index.json                   QID → records.jsonl 行号（按校/按指标）
│   ├── field_dictionary.json        字段字典（定义/单位/群体/口径陷阱）
│   └── manifest.json                ID 清单 + 每文件字节/SHA256
└── reports/
    ├── batch_manifest.json          来源版本、哈希、行数、覆盖、字段状态
    ├── audit.json                   Scorecard↔IPEDS 口径对账
    ├── reconciliation.json          8 校逐值对账
    ├── ipeds_download_evidence.json 下载证据
    └── validation_result.json       41 项离线校验
```

## 数据源与口径

- **Scorecard MRC** `Most-Recent-Cohorts-Institution_20261102.csv`（2026-11-02 发布，
  复用 item 98）：录取率 `ADM_RATE`、SAT/ACT 分数、毕业率 `C150_4`/`C200_4`、
  留存率 `RET_*`、净价 `NPT4*`、学费/食宿/书本 `TUITIONFEE_*`/`COSTT4_A`/
  `BOOKSUPPLY`/`ROOMBOARD_*`。MRC 不发布各指标独立观测年 → 观测年标 `unknown`。
- **IPEDS ADM2024**（Fall 2024，2024-25 临时版）：申请/录取/入学人数
  `APPLCN`/`ADMSSN`/`ENRLFT`/`ENRLPT`、SAT/ACT 提交率 `SATPCT`/`ACTPCT`。
- **IPEDS GR2024**（2024-08-31 队列）：入学队列（GRTYPE 2/29 调整后队列）与
  毕业队列（GRTYPE 3/30 150% 内完成人数）。
- **IPEDS EF2024D**（Fall 2024）：IPEDS 留存率 `RET_PCF`/`RET_PCP`。

## 关键口径事实（已逐值核验）

- Scorecard MRC `SATVR25/75`、`SATMT25/75` **等于** IPEDS ADM2024 同名字段
  （新 SAT 阅读与写作/数学，200–800），347 校中差异对为 **0**；`ACTCMMID`
  == IPEDS `ACTCM50`（ACT 中位数）。
- Scorecard `SATWR25/75` 为**旧 SAT 写作**（200–800，2016 年停考），
  无现行 IPEDS 对应，标 `LEGACY`，不与新 SAT ERW 混算。
- Scorecard `SAT_AVG` 为新 SAT 总分（1600）。
- 录取率对账：Scorecard `ADM_RATE` == IPEDS `ADMSSN/APPLCN`（312 校最大差
  0.005 个百分点）。
- 毕业率对账：Scorecard `C150_4` 与 IPEDS `GR2024` 完成人数/队列 **口径不同**
  （最大差 12.69 个百分点，队列定义/年份差异），**并列保留、不混算**。
- 净价（Scorecard `NPT4*`）与助学金（IPEDS SFA2324，item 105）**非同一口径**：
  净价是「就学成本 − 助学金」的定义队列值，SFA 是发放助学金的人数/金额。

## 生成的记录与 JSONL

每条 JSONL 记录含：`qid`、`unitid`、`metric`、`field`、`raw`（原值）、`value`
（标准化值）、`unit`、`year`、`yearKnown`、`cohort`（群体）、`caliber`（口径标签）、
`source`、`sourceFile`、`sourceSha256`、`imputationFlag`（IPEDS R/Z/A/S）、
`status`（value/zero/missing/suppressed/invalid）。

## 复现

```sh
py -3 scripts/us_edu_admissions_download.py    # 下载官方分表 + 证据
py -3 scripts/us_edu_admissions_import.py      # 生成 generated/* + 清单 + 对账
py -3 scripts/us_edu_admissions_reconcile.py   # 8 校逐值对账
py -3 scripts/us_edu_admissions_validate.py    # 41 项离线校验
py -3 -m unittest discover -s tests -p 'us_edu_admissions_test.py'   # 21 项单测
```
