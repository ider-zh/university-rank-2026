# US-EDU item 105 IPEDS 逐校值批次结构与接入说明

本目录是 item 105 的**独立新批次**，只展示、不参与计分。item 98 的
`us-edu-20261102/`、旧版 `public/us-data/<release>/`、榜单与指针均未改动。

## 目录

```
data/updates/us-edu-item105-ipeds/
├── raw/                 官方逐表 ZIP（HTTP 200 证据与 SHA256）
│   ├── F2324_F1A.zip / F2324_F2.zip / F2324_F3.zip   Finance GASB/FASB/营利
│   ├── SFA2324.zip                                   Student Financial Aid
│   └── F2324_F1A_Dict.zip / … / SFA2324_Dict.zip     官方字典
├── imported/            解出的 CSV 与字典 xlsx
│   ├── f2324_f1a.csv / f2324_f2.csv / f2324_f3.csv / sfa2324.csv
│   └── f2324_f*.xlsx / sfa2324.xlsx
├── generated/
│   ├── us-data/<QID>.json  350 个逐校记录（只展示）
│   └── manifest.json        ID 清单 + 每文件字节/SHA256
└── reports/
    ├── ipeds_download_evidence.json  下载 URL/HTTP/SHA256/字节
    ├── batch_manifest.json           来源版本、哈希、行数、覆盖、字段状态
    ├── audit.json                    基金余额与 Scorecard 对账明细
    ├── reconciliation.json           抽样对账表
    ├── validation_result.json        32 项离线校验结果
    └── FINDINGS.md                   结论、口径、缺口、复现
```

## 每条记录（`generated/us-data/<QID>.json`）

```jsonc
{
  "id": "Q190080", "release": "us-edu-item105-ipeds", "item": "105",
  "sourceRelease": "IPEDS 2023-24 complete data files (Finance FY2024, SFA AY2023-24)",
  "institutions": [{
    "unitid": "211440", "name": "Carnegie Mellon University",
    "finance": {"table":"F2324_F2","standard":"FASB","fiscalYear":"2024"},
    "giftRevenue": [
      {"field":"F2D08A","title":"Private gifts - Total","unit":"usd",
       "raw":"172435531","status":"value","value":172435531.0,
       "imputationFlag":"R","scope":"pure-private-gifts"},
      {"field":"F2D08", "...", "scope":"mixed-gifts-grants-contracts"}
    ],
    "endowmentIpeds": {
      "ownsEndowmentAssets":"1",
      "begin": {"field":"F2H01","status":"value","value":3118739643.0,"imputationFlag":"R"},
      "end":   {"field":"F2H02","status":"value","value":3231995579.0,"imputationFlag":"R"}
    },
    "studentAid": {
      "pell": {"PGRNT_N":{...},"PGRNT_P":{...},"PGRNT_T":{...},"PGRNT_A":{...}},
      "federalGrant": {"FGRNT_N":{...},"FGRNT_P":{...},"FGRNT_T":{...},"FGRNT_A":{...}},
      "anyAid": {"ANYAIDN":{...},"ANYAIDP":{...}}
    },
    "studentAidAcademicYear": "2023-24"
  }]
}
```

`status` 取值：`value`（有效）、`zero`（字面 0）、`missing`（空/不适用）、`suppressed`
（本批恒为 0，IPEDS 财务/SFA 无显式抑制标记）。`imputationFlag` 保留官方插补标记
（`R`=申报、`Z`=隐含零、`A`=不适用等）。混合收入科目以 `scope=mixed-*` 标注，不得当纯捐赠。

## 复现

```sh
cd <worktree>
py -3 scripts/us_edu_ipeds_download.py
py -3 scripts/us_edu_ipeds_import.py
py -3 scripts/us_edu_ipeds_reconcile.py
py -3 scripts/us_edu_ipeds_validate.py
py -3 -m unittest discover -s tests -p 'us_edu_ipeds_test.py'
```
