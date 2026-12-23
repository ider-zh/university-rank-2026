# 交给 Jack：2026 分省院校线／专业线查询键、字段与回执

对应事项 124 的接入部分。数据只读，发布仍由 Jack 统一执行。本文件与 `samples/2026/` 里的真实响应一一对应，`receipt.json` 绑定白名单、计数与对账结果。

## 一、读取口径（逐条对应）

| 要求 | 实现 |
| --- | --- |
| 先读 `audit-2026b.json` | 已读：`ok=true`、`seen=6112`、`complete=5440`、`empty=582`、`repaired=90`、`rows=565845`、`duplicate_keys=0`、`field_errors=0` |
| 只取 `parts/{province,special}/school-*/year-2026` | 以 `accepted-2026.paths` 6,112 条白名单为准，逐文件比对 `accepted-2026.sha256` |
| `complete`/`empty` 读同层 `rows.jsonl` | 是 |
| 90 个 unstable 只读 `repair/rows.jsonl`，要求 `repair.json` 为 `complete` 且 `unique=original_num_found` | 是；不满足即跳过并计数（本次 0 跳过） |
| `schools.csv` 3,056 校名册 | 已核对：索引 2,810 校全部在册，校名 100% 一致；246 校 2026 无任何记录 |
| `verify-hist-final.entities.jsonl` 只取 `source=baseline` 3,056 条 | 已确认 3,056 baseline / 858 legacy；`entity_id` 等于 `school_id`，**未用于建键** |
| 不读整批聚合、`audit-final.json`、历史分区、动态状态 | 未读 |
| 招生省用 `admission_province_id` | 是；`province_id`（院校所在地）另存，不混用 |
| `school_id` 不等于 QID | 是；`qid` 独立字段，当前为空 |

## 二、查询键

一行一条线，三种粒度共表，用 `kind` 区分。

`match_key`（年内精确身份，全年唯一）：

```
kind|school_id|campus|admission_province_id|year|batch_name|subject_category|admission_type|special_group
    [|major_code|major_spe_id|major_special_id|major_name]   # 仅 kind=major
```

`compare_key`（跨年可比身份）：上式中去掉 `year`，专业侧用 `major_code + major_name` 而不是 spe/special id（这两个 id 逐年变动）。

约束：

- 唯一性以来源 `dedup_key` 保证，本批重复 0。
- 专业组不作单专业展开；`special_group` 为空且 `group_status=absent` 时 `kind=school`。
- 校区不合并：`campus` 只取来源独立字段；`campus_text` 是 `info/remark` 原文，仅展示。
- 专业类、试验班保留原 `major_name` 与 `major_code`；`major_form` 只是展示标签。

## 三、接口字段

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `kind` | `school`/`group`/`major` | 院校线／专业组线／专业线 |
| `major_form` | `single`/`category`/`experimental`/null | 仅展示标签，不改口径 |
| `school.id` / `.qid` / `.title` / `.province` / `.campus` / `.campus_text` | | `qid` 当前 null |
| `admission.province_id` / `.province` / `.year` / `.batch_id` / `.batch_name` / `.subject_category` / `.admission_type` / `.group` / `.group_name` / `.group_subject` | | 批次与科类均保留来源原文；专业线的 `batch_id` 多为 null，属来源缺失 |
| `major.code` / `.name` / `.spe_id` / `.special_id` | | 仅 `kind=major` |
| `line_type` | string | 来源线别（院校录取线／专业录取线） |
| `score_min` / `rank_min` / `plan_count` / `score_max` / `score_average` / `score_proscore` / `diff` | `{value, status, display?}` | `value` 可空；`status` 沿用来源 |
| `source_record_id` / `match_key` / `compare_key` | string | 追溯与关联 |

状态取值：`numeric` / `zero` / `blank` / `not-applicable` / `suppressed` / `text` / `range`。`value=null` 不是 0；前端按 `status` 决定显示“未公布／不适用／—”。

本批实况：`score_min` 全部 `numeric`（无 0、无空）；`plan_count` 绝大多数 `blank`；`rank_min` 有 `numeric` 与 `blank` 两种。

## 四、接口

`serve.py` 监听 `127.0.0.1:8795`，只读、只允许 GET。

| 路径 | 用途 |
| --- | --- |
| `/v1/school-lines?province=&school_id=`或`qid=&year=&batch=&subject=&admission_type=&group=` | 01 筛选表格 |
| `/v1/major-lines?...&major_name=&major_code=` | 07 专业检索 |
| `/v1/trend?school_id=&province=&kind=` | 03 历年趋势 |
| `/v1/schools?province=&q=`、`/v1/provinces`、`/v1/coverage`、`/v1/unmapped`、`/v1/reconcile` | 检索、覆盖、映射缺口、对账 |

静态快照：`dist/province-lines/p<省码>.json`（+.gz）+ `manifest.json`，行结构与接口一致，`schema=province-lines/1`。

## 五、校验回执

`receipt.json` 摘要：

- 白名单 5 个 SHA-256 与 `2ee7774` 记录一致，6,112 文件逐字节通过。
- 分区 5,440 complete + 582 empty + 90 repaired = 6,112。
- 行数 565,845 = 34,212 院校线 + 125,606 专业组线 + 406,027 专业线。
- 覆盖：院校侧 159,818 行 / 2,809 校；专业侧 406,027 行 / 2,721 校；有任一记录 2,810 校。
- 对账：31 省逐省行数差异 0；抽 20 校 3,858 行回读源文件，字段不一致 0；重复键 0。
- 映射：`qid` 已映射 0，未匹配 2,810。

## 六、真实样例

| 文件 | 查询 | 看点 |
| --- | --- | --- |
| `school-lines.json` | `school_id=140&province=33` | 清华 浙江 普通类一段 综合，院校线 700 分、位次 80 |
| `group-lines.json` | `school_id=140&province=46` | 海南按专业组发布，`kind=group`，组 779804 为 879 分 |
| `major-lines.json` | `school_id=140&province=22&limit=2` | 吉林专业线，试验班 `major_form=experimental`，`plan_count` 为 `blank` |
| `trend.json` | `school_id=140&province=33&kind=major` | 单年序列：`years=[2026]`、`gaps=[]`、`comparable=false` |
| `coverage.json` | `school_id=140` | 清华 2026 在 24 个招生省有记录，各省院校/专业行数 |
| `unmapped-sample.json` | `limit=5` | 未匹配 QID 的学校样例，总数 2,810 |
| `reconcile.json` | — | 总量、分区、逐省、抽样结果 |

## 七、专业组关联（六键左连，实测）

键：`school_id + admission_province_id + year + batch_name + subject_category + special_group(非空)`。另核 `group_name`、`group_subject`、`admission_type`。**不能只按组号**，也不做模糊推断。

| 结果 | 行数 | 处理 |
|---|---|---|
| `linked` 严格同类型且唯一 | 12,777 | 挂组线 |
| `group_only` 类型为横线且组唯一 | 170,625 | 只挂组，不给专业补类型 |
| `ambiguous` 类型横线且多候选 | 745 | 不挂，保留原行 |
| `type_mismatch` 类型不符 | 6,672 | 不挂，保留原行 |
| `no_candidate` 有组键无组线 | 618 | 不挂 |
| `no_group` 无组 | 214,590 | 不挂 |
| 合计 | 406,027 | 丢行 0 |

正例：`140` 吉林 2026 本科批 物理类 组 `624274`（008）组线 696/53，专业 `026` 计算机类 707/12 → `linked`。
反例：`1047` 河南 2026 本科批 物理 组 `755569`（102）护理 486、普通 488，专业 `04` 生物技术 493 招生类型为空 → `ambiguous`/不挂，**不得**猜测挂组。

## 八、限制

- QID 未接入：本地无权威 `school_id → QID` 表，`qid` 全空，`/v1/unmapped` 为全量 2,810。按 `school_id` 的筛选与检索不受影响。校名完全相等不算证据，`qid_candidates.py` 只产出待核清单（`reports/qid-candidates-2026.json`），需权威标识另一端才能确认。
- 只有 2026：2020–2025 未验收，趋势均为单点，不做插值。
- `plan_count` 多为空，属来源缺失，不估算；专业侧计划数全空，`raw.num` 无官方计划口径，前端不标"计划数"。
- 校区：来源无独立 `campus` 字段，校区体现在 `school_title`/`raw.name` 文本，不做合并。
- 未采集、未改批次目录、未发布。
