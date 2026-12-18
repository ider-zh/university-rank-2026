# 评分依赖说明（阶段 0）

冻结版本：`catalog-20260913T072051Z`，源快照 `20251201`，状态 `provisional`，收录 1,000 所。
本说明区分「可离线复算」与「缺口」。可复算列的口径已用冻结数据实测验证（见 `baseline_diff.md` / `baseline_diff.json`）。

## 一、可复算列

| 列 | 是否可复算 | 计算口径 / 公式 | 依赖字段 | 方法版本依据 |
| --- | --- | --- | --- | --- |
| `sourceScore` | 是 | `sourceScore = reputation*0.25 + academic*0.50 + financial*0.10 + faculty*0.05 + alumnus*0.10`（容差 1e-9） | `metrics.reputation/academic/financial/faculty/alumnus`、`DEFAULT_WEIGHTS` | `src/lib/ranking.mjs: DEFAULT_WEIGHTS`（百分比 25/50/10/5/10）；`docs/data-contract.md`「默认权重 0.25/0.50/0.10/0.05/0.10」 |
| `siteRank` | 是 | 先按 `tie_key = round(sourceScore*1e12)` 降序、`id` 升序排序，再取竞争名次（1、1、3）；保留 12 位小数后再比较 | `sourceScore`、`id` | `src/lib/ranking.mjs: rankUniversities`；`quality.siteRankPolicy = eligible-quality-passed-source-score-rounded-12-competition-top-1000-stable-id-cutoff` |
| 自定义调权名次（前端） | 是 | `score = Σ metrics[k] * normalizedWeight[k]`；`tie_key = round(score*1e12)`，竞争名次；不改变收录集合 | `metrics.*`、用户权重 | `src/lib/ranking.mjs: normalizeWeights + rankUniversities`；`quality.customRankPolicy = weighted-sum-competition-ties-rounded-to-12-decimals-before-ranking` |
| `eligibility.quality` 等布尔字段 | 是（仅核对存在性/取值） | 五个布尔量：`hasName/hasDescription/hasWebsite/hasCountry/hasResearchActivity` | `eligibility.quality.*` | `docs/admission.md` 第 4 步 |

实测：`sourceScore` 对全部 1,000 条与加权和最大偏差 5.6e-17；`siteRank` 按上述规则复算 0 条不一致；`siteRank` 与 `sourceScore` 排序 0 处逆序；Top 1000 截断正确。

## 二、无法离线复算的列（缺口）

| 列 / 项 | 缺口说明 | 缺什么才能复算 | 证据位置 |
| --- | --- | --- | --- |
| `metrics.*` 五维原始分数 | 由上游 UniDataPipeline 从 `20251201` 快照归一化生成（分数单位 0–1）。仓库仅含结果值，不含原始来源分数与归一化分母；旧数据 log1p 映射尚未定稿。 | 完整评分代码、归一化分母/区间、各来源原始分数、归一化与 log1p 版本 | `scripts/remote_catalog.py`（`score[m+"_score"]`、`METRICS`）；`docs/data-contract.md`「旧数据的 log1p 映射…尚未定稿」 |
| `sourceRank` 源名次 | 源快照名次原样保留，相同指标重复组合并后取最小来源名次；不在收录集内重排。 | 上游完整排名表（1..N）与合并规则的代码/数据 | `quality.sourceRankPolicy`；`docs/admission.md`「来源分数与来源名次不改写」 |
| 20 个旧学科榜 `rows[].score/rank` | 20 个学科文件均标注 `source=legacy-2025`、`scope=mapped-universities-top-2000`，分数 0–100、名次 1–2000。属旧版 2025 来源，不是新综合榜重算结果。 | 2025 原始学科评分明细、版本说明、与当前收录集合的映射依据 | `manifest.subjects`；`public/data/catalog-20260913T072051Z/subjects/subject-1.json` |
| `faculty`（师资指标）与师生人数 | 原始评分输入缺教师数 82 所、学生数 14 所；直接补学生 4、教师 4；50 所有独立 THE 估算、6 所为历史院校；仍缺学生 10、教师 78。师资分值过低涉及归一化范围、异常分母、院校系统混用和既有口径错误；补齐少量人数不能解决，需独立修复与排名回归。估算不写入 `faculty_count`，前端仍用原始快照。 | 师资分值原始分母与归一化口径、异常分母清单、THE 估算原始记录、院校系统拆分规则、历史院校身份审核结论 | `docs/population-backfill.md` 第 31–53 行；`reports/.../population-backfill/summary.json`、`unresolved.json`、`overlay.json` |

### 缺口对本次放行的影响

- 阶段 0 的「重现当前千校及来源分数」已完成：`sourceScore`、`siteRank` 可离线逐条复算且全部一致。
- 「说明所有差异」已完成并逐项列示（选择漏斗、12 组折叠重复、1 组分数冲突隔离、sourceRank 空缺解释、旧学科版本、师资/历史估算），详见 `baseline_diff.md`。
- 「核实旧学科版本、历史估算和师资异常」已完成**核实其存在与口径边界**；这些列的原始依据不在本仓库/冻结数据内，无法离线复算，按阶段 0 要求明确列为缺口，不冒充已验证结论。
