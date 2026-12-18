# 千校基线校验差异清单

本清单由 `baseline/tools/verify_baseline.py` 离线生成，输入为 `baseline/frozen/` 冻结快照。

## 摘要

- release: `catalog-20260913T072051Z`
- 冻结文件数: 6
- 发现总数: 13（错误 0 / 警告 0 / 信息 13；通过项 7）

## 逐项发现

- **[INFO] freeze `FREEZE_OK`**：冻结版本已记录（release=catalog-20260913T072051Z, 学校数=1000, 文件数=6）
  - 证据位置：frozen/ranking.json release
  - 证据：{"release": "catalog-20260913T072051Z", "sourceSnapshot": "20251201"}

- **[INFO] ids `ID_UNIQUE_OK`**：QID 唯一性校验通过：1000 条记录均有唯一非空 QID
  - 证据位置：ranking.json

- **[INFO] records `RECORDS_OK`**：记录集合校验通过：榜单 1000 条与 selectedIds 1000 条完全一致，无被排除记录泄漏
  - 证据位置：ranking.json

- **[INFO] ranks `SOURCE_RANK_OK`**：sourceRank 空缺已全部解释：折叠重复 12 组、排除 1 条、准入/质量过滤 62 条；最大 sourceRank=1070
  - 证据位置：quality.json

- **[INFO] ranks `SITE_RANK_OK`**：名次校验通过：siteRank 复算一致、与分数排序一致、Top 1000 截断正确
  - 证据位置：ranking.json

- **[INFO] scores `SOURCE_SCORE_OK`**：来源分数校验通过：全部 1000 条 sourceScore ∈ [0,1]，且等于五维指标按默认权重 0.25/0.50/0.10/0.05/0.10 的加权和（容差 1e-9）
  - 证据位置：ranking.json

- **[INFO] scoring `SCORING_DEP_OK`**：评分依赖已记录：sourceScore/siteRank/自定义调权可离线复算；sourceRank、旧学科、师资原始口径为缺口
  - 证据位置：manifest.json selection + quality policies
  - 证据：{"reproducible": ["sourceScore", "siteRank", "customRank"], "gaps": ["metrics.*（五维原始分数）", "sourceRank（源名次）", "subject 学科榜分数/名次", "faculty（师资指标）/ 师生人数"]}

- **[INFO] differences `DIFF_SELECTION_FUNNEL`**：选择漏斗：源行 16149 → 源实体 16133 → 身份通过 10555 → 资料质量通过 9696 → 最终收录 1000；未收录不代表不合格（可能缺资料、范围待确认或低于截取线）
  - 证据位置：quality.json selection
  - 证据：{"sourceRows": 16149, "sourceUniversities": 16133, "selected": 1000}

- **[INFO] differences `DIFF_COLLAPSED_DUPLICATES`**：折叠重复：12 组指标与总分完全一致的重复记录只展示一次，保留最小来源名次；来源名次因此出现间隔，未伪装为正式重发名次
  - 证据位置：quality.json collapsedDuplicates[0..11]
  - 证据：{"groups": [{"id": "Q2661844", "sourceRanks": [587, 588], "retained": 587}, {"id": "Q1340164", "sourceRanks": [2611, 2612], "retained": 2611}, {"id": "Q4750355", "sourceRanks": [5619, 5620, 5621], "retained": 5619}, {"id": "Q829449", "sourceRanks": [1052, 1053], "retained": 1052}, {"id": "Q4806490", "sourceRanks": [2868, 2869], "retained": 2868}, {"id": "Q287072", "sourceRanks": [1799, 1800], "retained": 1799}, {"id": "Q1060621", "sourceRanks": [710, 711], "retained": 710}, {"id": "Q2698482", "sourceRanks": [2910, 2911], "retained": 2910}, {"id": "Q2471216", "sourceRanks": [361, 362], "retaine

- **[INFO] differences `DIFF_EXCLUDED_CONFLICT`**：分数冲突隔离：1 条（Sciences Po Q859363 的 academic_score / total_score 在不同行不一致）；完整原始行保留于质量报告，不选取冲突分数、源数据只读
  - 证据位置：quality.json excluded[0].rows
  - 证据：{"excluded": [{"id": "Q859363", "reason": "conflicting-or-invalid-scores", "ranks": [546, 547, 551, 552]}]}

- **[INFO] differences `DIFF_LEGACY_SUBJECTS`**：旧学科版本：20 个学科榜均为 source=legacy-2025、scope=mapped-universities-top-2000，保留旧版分数(0–100)与名次(1–2000)，不是新综合榜重算结果
  - 证据位置：manifest.json subjects[0..19]
  - 证据：{"sources": [null], "subjects": [{"id": "subject-1", "name": "Art", "count": 854}, {"id": "subject-2", "name": "Biology", "count": 998}, {"id": "subject-3", "name": "Business", "count": 896}, {"id": "subject-4", "name": "Chemistry", "count": 985}, {"id": "subject-5", "name": "Computer science", "count": 990}, {"id": "subject-6", "name": "Economics", "count": 959}, {"id": "subject-7", "name": "Engineering", "count": 966}, {"id": "subject-8", "name": "Engineering disciplines", "count": 734}, {"id": "subject-9", "name": "Environmental science", "count": 880}, {"id": "subject-10", "name": "Geograp

- **[INFO] differences `DIFF_POPULATION_ESTIMATES`**：师资/学生人数缺口：原始评分输入缺学生数 14、缺教师数 82；直接补学生 4、教师 4；50 所有独立 THE 估算、6 所为历史院校；仍缺学生 10、教师 78；rankingChanged=False。估算不写入 faculty_count，前端仍用原始快照
  - 证据位置：population-summary.json summary.json
  - 证据：{"summary": {"schools": 1000, "initialMissing": {"students": 14, "faculty": 82}, "directFilled": {"students": 4, "faculty": 4}, "facultyMissingWithTHEEstimate": 50, "historicalInstitutionsAmongMissing": 6, "remainingDirectMissing": {"students": 10, "faculty": 78}, "rankingChanged": false}}

- **[INFO] differences `DIFF_POPULATION_UNRESOLVED`**：师资异常待核：79 条记录仍缺明确直接人数，原因含无唯一直接来源但存在同源 THE 估算；需合并/停办身份审核，不自动重算排名
  - 证据位置：population-summary.json unresolved.json
  - 证据：{"samples": [{"id": "Q258464", "name": "Trinity College, Dublin", "fields": ["faculty"], "reason": "no-unambiguous-direct-count", "hasSameSourceTHEEstimate": true}, {"id": "Q7418428", "name": "Sanjay Gandhi Post Graduate Institute of Medical Sciences", "fields": ["students"], "reason": "no-unambiguous-direct-count", "hasSameSourceTHEEstimate": false}, {"id": "Q6911272", "name": "Morehouse School of Medicine", "fields": ["faculty"], "reason": "no-unambiguous-direct-count", "hasSameSourceTHEEstimate": false}, {"id": "Q1144951", "name": "Texas A&M University at Qatar", "fields": ["faculty"], "rea

## 评分依赖与缺口

详见 `baseline/docs/scoring_dependencies.md` 与 `baseline/README.md`。
