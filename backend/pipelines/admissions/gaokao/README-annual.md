# gaokao-cn 2020–2026 年度处理与接入（229 规范目录与 PG）

## 1. 数据来源与定位
- 第三方批次 `gaokao-cn-20261219`（脚本 `gaokao_cn_full.py` 于 2026-12-19 在 230 直接从 `api.zjzw.cn` / gaokao.cn 接口抓取）：3,056 所中国高校、31 个省级招生地、2020–2026 年，42,784 个分区（province + special），810,301 条院校录取线 + 3,789,629 条专业录取线，failed=0。
- **该批次不在 227 PG**。227 PG（`postgres-db-1` / `university_rank`）仅存有旧实体表 `ranking_dev_v1.gaokao_cn_entities`（3,056 行，导出为对比基线 `baseline.jsonl`）、`university_rank_2025.ranking_data_v1.gaokao_cn_entities`（导出为 `legacy.jsonl`）、`dev.gaokao_cn_school_raw_data`（3,046 行）和 2025-06 版 438 对链接表 `dev.university_gaokao_cn_school_link`。
- 处理与原始/中间数据的主存储已迁至 **229 NVMe** 规范共用目录：`/data/unirank/state/gaokao-cn/`（与其他工作流共同位于 `/data/unirank/state` 下，便于统一资源盘点）。

## 2. 229 规范目录布局
- `raw/run-20261219/`：原始批次镜像（含 `accepted-<Y>.paths/.sha256`、`schools.csv`、审计文件、`baseline.jsonl`、`legacy.jsonl`、`full/batches/...` 与 `full/cache`）。`transfer-status/year-<Y>-sha256.json` 与 `year-<Y>.complete` 为 6,112 个白名单 `rows.jsonl` 全量 SHA-256 复核记录。
- `processed/gaokao-<Y>/`：网站快照格式年度分片（含 `index.json`、`school-provinces.json`、分片 JSON 与 `annual-report.json`）。
- `processed/annual-ledger.json`：按年幂等台账（指纹由构建器版本、年份、白名单、哈希清单与名册 SHA 计算）。
- `official/`：官方 2026 投档线原始文件、来源批次清单及在 229 复现的 `versions/v1-2026-batch{1,2,3}`（10 省 98,904 行，`gaokao_validate.py --rerun-import` 全部 PASS 且重跑哈希一致）。
- `app/`：自包含代码目录与独立 `.venv`（位于 `../.venv`），`reference/site-e10cee0a/` 为线上参考快照副本。

## 3. 按年度只处理一次与 PG 装载
- 年度构建：
  ```bash
  cd /data/unirank/state/gaokao-cn/app
  node backend/pipelines/admissions/gaokao/build-annual.mjs \
    --root /data/unirank/state/gaokao-cn/raw/run-20261219 \
    --processed-root /data/unirank/state/gaokao-cn/processed \
    --years 2025,2026 --compare-ref /data/unirank/state/gaokao-cn/reference/site-e10cee0a/public/data
  ```
  同指纹直接跳过；输入变化需显式 `--force`。2025、2026 已实测与线上分片逐字段 100% 一致。
- PG 装载（229 本地容器 `postgres-gpc-db-1`，独立库 `unirank_gaokao`，不影响其他数据库）：
  ```bash
  python3 /data/unirank/state/gaokao-cn/app/scripts/pg_load_annual.py <YEAR> [<YEAR>...]
  ```
  每年在单个事务内写入，由 `gaokao.annual_run`（year 主键 + fingerprint）保证同年同输入不重复处理。
- 表结构：
  - `gaokao.school`：3,056 校名册 `school_id -> title, qid (CSV2450 共 2,450 校), site_qid (线上 verified gaokao-links 共 27 对)`。
  - `gaokao.site_university`：当前线上 `ranking.json` 1,000 所学校（含 `rank`、中英文名、`country_code`）。
  - `gaokao.institution_<Y>` / `gaokao.major_<Y>`：对应年度院校线 / 专业线（含 `admission_province_id`）。
  - `gaokao_official.toudang_2026`：官方省投档线独立表（含 `line_type` 严格区分投档线/省控线/特殊招生），**不与第三方录取线表混用**。

关联示例：
```sql
SELECT u.qid, u.zh_name, u.rank AS site_rank, count(i.*) AS inst_2025
FROM gaokao.school s
JOIN gaokao.site_university u ON u.qid = s.qid
JOIN gaokao.institution_2025 i ON i.school_id = s.school_id
GROUP BY u.qid, u.zh_name, u.rank;
```

## 4. 网站查询入口与发布边界
- 网站查询入口模型（已在生产前端 `AdmissionProfile` 实现）：访问 `/zh/university/?school=<school_id>` 时，若命中 `src/data/gaokao-links.json` 的 verified link 则跳转 `/zh/university/<qid>` 详情页分数线模块，否则直接以 `school_id` 渲染分数线查询页。`scanSchools` 强制要求每个 link 的 `qid` 在当前 `ranking.json`（1,000 校）且 `countryCode` 为 CN/HK，因此当前可挂详情页的 verified link 上限就是 27 对（25 内地 + 2 香港）；其余 2,858 校通过 `?school=<school_id>` 独立入口查询，不能写入不存在的 QID 链接（会 404 且过不了校验）。
- 本分支已将 `site-project.mjs` / `schools.mjs` 改为从快照文件中动态发现 gaokao 年份（默认仍为 `[2025, 2026]`），前端 `Catalog` 按年份动态读取，无硬编码年份列表。
- **上线红线**：非 alumni 的 site 快照发布必须有外部签名的 `approval.json`（绑定 manifest 哈希、`UNIRANK_SITE_APPROVAL` 匹配且 `review=rights='approved'`）。本轮未伪造审批、未改线上激活指针；2021–2024 分片已在 229 就绪，上线需正式 site 审批签发。官方省投档线接入线上展示属于新模块数据源，同样需单独发布审批且不能与第三方 `line_type` 混淆。

## 5. 已知数据缺口
- 2020 年：6,112/6,112 白名单分区在源接口即为空（`empty`, `num_found=0`），非抓取失败。
- 官方 2026 省投档线已覆盖 10 省（98,904 行，其中高校实际录取线=0）；其余 21 省：9 省官方 URL 已核验可直接写解析器（天津、山西、内蒙古、安徽、江西、湖北、广西、贵州、新疆），9 省仅核验到省控线（吉林、福建、四川、云南、西藏、陕西、甘肃需登录、青海、宁夏），3 省受阻/未定位（河南 412、湖南 robots SSL、重庆首页 200 未定位投档线文件）。
