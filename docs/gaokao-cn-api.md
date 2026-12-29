# gaokao.cn 院校 / 专业分数线接口与落地契约（2026-12 校正版）

> 本文替换旧版中的错误口径。旧版把 `province_id` 当招生省、请求带 `e_sort`、样本写 30 省、全量按 2450 校、静态路径写 `schoolspecialindex`，均已作废。旧 `scripts/gaokao_cn_api.py` 已移除，不再作为全量入口；历史探测结果保留在 `reports/gaokao-cn/api/`。
>
> 批次 `gaokao-cn-20261219` 已于 2026-12-20 12:49（CST）完成全量采集，3056 校、2020–2026 两类共 42,784 个分区，逐年验收均为 6,112/6,112；最终核对以 `reports/gaokao-cn/dispatch-20261219.md` 为准。

## 1. 来源与边界

- 数据源：中国教育在线 / 掌上高考 `gaokao.cn` 的公开 JSON API，实际域名为 `api.zjzw.cn`。
- 两类数据：
  - 院校分数线：`apidata/api/gk/score/province`
  - 专业分数线：`apidata/api/gk/score/special`
- 这是第三方聚合的“院校/专业录取线”，**不是省级考试院投档线**，不得用各省投档线替代，也不得与官方批次、线上排名混同。
- 只做公开 GET；不登录、不携带 Cookie、不绕过签名/访问控制；逐页缓存、限速、退避、可续跑。
- 当前全量入口：`backend/pipelines/admissions/gaokao_cn_full.py`。离线验收：`backend/pipelines/admissions/gaokao_cn_verify.py`。

## 2. 请求与分页

### 2.1 稳定请求

```text
https://api.zjzw.cn/web/api/?page=1&school_id=140&size=20&uri=apidata%2Fapi%2Fgk%2Fscore%2Fprovince&year=2026
https://api.zjzw.cn/web/api/?page=1&school_id=140&size=20&uri=apidata%2Fapi%2Fgk%2Fscore%2Fspecial&year=2026
```

| 参数 | 说明 |
|---|---|
| `uri` | 两类数据集固定值 |
| `school_id` | gaokao.cn 学校代码；全量名册由外部 CSV 提供 |
| `page` | 从 1 开始 |
| `size` | 正常 20；`>20` 会退化，不能放大 |
| `year` | 2020–2026；全量按 2026→2020 |
| `local_province_id` | 普通全量不传，一次分页覆盖全国；仅在 `--repair-unstable` 修复 unstable 分区时按 11–65 逐省追加 |
| `e_sort` / `e_sorttype` | **不传**。采用无排序请求，但必须以逐页 `numFound/items/unique/keys` 验证；不稳定分区不得当完整 |

### 2.2 排序与分页事实

- 两类接口均省略 `e_sort/e_sorttype` 时，140/2026 实测：
  - 院校 `numFound=146`，8 页，146 行 / 146 唯一。
  - 专业 `numFound=179`，9 页，179 行 / 179 唯一。
- 但“无排序一定稳定”不成立：2026 院校 50、51、53、54、55、58 实测跨页重复；51 首次全国分页 `numFound=311` 只有 304 唯一，按 `id` 236、默认排序 310 也不齐。这类分区只能先标 `unstable`，不能宣称完整；调度者已对该校按 31 个 `local_province_id` 重取，达到 311/311，但这只说明该分区修复通过，不代表原全国分页稳定。
- 专业默认排序 `zslx_rank,min desc,desc` 在 140/2026 为 179 行但只有 140 唯一，39 条重复；`min_id` 169 唯一、`id` 115、`year_min` 175，均不适合全量。
- 逐页必须满足：`numFound` 全分区恒定、页号连续、累计 `items` 等于 `numFound`、并集唯一键等于 `numFound`；否则 `partition.json` 记 `unstable`/`partial`，不得写最终聚合成功。
- 严格区分两个省字段：`province_id` 是**学校所在地**，按源值允许内地 31 省码，以及香港 `81`、澳门 `82`（仅当 `school_province` 分别为“香港/香港特别行政区”“澳门/澳门特别行政区”时接受）；`admission_province_id` 是**招生省**，仍只允许原 31 省。`81/82` 不加入 `PROVINCES`，不参与 `--repair-unstable` 的 31 省修复，也不能作招生省。专业记录的学校所在地仍必须为空。
- `code=1090` 表示单页响应超过 30000 字符（个别长专业名）。仅此错误可按 `size=10`、再 `size=5` 重组同一个逻辑 20 行页；每个小页独立缓存，校验 `numFound` 一致；补不齐标缺，不混用旧缓存。
- `1064/1070`、HTTP 401/403/404/451：立即停止，不绕过。
- 2020 的 6,112 份分区缓存已逐一核实：源响应为 `code=0000` 且 `data=[]`，没有 `numFound` 字段。落地 `empty` 只是“本分区为空”的标记，**不能反写源响应 `numFound=0`**，也不能据此推断该校该年一定不招生。

### 2.3 响应外壳

```json
{"code":"0000","message":"成功","data":{"numFound":146,"item":[{...}]}}
```

## 3. 字段口径（重要纠正）

### 3.1 省份

- **院校记录的 `province_id` 是院校所在省**，不是招生省。例如清华 `province_id=11`（北京）。
- 招生省来自 `local_province_name`，归一为 `admission_province_id`；映射不到时 `province_source=missing`，不猜测。
- 专业记录**没有省码**，`province_id=null`；招生省同样只从 `local_province_name` 映射。
- 不能用“分区省”反推院校省，也不能把 `province_id` 当招生省。

### 3.2 年份 / 批次 / 科类

- 两类接口都保留 `year`；专业接口实际响应有 `year`，不是旧口径说的“只有省没有年”。
- 来源批次名：`local_batch_name` → `batch_name`；采集批次：`collection_batch`。两者分列，不能混同。
- 来源批次 id：院校有 `local_batch_id` → `batch_id`；专业通常没有，保持 `null`。
- 科类：`local_type_name` → `subject_category`；招生类型：`zslx_name` → `admission_type`。

### 3.3 专业与专业组

- 专业：`sp_scode` → `major_code`；`spname`/`sp_name` → `major_name`；`spe_id` → `major_spe_id`；`special_id` → `major_special_id`。`spe_id` 与 `special_id` 分列，不能合并。
- 专业组：`special_group`、`group_status`、`group_name`、`group_subject`。`special_group` 为 `0`/空且无组名时置 `null`、`group_status=absent`；专业组不得当单专业。
- 校验拒绝 `special_group == major_name`。

### 3.4 校区 / 人数 / 数值

- `campus`：原始独立字段有则保留；`campus_text`：`info`/`remark` 原文。不要按专业名猜校区。
- `plan_count` 目前仅映射来源 `raw.num`（院校）；没有明确官方计划口径，**不能**用 `admissions_display` / `raw.admissions` 代替或补齐。专业接口通常无 `raw.num`。
- `score_min`、`score_max`、`score_average`、`score_filing`、`score_proscore`、`rank_min`、`diff` 均保留数值 + `*_status` + `*_display`；2022 北京专业 570 行的 `raw.min` 为横线，应记 `not-applicable`，不能当 0 或缺失。
- 专业门类、专业类原值分别走 `raw.level2_name`、`raw.level3_name`；双横线表示无有效标签，不猜测补全。
- 状态：`numeric` / `zero` / `suppressed` / `blank` / `not-applicable` / `text` / `range`。`0` 记 `zero`，`-` 记 `not-applicable`，空串记 `blank`，三者不能混。
- `raw` 保留整条 API item 原值。

### 3.5 去重与主键

- 专业：来源 `id` 作为 `source_record_id` / `dedup_key`。
- 院校：无 id，用完整行 canonical JSON 的 sha256 作为 `source_record_id` / `dedup_key`。
- `business_key` 只作业务对照，不用于丢弃来源行；旧实现按业务键去重导致 16 条院校、39 条专业记录丢失。

## 4. 落地布局

```text
<root>/                              # --root，必须在仓库外
  cache/<dataset>/school-<id>/year-<year>/page-0001.json
  batches/<batch>/
    parts/<dataset>/school-<id>/year-<year>/
      page-0001.jsonl
      page-0001.meta.json            # num_found/items/unique/keys/sha256/page_size
      rows.jsonl                     # 原子合并页
      partition.json                 # complete/empty/unstable/partial
    state/pages.jsonl
    province.jsonl / special.jsonl
    province.csv / special.csv
    manifest.json
    summary.json
  reports/status-events.jsonl
  reports/failures.jsonl
```

- 每页先写页 shard，再写 meta；均为临时文件 + `os.replace` 原子替换。
- `summary.json` 每页后原子更新；进程中断后从首个缺失页恢复，不把整批放内存。
- 最终 `province.jsonl` / `special.jsonl` 只拼接 `partition.json` 为 `complete/empty` 且 `pages_consistent()` 为真的分区；`unstable/partial` 不进入最终聚合。
- 空分区（源响应 `data=[]`，无 `numFound`）记 `empty`，不算缺页；不得把 `empty` 回写成源响应 `numFound=0`。
- `rows.jsonl` 必须与按页序拼接的 shard 字节 hash 一致（幂等验收项）。

## 5. 命令

### 5.1 全量（已完成，命令保留）

```powershell
$ROOT = 'G:\gaokao-cn-data\full'
$CSV  = 'G:\gaokao-cn-data\schools-3056.csv'

python scripts\gaokao_cn_full.py `
  --root $ROOT `
  --school-csv $CSV `
  --batch gaokao-cn-20261219 `
  --years 2026,2025,2024,2023,2022,2021,2020 `
  --datasets both `
  --delay 1.0 --jitter 0.3 --timeout 30 --retry 4
```

- 执行顺序：年份外层 2026→2020；年份内按 CSV 学校顺序；每校每年 `province`/`special` 交替。
- 全量名册为外部 3056 校 CSV（UTF-8 BOM，`school_id,title`，id 非连续 30–3828），由调度者在隔离目录提供；旧 2450 校口径已废弃。批次 `gaokao-cn-20261219` 于 2026-12-19 启动，2026-12-20 12:49 完成，共 42,784 个分区，逐年验收 6,112/6,112；汇总院校 810,301 行、专业 3,789,629 行。
- 2021–2026 每年两类均覆盖 31 个招生省份；这是记录覆盖，不代表所有学校每年每省都有记录。2020 两类全部为 `data=[]` 空响应，见 2.2。
- 历史库口径：旧院校 `province_id` 和旧专业 `province` 都是招生省码；旧专业缺 `year` 不可推断。新接口院校 `province_id` 是院校省、专业 `province_id=null`，招生省只由 `local_province_name` 映射。两套口径并存对照，不互相覆盖。
- `--resume` 使用同一 root/batch/csv/years/datasets；旧 manifest 无 selection hash 时兼容，保留 `started_at_utc`。
- 旧版 `summary.last_error` 是历史字段，不能当作最终结论；最终以 `summary.status/counts/failures`、分区验收和逐页证据为准。

### 5.2 不稳定分区修复（可选）

```powershell
python scripts\gaokao_cn_full.py `
  --root $ROOT `
  --school-csv $CSV `
  --batch gaokao-cn-20261219 `
  --years 2026,2025,2024,2023,2022,2021,2020 `
  --datasets both `
  --delay 1.0 --jitter 0.3 --timeout 30 --retry 4 `
  --resume `
  --repair-unstable
```

- 对原 `partition.json=unstable` 的院校/专业分区，按 31 个 `local_province_id`（11–65）重取分页；普通全国路径仍不传省筛选。
- 只有 31 省各自页稳定、省名映射匹配、校/年一致，且并集唯一数/各省唯一数之和/总 items 都等于原全国 `numFound`，才输出 `repair/repair.json(status=complete)`；否则 `unstable`、标缺并排除汇总，不猜。
- 省与省的 `numFound` 可以不同（含空省 0）；校验只在省内比较，省间只比较合计，不能把不同省的 `numFound` 当成全国分页变化。
- 首次运行中新发现 `unstable` 且启用 `--repair-unstable` 时立即修复，不必等下一轮 `--resume`；修复成功才计入完成。
- 原全国页、原缓存、原 `partition.json` 不覆盖；`repair/province-<pid>/` 与 `repair/rows.jsonl` 单独保存。
- 分省重取仍有重复时，只有在全国原始页和该省页都完页、`numFound` 各自稳定、同键原值一致，且按 `row_key` 合并唯一数严格等于该省 `numFound` 时，才写 `repair/province-<pid>/secondary/rows.jsonl` + 逐行 `evidence.jsonl`（来源页/行号/文件 sha256/原值 sha256）；不写伪造 API 页。31 省最终仍须严格对总。
- `--repair-one` 第三层只在“省内有重复且唯一数不足、与已有全国/省证据并集仍不足”时启动。先按同一 URL/参数/`local_province_id`、无排序，从第 1 页以 `size=10` 重取整省；仍不足且 `size=10` 自身有重复时，额外每种一次尝试 `size=19`，必要时 `size=17`（绝不超过 20）。只有 API 1090 小页才按原逻辑改用 `size=5`，其余错误立即失败。每个 size 有独立缓存与不可覆盖的 `raw/`、`page-*.jsonl`、meta 证据，复跑先读证据、不重发已有请求。完整性不看单个页序是否自身唯一，而看全国页、原省页、已完成的 size10 以及 size19/17 等全部证据按 `row_key` 合并后同键同值、无遗漏，且并集唯一数恰好等于该省 `numFound`；差一也标缺，不凑数。
- 第三层成功时 `extra/partition.json` 记录 `source=province-extra-size10+size19`（必要时再加 `+size17` 和短页 size）与 `sizes`，每行 `evidence` 带来源类型、相对路径、页号、行号、文件 sha256、原始响应 sha256 和原值 sha256。所有来源路径统一相对 `parts/province/school-<sid>/year-YYYY` 分区根：全国 `page-XXXX.jsonl`、省 `repair/province-<pid>/page-XXXX.jsonl`、额外 `repair/province-<pid>/extra/sizeN/...`；验收器只在该根内解析并拒绝越界路径。`national` 来源的 `num_found` 必须等于全国分区及全国来源页 meta 的全国总数（如 290），省/额外来源必须等于目标省 `numFound`（如 206）；校验来源页时按目标招生省过滤，允许全国页混有其他省。旧版单 `size10|size5` 结果仍兼容；旧版主进程不认识 `extra/` 时只会继续报 `unstable`，不会删除它，结束后新版 `--resume` 可直接重新聚合、不重抓。
- 1090 小页按逻辑页 20 行推进，不能用小页 `size=10` 计算停止页；最后一页不得多取空页。修复缓存带 `.prov<pid>` 后缀，不与全国缓存混用。第三层重取的停止条件以该层实际 `size` 为准，和普通逻辑页 20 行规则分开。
- 单分区入口（仅限已落盘 `unstable`、且主进程不再访问该分区时）：`--repair-one --school-id 1986 --year 2026 --dataset province`；只写 repair，不写 summary、不改原分区/原分片，未采省份仍按原公开分页请求。旧版主进程不认识 `extra/` 时不会删除它；待其结束或确认不再访问后，新版 `--resume` 会直接读取并重新聚合，不重抓。

### 5.3 离线验收（可在全量进行中运行）

```powershell
python scripts\gaokao_cn_verify.py `
  --root $ROOT `
  --batch gaokao-cn-20261219 `
  --out 'G:\gaokao-cn-data\verify-full.json' `
  --years 2026,2025,2024,2023,2022,2021,2020
```

- 只读已完成的 `complete/empty/repaired` 分区；`running` 计入 `skipped_in_progress` 和 `pending`；`未修复 unstable`、`partial`、`blocked`、`failed`、`error` 计入 `hard_error`：running 时仍 `in_progress` 但 `ok=false`，summary 最终 complete 后判 `failed`。
- `summary.status=running` 时始终 `in_progress`；只有 manifest 全部 `school_count×years×datasets` 组合落盘且 `summary.status=complete` 才 `complete`；`blocked` 或完成但计划未齐判 `failed`。
- `ok` 只反映已验收范围是否通过，可与 `in_progress` 同时出现；必须看 `pending`，不能把 `ok=true` 当全量完成。无 summary 的合成小样保持兼容，但不能冒充全量。
- 逐页核 `numFound`、长度、唯一 ID、分区身份；核字段口径、缓存原始值、幂等、覆盖/缺口。第三层省还核 `extra/` 下每个 size 的原始响应、页元数据、逐行 `evidence`、来源路径/页号/行号和 rows/evidence 哈希，按四类证据合并复核；缺一页、页面遗漏或同键异值即拒绝。
- 可选 `--baseline-jsonl` / `--legacy-jsonl`；旁路实体默认 `<out>.entities.jsonl`。baseline 是旧扁平 `ranking_dev_v1.gaokao_cn_entities`：优先 `admission_province_id`/`local_province_name`，没有再按旧院校 `province_id`、旧专业 `province` 数字串恢复招生省；该回退仅限 `load_baseline`，不用于新采集数据。legacy 是另一份分省年嵌套表，其数字省码映射也仅限 legacy。
- 退出码 0 = 无硬错误；2 = 缺页/重复/meta/幂等/缓存不一致或完成门禁不满足。

### 5.4 静态路径与前端（旧结论纠正）

- 旧静态主机原脚本为 `https://static-data.gaokao.cn/www/2.0/schoolprovincescore/{school_id}/{year}/{province_id}.json?a=www.gaokao.cn`；专业为同形 `schoolspecialscore` 路径。
- 已复核的已知元组（如校码 140/2026/省码）均返回 404，不能作为现成数据源，也不能据此推断其他元组一定可用或一定不可用。
- 专业**不是** `schoolspecialindex`；旧文档的该路径已作废。
- 当前前端 `static/js/2026_12_17_15_46.b0ee32d28da263d9.index~14.js` 直接指向 `api.zjzw.cn`，应复用 API，不猜静态路径。

## 6. 状态事件

- 使用 `jack/unirank-status` 的 `gaokao` v1；`jack/status-gaokao` 本分支为空，不能用它作为实现依据。
- 只写本地 `<root>/reports/status-events.jsonl`，不发送。
- 字段：
  - heartbeat：`v,module,id,at,kind,active,backlog`
  - task：`v,module,id,at,kind,ok`
  - output：`v,module,id,at,kind,action,count`
- 不带 `dataset`/`province_id` 等额外字段；同 id 去重；`task ok=true` 仅最终 `complete`，`partial/unstable/blocked` 不得算 ok。
- 离线验收只读 `<root>/reports/status-events.jsonl`，校验 v1 字段；`summary.status=complete` 但最后 `task.ok=false` 时验收失败，不能当成功。
- 已完成批次可用独立离线模式补记早退遗漏的 output：`python scripts\gaokao_cn_reconcile_status.py --reconcile-status --root <ROOT> --batch <BATCH>`。先校验 complete summary、完整分区矩阵、两聚合与最终 rows 字节一致、成功 task；只追加缺失的稳定 id output，不改既有事件；心跳非 `active=0,backlog=0` 时追加 `<batch>:heartbeat:active0:backlog0`。partial、未修复 unstable、计数/聚合不符或已有 output 计数错误时拒绝，全程不发网、不改数据、summary、聚合或 manifest。

## 7. 当前状态与缺口

1. 批次 `gaokao-cn-20261219` 已于 2026-12-20 12:49 完成：3056 校、2020–2026 两类共 42,784 个分区，逐年验收 6,112/6,112；汇总院校 810,301 行、专业 3,789,629 行。2021–2026 每年两类均覆盖 31 个招生省份。最终核对见 `reports/gaokao-cn/dispatch-20261219.md`。
2. 2020 两类 6,112 份缓存均为 `code=0000`、`data=[]`，无 `numFound` 字段；`empty` 只是落地状态，不能声称源响应 `numFound=0`，也不能据此断言无招生。
3. 校区粒度和前端历史别名/合并关系仍待调度者提供；当前 `campus` 不猜。
4. 专业接口无省码，只能用 `local_province_name` 映射招生省；映射不到即缺失。`plan_count` 仅映射院校 `raw.num`，没有确认官方计划口径，不以 `admissions_display` 代替。
5. 历史库/新接口口径差异必须保留：旧院校 `province_id`、旧专业 `province` 是招生省码；旧专业缺 `year` 不可推断。已知缺口：旧院校表 2025 无天津/吉林/西藏；校 140 于 2024 新库院校 147/旧 138、专业 461/旧 669；现接口 2020 为空但旧库有数据。不能互相覆盖。
6. 完成采集不等于所有来源缺口都已解释，也不等于已经上线或修改正式数据；第三方聚合不是官方投档线，未改官方批次、线上数据或排名。
