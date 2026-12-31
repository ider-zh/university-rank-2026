# 高考相关数据输入盘点（事项：中国高校分省高考录取分数线）

盘点时间：2026-12-18（UTC）。范围：本地工作区 `gaokao-cn` 与只读 SSH 主机 229（`ider@192.168.1.229`）。
229 上只执行 `ls` / `sha256sum` / `find` / `SELECT` 只读操作，未修改任何文件；本地副本保存在 `data/gaokao-cn/inventory-229/`，哈希逐一复核一致。

## 结论先行

- 本地仓库**没有**任何「分省高考录取分数线」输入；`docs/rankings-and-infobox.md:43` 明确高考不在当前补齐范围，`docs/research-2026-09-13.md:61` 只记录 229 上存在「高考链接 / 统计 Parquet」。
- 229 上所谓「高考统计」是**招生人数 + 坐标**，不是录取分数线；高考网数据库里虽有分省分数 JSONB 字段，但它是**第三方 2025 年及以前**的数据，既未导出到网站，也不是省级考试院官方发布，本任务**不将其作为官方数据导入**。
- 「高绩高校捐赠收入」是**捐赠收入**表，不是学校总收入，也不是录取分数；只用于身份/财务口径辨析，未导入。

## 1. 本地工作区

| 路径 | 版本/年份 | 内容 | 判定 |
| --- | --- | --- | --- |
| `public/data/catalog-20260913T072051Z/ranking.json` | catalog-20260913T072051Z | 1000 校，其中中国内地 25 所（QID + 中英文名 + 官网） | 身份基准（QID 映射用） |
| `scripts/remote_catalog.py`、`scripts/remote_export.py` | — | 网站导出逻辑；只读 `university_final_scores_20251201` / `link_openalex` / `candidate_data_union`，**不读取**高考/百科 Parquet | 证实高考数据未进入当前榜单 |
| `docs/rankings-and-infobox.md:43` | — | 「其他课程、高考、NCES 等模块不属于本次补齐范围」 | 范围说明 |
| `docs/research-2026-09-13.md:61` | 快照 20251201 | 「高考链接 / 统计 Parquet 各 983 个唯一大学 ID」 | 仅记录规模 |

本地**无**录取分数数据文件、无导入/校验脚本（本任务新增的除外）。

## 2. 229 主机文件（只读盘点）

| 229 路径 | 大小 | SHA256 | 年份/版本 | 字段 | 来源/许可说明 | 分类 |
| --- | --- | --- | --- | --- | --- | --- |
| `/home/ider/workspace/UniDataPipeline/dist/gaokao_cn_stats_20251201.parquet` | 37K | `af0cb434852a104bfd99401d75bd49bc17864e5c331feb033675a2343cfe70e6` | 快照 20251201；招生数用 2022–2025 特招计划 | `entity_id, school_id, title, enroll_count, coordinate`；983 行 | 高考网 API；第三方聚合，非省考试院官方；无许可文件 | 已确认导出行为（`setp_05_stastic_gaokao_cn.py`）但不是分数线 |
| `dist/university_link_gaokao_cn_20251201.parquet` | 16K | `262070c7609594f7f39e7e220c74432d58f3c368344910cb62731f6faf171ed4` | 20251201 | `entity_id, school_id, title`；983 行 | 高考网校名 ↔ Wikidata 身份映射 | 已确认导出行为（`setp_04_link_gaokao_cn.py`） |
| `dist/university_link_baike_20251201.parquet` | 119K | `d1b90980c70a52bb62287cc6b065aef273ac882c5bf507e31dc3ef70611c9a6f` | 20251201 | `entity_id, lemma_id, title`；5733 行 | 百度百科词条 ↔ Wikidata 身份映射 | 已确认导出行为（`setp_03_link_baidu_baike.py`） |
| `data/dist/gaokao_links_refactored_2025.csv` | 178K | `0e0a15fab40fe00c4de1048675cc437e092d69766d4cffb140313c0ed93b674b` | 2025 | `qid, title_en_wikidata, school_id, title, title_en, confidence` | 身份映射中间产物 | 仅在磁盘发现的输入（本任务用于名称→QID 回退） |
| `data/dist/baike_links_2025.csv` | 346K | `e17eca4049a377fb7e704ce4582e1ed0653aa626122b0ff7805aa7cfc581930b` | 2025 | `qid, title_en_wikidata, title, title_en, confidence` | 百度百科身份映射中间产物 | 仅在磁盘发现的输入 |
| `data/dist/baike_links_refactored_2025.csv` | 778K | `12805d485ba4a783431b9f1cac56e2ffecce68902ce4ce0392fa687646ba2736` | 2025 | `qid, title_en_wikidata, lemma_id, title, title_en, confidence` | 百度百科身份映射中间产物 | 仅在磁盘发现的输入 |
| `data/2025/【高绩数据】中国内地高校捐赠收入（持续更新）.xlsx` | 163K | `be2beb4341cc275963907c3243b682ab363b17a4f9a5356954a50d1facfd01ba` | 2025-07-22 | `学校名称, 学校层次, 收入合计（单位：元）` | 第三方「高绩」捐赠收入榜；**捐赠收入 ≠ 学校总收入** | 仅在磁盘发现的输入；财务口径，未导入 |
| 数据库 `ranking_dev_v1.gaokao_cn_entities.school_province_score` | 2925/3056 行非空 | — | 2020–2025 | `min, filing, proscore, min_section, year, province_id, local_province_name, local_batch_name, local_type_name, zslx_name, special_group, sg_name, sg_info, sg_sxk, diff …`；共 678,577 条 | 由 `gaokao_cn_tasks.py` 从 `static-data.gaokao.cn` API 抓取（年循环 2020–2025）。第三方高考网数据，非省级考试院官方；许可未核实；**未进入网站导出** | 仅在数据库发现的输入；不作为官方数据导入 |
| 数据库 `ranking_dev_v1.gaokao_cn_entities.school_special_score` | 2893/3056 行非空 | — | 2020–2025 | `spname, min, average, min_section, zslx_name, sg_xuanke …` | 同上，专业录取分；第三方 | 仅在数据库发现的输入；未导入 |

## 3. 类别判定

- **已确认的导出行为**：`setp_03/04/05` 三个 marimo notebook 明确写出百科链接、高考网链接、高考网招生数/坐标 Parquet。它们是 229 流水线实际执行过的导出步骤，但**当前网站导出脚本未消费这些文件**。
- **仅在磁盘/数据库发现的输入**：CSV 中间产物、高绩捐赠收入表、数据库 JSONB 分省分数/专业分数。它们存在于 229，但没有对应的网站导出行为，也没有可核验的官方发布链与许可。
- **身份映射 vs 招生 vs 财务**：高考网/百科链接是身份映射；`enroll_count` 是招生计划统计；`school_province_score` 是第三方招生分数；高绩表是财务（捐赠收入）。四者不得混同，尤其不得把捐赠收入当学校总收入。

## 4. 本地副本哈希复核

`data/gaokao-cn/inventory-229/` 下 10 个文件（3 parquet、3 csv、3 notebook、1 xlsx）的 SHA256 与 229 原文件一致；notebook 与 xlsx 的本地哈希分别为：
- `setp_03_link_baidu_baike.py` `45b34fe97cc3c6d22d67d0482d3a863596982f80ee1123df97ae9fedfa144b76`
- `setp_04_link_gaokao_cn.py` `4c0ad9809ec2a272cac4b7548be493f37a36858f1cd4278f5d41af62e72d5a9f`
- `setp_05_stastic_gaokao_cn.py` `d4cf83922626638ecf29f8dc72c5810e9efb6fdfb1cec76177c35e178ffc464f`
- 高绩 xlsx `be2beb4341cc275963907c3243b682ab363b17a4f9a5356954a50d1facfd01ba`
