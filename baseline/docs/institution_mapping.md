# 机构映射（阶段 0 交付之一）

依据 `UniRank-design-v2-20261218.md` 第 7 阶段 0「机构映射」。本说明把千校榜中的机构标识、来源名次、本站名次、重复折叠、冲突排除和师生缺口串成一条可追溯链。映射以 **QID 为唯一身份键**，不做名称模糊匹配，不推断未收录实体。

## 一、映射链

```
源快照 20251201（sourceRank 1..N）
   ├─ 分数冲突隔离：Q859363（不进入榜单）
   ├─ 12 组完全同分重复折叠：保留最小 sourceRank，其余来源名次被合并
   ├─ 身份/资料过滤：quarantined 5319、rejected 258、qualityFailed 859
   └─ 按 sourceScore 截取 Top 1000 → 收录集合
         └─ siteRank = 收录集合内按 round(sourceScore*1e12) + QID 稳定排序的竞争名次
```

机器可读台账：`baseline/reports/institution_mapping.csv`（1,105 行，`record_type` 四类）：

| record_type | 行数 | 含义 |
| --- | --- | --- |
| `selected` | 1,000 | QID ↔ `sourceRank` ↔ `siteRank` ↔ `sourceScore` ↔ 收录状态 |
| `collapsed` | 25 | 12 组折叠重复的全部来源名次（13 个被合并 + 12 个保留），`retained_rank` 指向保留名次 |
| `excluded` | 1 | 冲突排除 `Q859363`，`source_rank` 为其 4 个原始名次 |
| `gap` | 79 | 师生缺口记录，`fields`/`reason`/`the_estimate`/`name` |

该 CSV 由 `baseline/tools/verify_baseline.py` 每次运行重新生成，输入为 `baseline/frozen/` 三份快照，离线可复现。

## 二、12 组折叠重复（QID ↔ 来源名次 ↔ 保留名次）

来源名次与总分完全相同、只展示一次；保留最小来源名次，故来源名次出现间隔。

| # | QID | 原始来源名次 | 保留名次 |
| --- | --- | --- | --- |
| 1 | Q2661844 | 587, 588 | 587 |
| 2 | Q1340164 | 2611, 2612 | 2611 |
| 3 | Q4750355 | 5619, 5620, 5621 | 5619 |
| 4 | Q829449 | 1052, 1053 | 1052 |
| 5 | Q4806490 | 2868, 2869 | 2868 |
| 6 | Q287072 | 1799, 1800 | 1799 |
| 7 | Q1060621 | 710, 711 | 710 |
| 8 | Q2698482 | 2910, 2911 | 2910 |
| 9 | Q2471216 | 361, 362 | 361 |
| 10 | Q835972 | 3089, 3090 | 3089 |
| 11 | Q590201 | 3656, 3657 | 3656 |
| 12 | Q2983711 | 1928, 1929 | 1928 |

证据位置：`baseline/frozen/quality.json → collapsedDuplicates[0..11]`（表中 QID 为组标识）。

## 三、冲突排除 Q859363（Sciences Po）

`quality.excluded[0]`，原因 `conflicting-or-invalid-scores`：同一 QID 的 4 行记录中 `academic_score` 与 `total_score` 出现两个不同值，未选取任一冲突分数，完整原始行保留在报告。

| 来源名次 | academic_score | total_score |
| --- | --- | --- |
| 546 | 0.16079238360846396 | 0.09850315580877056 |
| 547 | 0.16079238360846396 | 0.09850315580877056 |
| 551 | 0.16048407543527485 | 0.098349001722176 |
| 552 | 0.16048407543527485 | 0.098349001722176 |

该 QID **不在** 1,000 条收录集合中；校验工具确认无被排除记录泄漏（`RECORDS_OK`）。

## 四、师生缺口 79 条

证据：`baseline/frozen/population-unresolved.json`（79 行）、`population-summary.json`。

| 维度 | 数量 |
| --- | --- |
| 记录总数 | 79 |
| 缺 `faculty` | 78 |
| 缺 `students` | 10 |
| 原因 `no-unambiguous-direct-count` | 73 |
| 原因 `historical-institution-needs-admission-review`（历史院校） | 6 |
| `hasSameSourceTHEEstimate=true`（同源 THE 估算） | 50 |
| `hasSameSourceTHEEstimate=false` | 29 |

与汇总口径一致：原始输入缺教师 82、学生 14；直接补教师 4、学生 4（7 所）；仍缺教师 78、学生 10（79 条）；50 所有独立 THE 估算，6 所为历史院校；`rankingChanged=false`。样例（完整清单见 CSV 的 `record_type=gap` 行）：

- `Q258464` Trinity College, Dublin — faculty，同源 THE 估算
- `Q1144951` Texas A&M University at Qatar — faculty，无同源估算
- `Q3521052` Andhra University — students + faculty，无同源估算
- 历史院校示例（6 条）原因标记为 `historical-institution-needs-admission-review`

## 五、映射状态与边界

- 1,000 条 `selected` 与质量报告 `selectedIds` 完全一致；QID 均唯一非空（`ID_UNIQUE_OK`/`RECORDS_OK`）。
- `sourceRank` 最大 1,070；1..1070 内的空缺 100% 由折叠重复、Q859363 排除和准入/质量过滤解释（过滤 62 条：51 quarantined / 7 rejected / 4 eligible 但质量失败），无未解释空缺（`SOURCE_RANK_OK`）。
- `siteRank` 1..1,000 无并列、无逆序（`SITE_RANK_OK`）。
- 师资异常未重算：补齐人数不解决师资分值过低（归一化范围、异常分母、院校系统混用、既有口径错误），估算不写入 `faculty_count`；此处只登记映射与缺口，不冒充已验证结论。
