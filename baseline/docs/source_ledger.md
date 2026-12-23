# 数据来源台账（阶段 0 交付之一）

依据 `UniRank-design-v2-20261218.md` 第 7 阶段 0「数据来源台账」与第 2 节「现有资料还在哪里」。本节为 2026-12-18 离线只读核对结果；**文件存在不能证明已自动更新或参与计分**（设计计划书第 2 节原话）。本次未联网、未改任何源文件或其他工作区。

## 一、冻结基线来源（本次千校榜的直接输入）

| 逻辑来源 | 原始只读路径 | 冻结副本 | 版本标识 | SHA256 | 字段口径 |
| --- | --- | --- | --- | --- | --- |
| 千校榜 | `public/data/catalog-20260913T072051Z/ranking.json` | `baseline/frozen/ranking.json` | release `catalog-20260913T072051Z`（2026-09-13T07:20:51Z），schema `1.0.0` | `237125ea…f579b5`（959178 B） | 顶层 `schemaVersion/release/universities`；记录 `id`(QID)、`names{en,zh}`、`countryCode`、`continent`、`metrics{reputation,academic,financial,faculty,alumnus}`(0–1)、`sourceScore`(0–1)、`sourceRank`(int)、`siteRank`(int)、`eligibility{status,ruleVersion,reason,evidence,quality{5 布尔}}` |
| 版本清单 | `public/data/catalog-20260913T072051Z/manifest.json` | `baseline/frozen/manifest.json` | 同上；`sourceSnapshot=20251201`；`status=provisional` | `3a474af4…b5d3`（163428 B） | `selection` 9 字段（policy/ruleVersion/limit/eligibleCount/qualityPassedCount/rejectedCount/quarantinedCount/qualityFailedCount/belowCutoffCount）、`subjects`(20)、`files`(1021) |
| 质量报告 | `reports/catalog-20260913T072051Z/quality.json` | `baseline/frozen/quality.json` | 同上 | `5cfb41fe…af0e1dd`（6256784 B） | `sourceRows=16149`、`sourceUniversities=16133`、`excluded`(1)、`collapsedDuplicates`(12)、`admissionDecisions`(16132，带 `sourceRank`)、`qualityFailures`(859，带 `sourceRank`)、`selectedIds`(1000)、三条 rank policy |
| 版本指针 | `src/data/release.json` | `baseline/frozen/release-pointer.json` | `sample-20260913T072051Z` | `b670f663…f5bd`（38 B） | 单字段 `release`；命名前缀与数据目录 `catalog-` 不一致，日期一致，已登记 |
| 师生缺口汇总 | `reports/.../population-backfill/summary.json` | `baseline/frozen/population-summary.json` | 2026-09-13 批次 | `3478fce8…52b7effc`（257 B） | `initialMissing{students,faculty}`、`directFilled`、`facultyMissingWithTHEEstimate`、`historicalInstitutionsAmongMissing`、`remainingDirectMissing`、`rankingChanged` |
| 师生缺口明细 | `reports/.../population-backfill/unresolved.json` | `baseline/frozen/population-unresolved.json` | 同上 | `0158db5a…c08dbfb`（11786 B） | 79 条：`id/name/fields/reason/hasSameSourceTHEEstimate` |

完整 SHA256 与行数见 `baseline/FROZEN.md`；工具每次运行会重算哈希并写入 `baseline/reports/baseline_diff.json → freeze.files[*]`。

## 二、对照设计计划书第 2 节的来源盘点

下表标记各来源在阶段 0 的核实状态。阶段 0 只以「现有稳定版千校榜」为输入，其余来源仅登记位置与边界，**未据此联网抓取、未参与本次复算**。

| 设计计划书第 2 节来源 | 本机已见位置（只读） | 阶段 0 状态 |
| --- | --- | --- |
| Wikidata / Wikipedia（候选并集、百科抽取、PageRank、校友、综合分 Parquet） | 229 `UniDataPipeline/dist/`；前端 `public/data/.../ranking.json`、`manifest.json` | 仅用已导出的千校结果复算；原始 Parquet/抽取未离线核对 |
| OpenAlex / Nature Index link 表 | 229 `dist/` 两类 link 表；`data/2025/` 两期 institution-outputs CSV | 未离线核对；机构映射与评分依赖待后续批次登记 |
| 美国教育部（NCES） | 229 `dist/us_nces` 映射、`data/` 下 MERGED2023_24_PP.csv 等 | 前端 `data:supplements` 已读本地资料；本次不在千校复算范围 |
| THE / 英国 HESA | 229 `data/2025/` THE 2025 JSON、HESA 表 1 ZIP；`dist/` THE 对照 | 仅经 `population-backfill` 间接出现（50 条 THE 教师估算）；HESA 用途待核 |
| 国内数据（百度百科/高考/捐赠） | 229 `dist/` 对照、`data/2025/` 捐赠表 | 未离线核对，身份映射与授权待盘点 |
| PostgreSQL `dev.university_statistics_and_scores` 等 | 229 数据库；`scripts/remote_catalog.py` 记录导出行为 | 五维 `*_score`/`total_score`/`rank` 由此导出；本次只有结果值，缺原始分母与完整评分代码 |
| 师生补全 | 229 `dist/university_population_backfill_20260913.parquet`、`scripts/population-backfill-20260913/`；前端 `data:population` | 已冻结 summary/unresolved；教师 82、学生 14 原始缺口，79 条待核，排名未重算 |
| 图片与正文 | `dev.entity_images`、本地 S3、Wikimedia；前端 `data:media/content/polish/supplements` | 明确排除：不碰相册/图片/媒体目录与新闻工作区 |
| 官网与新闻 | 当前核对范围内未确认持续运行服务 | 明确排除：不改 `uni-news-api`/`uni-news-feed`/`uni-news-ui` |

## 三、边界与缺口

- 来源台账只覆盖冻结快照内可见字段；上游自动获取方式、许可范围、完整评分代码、生产部署环境均未核实，按设计计划书第 7 节末段「实施前逐项登记」。
- 备选只读来源 `192.168.1.229:/home/ider/workspace/UniDataPipeline/dist/` 未使用，因为仓库内已含同版本导出。
- 未使用样本权重代替生产规则；`sourceScore` 权重 25/50/10/5/10 来自仓库代码与数据契约，见 `docs/scoring_dependencies.md`。
