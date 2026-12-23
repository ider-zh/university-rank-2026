# US-EDU 2026-11-02 更新数据结构与接入说明（item 98）

本目录是**独立新目录**，只展示、不参与计分。旧版 `public/us-data/<release>/`、
`public/overviews/<release>/`、`src/data/release.json`、榜单与指针均未改动。

## 目录

```
data/updates/us-edu-20261102/
├── raw/                 官方原始下载（HTTP 200 证据与 SHA256 日志）
│   ├── College_Scorecard_Raw_Data_11022026.zip     562 MB，sha256 ec66842e…
│   ├── Most-Recent-Cohorts-Institution_11022026.zip 24 MB，sha256 4c31be45…
│   ├── OPE_CSS_Custom_Data_20261218.zip             8.97 MB，sha256 a551998e…
│   ├── IPEDS_2024-25_Provisional.zip                67 MB，sha256 ef134955…
│   └── *-download.log / *-evidence.json
├── imported/            从原始包解出的 CSV 与 IPEDS 字典
├── generated/
│   ├── us-data/<QID>.json                 350 个可接入记录（只展示）
│   └── manifest.json                      ID 清单 + 每文件字节/SHA256
└── reports/
    ├── baseline_mapping.json             旧版 QID↔UNITID（350/347）
    ├── batch_manifest.json               来源版本、哈希、行数、缺失率、映射覆盖
    ├── audit.json                        前后覆盖、冲突、差异明细
    ├── ipeds_field_candidates.json       IPEDS 捐赠/基金/资助字段映射
    ├── validation_result.json            19 项离线校验结果
    └── FINDINGS.md                       按数据集的结论与复现
```

## 生成的每条记录（`generated/us-data/<QID>.json`）

```jsonc
{
  "id": "Q190080",
  "release": "us-edu-20261102",
  "sourceRelease": "College Scorecard 2026-11-02 / OPE CSS custom 2026-12-18",
  "status": "display-only-not-scored",
  "displayRules": [ /* 宿舍不累加、空/抑制/冲突/零分别存储、一对多不摊分、字段不互代 */ ],
  "institutions": [{
    "unitid": "211440",
    "name": "Carnegie Mellon University",
    "mappingVersion": "baseline-20251201",
    "outcomes": {
      "median6":   {"value":…, "field":"MD_EARN_WNE_P6", "unit":"usd",
                    "raw":"…", "status":"value|zero|missing|suppressed|invalid",
                    "sourceLabel":"merged|merged_reexport|mrc",
                    "reportingYear":"2025–26|2023–24|null",
                    "observationYearKnown": true|false},
      "median10":  {…}, "debt": {…}, "repayment3": {…}, "pellPct": {…},
      "endowBegin":{"field":"ENDOWBEGIN",…}, "endowEnd":{"field":"ENDOWEND",…}
    },
    "safety": [{
      "year": 2023, "campusId":"1", "campusName":"Main Campus",
      "category":"Fires", "geography":"housing",
      "facility":"Fifth Neville Apartments",
      "metrics":[{"key":"Total Fires","raw":"1",
                  "status":"conflict","value":null}],
      "rawMetrics":{"Total Fires":"1"},
      "conflict": true, "sourceFile":"Total_Fires_…csv"
    }]
  }],
  "sources": { "scorecard": "https://collegescorecard.ed.gov/data/",
               "safety": "https://ope.ed.gov/campussafety/", … }
}
```

`value` 与旧版前端字段同名同型，可直接读取；新增的 `status`/`raw`/`rawMetrics`/
`conflict` 是判别零、缺失、隐私抑制与冲突的额外字段，旧前端忽略即可。

## 如何接入 `data:supplements` / 导入器

1. **显示层**：把 `generated/us-data/<QID>.json` 复制到暂存目录（例如
   `public/us-data/us-edu-20261102/`），前端按当前 release 读取；
   `data:supplements` 的 `data:validate` 校验目录结构与哈希。
2. **导入器**：新的批次清单使用 `reports/batch_manifest.json` 的
   `sources[].version/sha256/rows`、`fieldMissingRates`、`mapping.coverageRate`，
   解析器版本 `us-edu-update-1.0`；相同 SHA256 的批次直接跳过。
3. **合并规则**：按 QID + UNITID 匹配；一对多只标记不摊分；value 为 null 时保留旧值
   并标注 `status`，不写 0；冲突记录保持 value=null 并展示提示。
4. **不触发评分**：本批 `status=display-only-not-scored`，不写有效事实表、
   不改 `siteRank/sourceScore`、不改任何榜单或指针。
5. **护栏**：若 `freezeReasons` 非空，冻结该批并沿用已发布版本，不做全表覆盖。

## 字段口径（互不代用）

| 用途 | 官方字段 | 口径 | 来源 |
|---|---|---|---|
| 收入 6 年 | `MD_EARN_WNE_P6` | 入学 6 年后中位数，群体观测年未知 | Scorecard |
| 收入 10 年 | `MD_EARN_WNE_P10` | 入学 10 年后中位数，群体观测年未知 | Scorecard |
| 债务 | `GRAD_DEBT_MDN` | 毕业生联邦贷款债务中位数 | Scorecard |
| 还款 | `RPY_3YR_RT` | 还款 3 年内至少偿还 1 美元本金的比例 | Scorecard |
| Pell 占比 | `PCTPELL` | 本科生获 Pell 比例（结果指标） | Scorecard |
| 捐赠基金余额 | `ENDOWBEGIN`/`ENDOWEND` | 财年初/末捐赠基金资产（存量） | Scorecard←IPEDS `F1H01/F2H01`、`F1H02/F2H02` |
| 捐赠收入 | `F1B16`/`F2D08`/`F3D04` | 当年收到的赠与/私人赠款合同（流量） | IPEDS Finance，Scorecard 无此字段 |
| 学生资助 | `PGRNT_*`/`ANYAID*`/`FGRNT_*` | 获助人数/金额/比例 | IPEDS SFA2324 |

## 复现

```sh
cd <worktree>
py -3 scripts/us_edu_update_import.py
py -3 scripts/us_edu_update_validate.py
py -3 -m unittest discover -s tests -p 'us_edu_update_test.py'
```
