# item 105 IPEDS 逐校捐赠实值、基金余额与学生资助补核结论（2026-12-18）

工作区：`unirank-us-edu`（分支 `jack/unirank-us-edu`）。本项为 item 98 的后续，**只新增**
`data/updates/us-edu-item105-ipeds/`，不改 `us-edu-20261102`、不改榜单与任何
release/manifest/指针。所有下载均为 IPEDS 官方公开渠道（HTTP 200，无凭据/认证绕过）。

## ① 现状判定（step 1）

- 捐赠基金期初期末 `endowBegin`/`endowEnd`（item 98，源自 Scorecard `ENDOWBEGIN`/`ENDOWEND`）
  **已有实值**：有效 341 校、缺失 6 校（341+6=347 UNITID）。
  样例：南卡大学哥伦比亚分校（218663）endowBegin=717,911,144、endowEnd=776,513,396。
- 捐赠收入与学生资助在 item 98 中**只有字段映射、无逐校实值**（本批补齐）。
  本次核验确认：Scorecard `ENDOWBEGIN`/`ENDOWEND` 与 IPEDS `F1H01/F1H02`/`F2H01/F2H02`
  为同一存量口径，CMU（211440）三者逐值相等（3,118,739,643 / 3,231,995,579）。

## ② 官方逐表文件（step 2）

IPEDS Data Center「Complete Data Files」区（`https://nces.ed.gov/ipeds/datacenter/DataFiles.aspx`）
按 `https://nces.ed.gov/ipeds/complete-data-files/<表>.zip` 提供逐表 CSV；表名取自官方字典
`IPEDS202425Tablesdoc.xlsx`。取用文件（**临时版 Provisional release**）：

| 表 | 口径 | 统计年份 | CSV 行数 | SHA256（CSV） |
|---|---|---|---|---|
| F2324_F1A | Finance GASB（公立） | 财年 2024 | 1,911 | 1dc5640f… |
| F2324_F2  | Finance FASB（私立非营利+部分公立） | 财年 2024 | 1,750 | 40a5cb8c… |
| F2324_F3  | Finance FASB（营利） | 财年 2024 | 2,046 | 6ac08e9e… |
| SFA2324   | Student Financial Aid | 学年 2023–24 | 5,575 | 6ec14944… |

ZIP 下载证据（URL、HTTP 200、字节、Last-Modified、SHA256）见
`reports/ipeds_download_evidence.json`；字典 `f2324_f*.xlsx`/`sfa2324.xlsx` 的
「Varlist」与「Imputation values」逐项核实了口径与插补标记。

## ③ 逐校实值覆盖（step 3、5）

映射沿用 item 98（350 QID / 347 UNITID，未匹配 Q4114428、Q499451、Q6423659，无一对多）。

| 指标 | 有效 | 零值 | 缺失 | 抑制 | 说明 |
|---|---|---|---|---|---|
| 捐赠收入（纯捐赠主口径） | 331 | 13 | 3 | 0 | 344 有财务申报（214 GASB+130 FASB）；3 无申报 |
| 基金期初余额（IPEDS） | 341 | 0 | 6 | 0 | 344 申报中 341 有值；3 无申报 |
| 基金期末余额（IPEDS） | 341 | 0 | 6 | 0 | 同上 |
| 学生资助（PGRNT_N 等 10 字段） | 315/字段 | 0 | 32/字段 | 0 | 331 有 SFA 中 315 有值；16 无 SFA+16 不适用 |

- 捐赠收入字段（按校所在表型取一列）：GASB `F1B16`「Gifts, incl. affiliated orgs」、
  FASB `F2D08A`「Private gifts - Total」（**纯捐赠**）+ `F2D08`「gifts, grants, contracts」
  （**混合，标注 mixed**）、营利 `F3D04`（混合）。营利表**无纯捐赠科目**。
- 基金余额字段：GASB `F1H01/F1H02`、FASB `F2H01/F2H02`；营利表**无基金余额字段**。
- 学生资助：SFA2324 的 `PGRNT_N/P/T/A`（Pell）、`FGRNT_N/P/T/A`（联邦资助）、
  `ANYAIDN/P`（任意资助），均为全日制首次本科新生口径。
- 零、缺失、插补分别存储：字面 `0` 记为 `zero`；空单元格（插补标记 `A`=不适用）记为
  `missing`；每个值附 `imputationFlag`（R=申报、Z=隐含零、A=不适用等）。IPEDS 财务/SFA
  数据文件**无显式隐私抑制标记**，抑制数记为 0（与 OPE 不同）。

## ④ 口径核实要点（step 4）

- GASB（F1A）与 FASB（F2）互斥，一校只落一张表；本批 214 GASB + 130 FASB + 0 营利。
- 科罗拉多大学三校区（126562/126580/126614）`F1FHA=2`（不自持基金、由系统层面持有），
  `F1H01/F1H02` 为「不适用」，如实记为 missing（imputationFlag `A`），不写 0。
- 混合收入科目不得当纯捐赠：`F2D08`/`F3D04` 含 grants+contracts，`scope` 标 `mixed`；
  纯捐赠仅 `F1B16`（含附属机构，标 `gifts-including-affiliated-organizations`）与 `F2D08A`。
- 百分比为官方 0–100 刻度，不转小数。

## ⑤ 抽样对账（step 5）

8 校逐值比对官方 CSV 与生成 JSON，**全部一致**（`reports/reconciliation.json`）：

| 校（UNITID） | 表型 | 纯捐赠 | 基金期末 | Pell 人数 |
|---|---|---|---|---|
| Harvard (166027) | FASB | 827,767,000 | 53,235,205,000 | 333 |
| Carnegie Mellon (211440) | FASB | 172,435,531 | 3,231,995,579 | 303 |
| Stanford (243744) | FASB | 196,498,000 | 37,631,059,000 | 308 |
| UT Austin (228778) | GASB | 268,194,875 | 6,177,255,191 | 2,365 |
| Texas A&M (228723) | GASB | 226,835,267 | 19,114,830,674 | 2,635 |
| UC Berkeley (110635) | GASB | 455,017,000 | 3,176,106,000 | 1,805 |
| UW Seattle (236948) | GASB | 178,399,744 | 5,565,903,487 | 1,277 |
| Penn State (214777) | FASB | 211,191,000 | 4,750,032,000 | 1,206 |

- 基金余额对 Scorecard（item 98）对账：**10 校不一致（20 项校×口径值对）**，且全部为
  「IPEDS(FY2024 临时版) > Scorecard」，符合 Scorecard 的 MRC 基金余额滞后一个财年
  （例：EVMS 231970 的 Scorecard `ENDOWEND` == IPEDS 本批 `F1H01`）。
  对账基数 344 校可比、682 个数值对。详见 `reports/audit.json`。

## ⑥ 测试

- `py -3 scripts/us_edu_ipeds_validate.py` → **32/32 PASS**（`reports/validation_result.json`）。
- `py -3 -m unittest discover -s tests -p 'us_edu_ipeds_test.py'` → **14/14 OK**。

## ⑦ 剩余缺口

1. 无财务申报 3 校：Naval Postgraduate School（119678）、211361、215132 —— 无捐赠收入与基金余额。
2. CU 三校区（126562/126580/126614）基金余额由系统层面持有，校区级为「不适用」。
3. 无 SFA 16 校（研究生院/医学院为主）+ SFA 中 Pell「不适用」16 校 → 学生资助缺失 32 校。
4. 营利表（F3）无纯捐赠科目、无基金余额字段；本批 0 营利校，不影响覆盖。
5. 本批为 IPEDS **临时版**（Provisional），最终版发布后需复核是否重述。

## ⑧ 复现

```sh
cd <worktree>
py -3 scripts/us_edu_ipeds_download.py     # 下载官方逐表 ZIP + 证据
py -3 scripts/us_edu_ipeds_import.py       # 生成 generated/us-data/*.json + 清单
py -3 scripts/us_edu_ipeds_reconcile.py    # 抽样对账
py -3 scripts/us_edu_ipeds_validate.py     # 32 项离线校验
py -3 -m unittest discover -s tests -p 'us_edu_ipeds_test.py'   # 14 项单测
```
