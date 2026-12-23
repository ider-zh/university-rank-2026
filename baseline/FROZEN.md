# 冻结版本台账（Frozen baseline）

本文件记录阶段 0 校验所采用的「现有稳定版千校榜」冻结快照。所有数据为只读复制，未修改任何源文件、其他工作区或线上数据。

## 版本标识

| 项 | 值 |
| --- | --- |
| release id | `catalog-20260913T072051Z` |
| release 日期 | 2026-09-13T07:20:51Z（由 release id 解析） |
| 源快照日期 `sourceSnapshot` | `20251201`（数据快照日，**不是每条统计的观测年份**） |
| 状态 `status` | `provisional`（开发核验版，非官方榜单） |
| 版本指针 `src/data/release.json` | `sample-20260913T072051Z`（注意：指针带 `sample-` 前缀，数据目录为 `catalog-`，二者命名不一致但日期一致） |
| 选择规则 `selection.policy` | `positive-higher-education-top-1000` |
| 准入规则 `selection.ruleVersion` | `higher-education-v2` |
| 收录上限 | 1000 |
| 学校数（ranking.universities） | 1000 |
| 文件清单（`manifest.files`） | 1021 |
| 学科文件（`manifest.subjects`） | 20，均为 `source: legacy-2025` |

## 原始来源路径（只读定位，未改动）

- 仓库：`university-rank-2026-orca-base`，远程 `ider-zh/university-rank-2026`，主检出 `G:/Users/ider/Documents/university-rank-2026-orca-base`。
- 榜单：`public/data/catalog-20260913T072051Z/ranking.json`
- 清单：`public/data/catalog-20260913T072051Z/manifest.json`
- 质量报告：`reports/catalog-20260913T072051Z/quality.json`
- 版本指针：`src/data/release.json`
- 备选只读来源（未使用，因为仓库内已含同版本）：`192.168.1.229:/home/ider/workspace/UniDataPipeline/dist/`。

## 冻结副本与哈希（本工作区 `baseline/frozen/`）

所有 JSON 均为单行压缩（行数为 1，因文件末尾无换行符，`wc -l` 记为 1 或 0）。

| 冻结文件 | 字节 | SHA256 |
| --- | --- | --- |
| `frozen/ranking.json` | 959178 | `237125ea0ef61e369e474e32d58ab4edbb59c454f0898a9c6a46c14374f579b5` |
| `frozen/manifest.json` | 163428 | `3a474af4e21dab0589ddfed1c56b67574a1e0b9e687d5854cf137ff91bbcb5d3` |
| `frozen/quality.json` | 6256784 | `5cfb41fe80371883aec6de3b27fb2325315242a2e52208d0d69c2a8d2af0e1dd` |
| `frozen/release-pointer.json` | 38 | `b670f663438b648e7d19742d44f640ea8a153b1d1a689bbe67ec27517862f5bd` |
| `frozen/population-summary.json` | 257 | `3478fce8d30689865529b2eeb7b42b9b5e7ae20e6310a19ed83075ce52b7effc` |
| `frozen/population-unresolved.json` | 11786 | `0158db5afb4b6143fe7fc0f0c0a9143c08dbfb91fea502987730f0eb063c9533` |

## 列名与字段口径

- `ranking.json` 顶层：`schemaVersion`, `release`, `universities`。
- 单条院校记录字段：`id`(QID 字符串), `names`(`en`/`zh`), `countryCode`, `continent`, `metrics`(`reputation`/`academic`/`financial`/`faculty`/`alumnus`，0–1 浮点，原始精度), `sourceScore`(0–1 浮点), `sourceRank`(整数，源快照名次), `siteRank`(整数，本站名次), `eligibility`(`status`/`ruleVersion`/`reason`/`evidence`/`quality`)。
- `eligibility.quality`：`hasName`, `hasDescription`, `hasWebsite`, `hasCountry`, `hasResearchActivity`（布尔）。
- `manifest.selection`：`policy`, `ruleVersion`, `limit`, `eligibleCount`, `qualityPassedCount`, `rejectedCount`, `quarantinedCount`, `qualityFailedCount`, `belowCutoffCount`。
- `quality.json` 顶层：`release`, `sourceSnapshot`, `sourceRows`, `sourceUniversities`, `includedUniversities`, `excluded`, `collapsedDuplicates`, `selection`, `admissionDecisions`, `qualityFailures`, `selectedIds`, `siteRankPolicy`, `sourceRankPolicy`, `customRankPolicy`。
- 学科榜单文件（如 `subjects/subject-1.json`）：`release`, `name`, `source`(`legacy-2025`), `scope`(`mapped-universities-top-2000`), `rows`(`{id, rank, score}`，score 0–100，rank 1–2000)。

> 说明：release 目录内学科 JSON 未逐文件复制到 `frozen/`（20 个文件、体量较大）；校验工具通过 `manifest.subjects` 与本地学科目录元数据只读核对版本。学科原始分数属于旧版 2025 来源，见 `docs/scoring_dependencies.md` 的缺口章节。
