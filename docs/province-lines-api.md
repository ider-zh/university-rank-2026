# 分省院校线与专业线 · 索引与查询接口

面向 Jack 的交付说明。数据只读，来自已验收的 `gaokao-cn-20261219` 批次 2026 年分区；本工作区不采集、不改批次、不发布。

## 1. 数据范围

- 来源：`gaokao.cn` 第三方聚合录取线，**不是省级考试院投档线**，不得与官方批次线混用。
- 白名单：`%LOCALAPPDATA%\gaokao-cn-run-641aeae75357\accepted-2026.paths`（6,112 条），逐文件核对 `accepted-2026.sha256`。
- 不稳定分区（`status=unstable`）只读 `repair/rows.jsonl`，并要求 `repair/repair.json` 为 `complete` 且 `unique == original_num_found`；不满足即跳过并计数，不做修补。
- 缺失值保留 `null` 与来源 `*_status`，**不补零**。空分区记 `empty`，不算缺页。

## 2. 行的三种粒度

| kind | 含义 | 判定 |
| --- | --- | --- |
| `school` | 院校线（来源未按专业组发布） | `dataset=province` 且 `special_group` 为空或 `group_status=absent` |
| `group` | 专业组线（新高考按组投档，来源标 `院校录取线`） | `dataset=province` 且存在 `special_group` |
| `major` | 专业线，含单专业、专业类、试验班 | `dataset=special` |

`major_form` 只是展示用的派生标签（`experimental` / `category` / `single`），**不改写来源名称**，专业口径仍以 `major.name`、`major_code`、`major_spe_id`、`major_special_id` 原文为准。

匹配键：

- `match_key`：同一年内的精确身份——kind + 校码 + 校区 + 招生省 + 年 + 批次 + 科类 + 招生类型 + 专业组（+ 专业代码/Spe/Special/名称）。
- `compare_key`：去掉年份的身份，供跨年趋势使用；同名同码才算同一序列。

校区不混：`campus` 为来源独立字段，`campus_text` 是来源 `info/remark` 原文，仅作展示，不据此推断或合并校区。

## 3. HTTP 接口

```powershell
python backend/pipelines/admissions/province-lines/serve.py --db .cache/province-lines.sqlite3 --port 8795
```

只允许 GET，其余方法 405。

| 路径 | 说明 |
| --- | --- |
| `/health` | 存活与行数 |
| `/v1/meta` | 批次、覆盖、QID 映射数 |
| `/v1/provinces` | 31 省行数与校数 |
| `/v1/schools?province=33&q=清华` | 校名检索与覆盖 |
| `/v1/school-lines?province=33&school_id=140&batch=本科批&subject=综合` | 院校线/组线 |
| `/v1/major-lines?province=33&school_id=140&major_name=计算机` | 专业线 |
| `/v1/trend?school_id=140&province=33&kind=major` | 历年序列，含 `gaps` |
| `/v1/coverage?school_id=140` 或 `?qid=Q13371` | 分省覆盖与年份区间 |
| `/v1/unmapped` | 无 QID 的学校清单 |
| `/v1/reconcile` | 与验收口径的独立对账 |

通用参数：`qid` `school_id` `province` `year` `batch` `subject` `admission_type` `group` `major_code` `major_name` `kind` `limit`（≤1000）`offset`。

响应：`{"rows":[...],"count":n,"total":N,"truncated":bool}`。

单行结构（节选）：

```json
{
  "kind": "major",
  "major_form": "experimental",
  "school": {"id": 140, "qid": "Q13371", "title": "清华大学", "campus": null},
  "admission": {"province_id": 22, "province": "吉林", "year": 2026,
                "batch_name": "本科批", "subject_category": "物理类",
                "group": "624274", "group_name": "（008）"},
  "major": {"code": "021", "name": "理科试验班（化生类）…", "spe_id": 2734, "special_id": 712082},
  "score_min": {"value": 711, "status": "numeric", "display": "711"},
  "rank_min": {"value": 8, "status": "numeric", "display": "8"},
  "plan_count": {"value": null, "status": "blank"}
}
```

### 缺失值契约

`score_min`、`rank_min`、`plan_count`、`score_max`、`score_average`、`score_proscore`、`diff` 一律 `{value, status}`。`status` 取值沿用采集口径：`numeric` / `zero` / `blank` / `not-applicable` / `suppressed` / `text` / `range`。`value=null` 不等于 0，前端不得显示为 0 或 `-` 之外的推断值。

**专业线缺失时不得用院校线或组线填充**；接口按 kind 分开查询，不提供合并后的“默认线”。

## 4. 历年趋势

`/v1/trend` 按 `compare_key` 归集：

- 只返回实际存在的年份点（`points`），`years` 为有值年份，`gaps` 列出区间内断年，`interpolated` 恒为 `false`。
- `comparable=false` 表示只有单年数据，前端不画趋势线。
- 批次、科类、招生类型、专业组不同即不同序列，不跨口径连线。
- 专业改名或改码会拆成不同序列；`major_name` 变化不会被猜成同一专业。

当前只有 2026 已验收，因此所有序列都是单点；历史年份验收后再跑一次 ingest 即可自动出现趋势，无需改接口。

## 5. 静态导出（供发布）

```powershell
python backend/pipelines/admissions/province-lines/export.py --db .cache/province-lines.sqlite3 --out dist/province-lines
```

产出 `p<省码>.json`、同名 `.json.gz` 与 `manifest.json`（含每文件 SHA-256 与行数）。行结构与接口一致，`schema = province-lines/1`。发布由 Jack 统一执行。

## 6. 对账

`/v1/reconcile` 用 SQL 独立重算，不复用导入计数：

- `actual.school_rows` 应等于验收口径的 159,818（院校 + 组），`actual.major_rows` 应等于 406,027。
- `partitions`：按 `complete` / `repaired` / `empty` 计数，总数应等于 6,112。
- `duplicate_dedup_keys` 必须为 0；`skipped` 必须为 0。
- `per_province` 与采集报告的 31 省表逐省对照，差异为 0 才算通过。

## 7. 已知缺口

- **QID 映射**：本地没有权威 `school_id → QID` 表（旧表仅 438 条，且不能替代）。当前 `qid` 全为 `null`，`/v1/unmapped` 列出全部学校。拿到映射后以 `--qid-map <csv|jsonl>` 重跑 ingest 即可，无需改代码。
- 来源不发布的字段（如多数行没有 `plan_count`）保持 `null`，不估算。
- 2020–2025 尚未验收，不进入索引。
