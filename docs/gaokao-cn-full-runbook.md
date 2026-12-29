# gaokao.cn 全量分数线：启动、断点续跑与离线验收

## 结论先行

- 全量命令：`backend/pipelines/admissions/gaokao_cn_full.py`；离线验收：`backend/pipelines/admissions/gaokao_cn_verify.py`；离线回归：`tests/gaokao_cn_offline_test.py`。
- 140 校 / 2026 / 全省（不传省筛选）小样已联网跑通：
  - 院校：`numFound=146`，8 页，146 行，146 唯一，重复 0，缺失 0；实际覆盖 24 个招生省。
  - 专业：`numFound=179`，9 页，179 行，179 唯一，重复 0，缺失 0；实际覆盖 9 个招生省。
  - 其余招生省在该校没有公开记录，不是分页漏抓；不能写成“覆盖 30/31 省”。
- 旧 `verify-140-2026` 同一分区输出只有 130 院校 / 140 专业行，原因是旧实现按业务键去重，丢掉 16 条院校、39 条专业记录；新实现改为“来源记录 id（专业 `id`；院校完整行 sha256）”做去重，保留全部行。
- 全量批次 `gaokao-cn-20261219` 已于 2026-12-20 12:49（CST）完成：3056 校、2020–2026 两类共 42,784 个分区，逐年验收均为 6,112/6,112；汇总院校 810,301 行、专业 3,789,629 行。最终核对以 `reports/gaokao-cn/dispatch-20261219.md` 为准。
- 2021–2026 每年两类均覆盖 31 个招生省份。这是记录覆盖，不代表每校每年每省都有记录。
- 2020 两类 6,112 份分区缓存均为源响应 `code=0000`、`data=[]`，没有 `numFound` 字段；`empty` 只是落地标记，不能写成源响应 `numFound=0`，也不能据此断言无招生。

## 历史库口径与已知缺口（不要混淆）

- 旧库中院校 `province_id` 和专业 `province` 是**招生省码**，不是院校所在省；新接口口径是院校 `province_id` 为院校省，专业 `province_id=null`，招生省另由 `local_province_name` 映射。
- 旧库专业记录缺 `year` 时不可推断年份，不能补猜、不能继承；新接口专业记录实际有 `year` 才写入。
- 历史缺口举例：旧院校表 2025 无天津、吉林、西藏；校 140 在 2024 新库院校 147 行、旧库 138 行；专业新库 461 行、旧库 669 行；现接口 2020 为空但旧库有数据。上述差异不能相互覆盖，也不能用新库空值抹掉旧库历史。

## 启动全量（已完成，命令保留）

`--root` 必须是仓库外的独立目录。`--school-csv` 为 UTF-8 BOM，表头 `school_id,title`，3056 行，`school_id` 非连续（30–3828 均可）。批次 `gaokao-cn-20261219` 于 2026-12-19 启动、2026-12-20 12:49 完成；本工作区不启动、不触碰该进程或其数据。

```powershell
$ROOT = 'G:\gaokao-cn-data\full'
$CSV  = 'G:\gaokao-cn-data\schools-3056.csv'

python scripts\gaokao_cn_full.py `
  --root $ROOT `
  --school-csv $CSV `
  --batch gaokao-cn-20261219 `
  --years 2026,2025,2024,2023,2022,2021,2020 `
  --datasets both `
  --delay 1.0 `
  --jitter 0.3 `
  --timeout 30 `
  --retry 4
```

断点续跑：同一 `--root`、`--batch`、`--school-csv`、`--years`、`--datasets` 加 `--resume`。

```powershell
python scripts\gaokao_cn_full.py `
  --root $ROOT `
  --school-csv $CSV `
  --batch gaokao-cn-20261219 `
  --years 2026,2025,2024,2023,2022,2021,2020 `
  --datasets both `
  --delay 1.0 --jitter 0.3 --timeout 30 --retry 4 `
  --resume
```

执行顺序：年份外层 `2026 → 2025 → 2024 → 2023 → 2022 → 2021 → 2020`；每个年份内按 CSV 学校顺序；每个学校/年份内 `province` 与 `special` 交替。因此先跑完 2026 全校，再进入 2025。

3056 校名册的旧 manifest 可以安全续跑：若没有 `selected_school_ids_sha256`，只要求 `school_count`、`school_csv_sha256`、年份、数据集不变；不要因为缺少 selection hash 拒绝旧批次。新 manifest 会补写 selection hash，并保留原 `started_at_utc`、写入 `resumed_at_utc`。

## 不稳定分区修复（可选，不替代原证据）

全国分页不是绝对稳定：2026 院校分区 50、51、53、54、55、58 已实测出现跨页重复；例如 51 不排序 `numFound=311` 但只有 304 个唯一键（按 `id` 236、默认排序 310），这类分区必须保持 `unstable`，不能宣称完整。对已存在的、原 `partition.json=unstable` 的院校/专业分区，可在同一批 `--resume` 上加 `--repair-unstable`：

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

修复只使用同一公开 GET，追加 `local_province_id=11,12,...,65` 逐个重取，不新增排序参数：

```text
.../api/?page=1&school_id=51&size=20&uri=apidata%2Fapi%2Fgk%2Fscore%2Fprovince&year=2026&local_province_id=11
```

- 31 个省分区必须全部 `complete/empty`，页号连续，逐页 `numFound/items/unique/keys/sha256` 一致；每行 `local_province_name` 必须映射到该 `local_province_id`，校/年/数据集一致。
- 省与省之间的 `numFound` 本来就可以不同（0、2、3、4、5…），**不得**把所有省页的 `numFound` 放进同一个集合比较；只在每个省内部比较，最后把 31 省的唯一数/行数相加，与全国原 `numFound` 比较。
- 只有 31 省并集唯一数、各省唯一数之和、总 items 都严格等于原全国 `numFound`，且 `repair/rows.jsonl` 等于按省码顺序拼接的省 `rows.jsonl`，才写 `repair/repair.json(status=complete)`。
- 任一省失败、省名不匹配、总唯一数不等，写 `repair.json(status=unstable)`，原全国 `partition.json`、原页、原缓存都不改；该分区标缺并排除最终聚合，不猜、不拿部分省拼成完整。
- 原 `partition.json=unstable` 但已有通过校验的 `repair/` 时，`--resume` 可直接识别，不重取；首次运行刚发现并写成 `unstable` 的分区也会在同一次运行内立即尝试修复，不必等下一轮；修复成功后 `done_parts` 才增加，`task` 才可能 `complete`。
- 断点允许此前已标记 `unstable` 的分区进入修复；修复失败的省份下次只重取该省，不同省页不混用。`repair.json` 是当前尝试状态，原始全国页是证据，不覆盖。
- 若分省重取后仍有重复，脚本会进入严格的二次补救：只从该校/年/招生省完全匹配的不可变全国原始页取出同省行，与该省全部已缓存页按 `row_key` 合并；两边都必须页号连续、页内 `items/unique/keys/sha256` 一致、各自 `numFound` 稳定，同键内容必须完全相同。只有合并唯一数严格等于该省 `numFound`，且最终 31 省并集仍等于全国 `numFound`，才在 `repair/province-<pid>/secondary/` 写 `rows.jsonl` 和逐行 `evidence.jsonl`（来源页、行号、文件 sha256、原值 sha256）；不伪造 `page-*.jsonl`，不覆盖任一原始分片或缓存。任一条件不满足仍标缺。
- `--repair-one` 还会在“省内有重复且唯一数不足、与已有全国/省证据并集仍不足”时做有界第三层重取：同一公开 GET、同一 `local_province_id` 和参数且无排序，先按 `size=10` 从第 1 页重取整省；若 `size=10` 自身仍有重复且并集未满，再每种一次尝试 `size=19`，必要时 `size=17`，绝不超过 20。只有 API 1090 小页才按原规则改用 `size=5`，其他错误立即停止。分页以该层实际 `size` 停止，逐页严查页号、页长、校/年/招生省、`numFound` 恒定；每个 size 的原始响应、规范化页、meta 和缓存都独立放在 `repair/province-<pid>/extra/size10|19|17|5/`，绝不覆盖原全国页、原省页或 secondary 证据。复跑只读取已有不可变证据，不重发已完成请求。
- 第三层的完整性门槛不是“单个页序自身唯一”，而是全国、原省、已完成的 size10 和 size19/17 等全部证据按 `row_key` 合并后同键同值、无遗漏，且并集唯一数恰好等于该省 `numFound`；允许某个页序自身重复，缺页、长度不符、另有键、同键异值或差一都失败，不凑数。
- 第三层成功时 `extra/partition.json` 记录 `source=province-extra-size10+size19`（必要时含 `+size17` 和短页 size）及 `sizes`；每行 evidence 带来源类型、相对路径、页号、行号、文件哈希、原始响应哈希和原值哈希。所有路径统一相对 `year-YYYY` 分区根（全国 `page-*`、省 `repair/province-<pid>/page-*`、额外 `repair/province-<pid>/extra/sizeN/*`），验收器只在该根内解析。`national` 来源核全国分区及全国页 meta 的全国 `num_found`（如 290），省/额外来源核目标省 `num_found`（如 206）；扫描来源页时按目标招生省过滤，允许同页混有其他省。旧版单 `size10|size5` 结果仍兼容；旧版主进程不认识 `extra/` 证据时可能继续把该分区当 `unstable`，但不会删除/覆盖它。待旧进程结束或确认不再访问后，新版 `--resume`/`--repair-one` 读取已有证据重新聚合，不重抓。
- 全量进程仍在运行时，**不要**对同一分区另起修复。对已落盘 `partition.json(status=unstable)` 且尚无已完成 repair 的单分区，可在调度者确认主进程不会再访问该分区后，单独执行（不写 `summary.json`，不改原分区和原分片）：
  ```powershell
  python scripts\gaokao_cn_full.py --root $ROOT --batch gaokao-cn-20261219 `
    --repair-one --school-id 1986 --year 2026 --dataset province
  ```
  该入口仍会在未采到的省份走原 `local_province_id` 公开请求，遵守原有缓存、限速、退避和访问限制。

## 接口与稳定排序

两类公开接口：

```text
https://api.zjzw.cn/web/api/?page=1&school_id=140&size=20&uri=apidata%2Fapi%2Fgk%2Fscore%2Fprovince&year=2026
https://api.zjzw.cn/web/api/?page=1&school_id=140&size=20&uri=apidata%2Fapi%2Fgk%2Fscore%2Fspecial&year=2026
```

- 不传 `local_province_id`：一次分页查询覆盖全国，不按省拆 31 次。
- 不传 `e_sort` / `e_sorttype`：不排序是当前采用的公开请求形态；但“无排序一定稳定”的旧结论不成立。140/2026 曾 `items == unique == numFound`，而 2026 院校 50/51/53/54/55/58 实测出现跨页重复（51 首次全国分页 `numFound=311` 只有 304 唯一；按 `id` 236、默认排序 310，也不齐）。调度者已对该校按 31 省重取达到 311/311，但这只说明该分区修复通过，不代表原全国分页稳定。其他分区仍必须以逐页 `numFound/items/unique/keys` 为准，不稳定分区标 `unstable`，不能宣称完整。
- 专业默认排序 `zslx_rank,min desc,desc` 在 140/2026 出现 179 行仅 140 唯一、39 条重复，不能用于全量。
- `page_size=20`；`size>20` 会退化。
- 旧静态主机原脚本为 `https://static-data.gaokao.cn/www/2.0/schoolprovincescore/{school_id}/{year}/{province_id}.json?a=www.gaokao.cn`，专业为同形 `schoolspecialscore`；已知元组 404，不能当现成数据源。专业不是 `schoolspecialindex`。当前前端 `index~14.js` 指向 `api.zjzw.cn`。

## 数据口径

- `province_id`：院校所在省（院校接口 `raw.province_id`）；专业接口没有省码，输出 `null`。
- `admission_province_id`：由 `local_province_name` 映射到省码，缺失记 `province_source=missing`，不猜测。
- `year`：两类接口均保留；专业接口实际返回 `year`，不补猜。
- `batch_name`：来源批次名（`local_batch_name`）；`collection_batch`：本次采集批次，两者分列。
- `batch_id`：来源 `local_batch_id`。
- 校区：`campus`（原始字段有则保留）与 `campus_text`（`info`/`remark` 原文）；院校接口通常没有校区字段，专业接口的 `info` 常含培养/校区说明。
- 专业：`major_spe_id`（`spe_id`）与 `major_special_id`（`special_id`）分列；`major_code`（`sp_scode`）、`major_name`（`spname`）。
- 专业组：`special_group`、`group_status`、`group_name`、`group_subject`；专业组不会被当成单专业。
- 人数：`plan_count` 目前仅映射院校 `raw.num`，没有明确官方计划口径；`admissions_display` 保留原始 `admissions`，**不能**用来补齐或替代 `plan_count`。专业接口通常无 `raw.num`。
- 专业门类、专业类原值分别来自 `raw.level2_name`、`raw.level3_name`；双横线表示无有效标签，不猜测。
- 分数/位次：`score_min`、`rank_min`、`score_average`、`score_max`、`score_filing`、`score_proscore` 均有 `_status`、`_display`；`diff` 同样。2022 北京专业 570 行的 `raw.min` 为横线，记 `not-applicable`，不能当 0 或缺失。
- 去重：专业用原始 `id`；院校无 id，用完整行 canonical JSON 的 sha256。`business_key` 另存业务键，不用于丢弃来源行。
- Schema：`contracts/gaokao-cn-score-v2.json`。旧 `v1` 把 `province_id` 当招生省，不能直接用于新全量口径。
- 来源性质：`source=gaokao.cn`（中国教育在线/掌上高考第三方聚合），**不是省级考试院官方投档线**，不与官方批次、线上排名混同。

## 落盘与断点语义

```text
<root>/
  cache/<dataset>/school-<id>/year-<year>/page-0001.json
  batches/<batch>/
    parts/<dataset>/school-<id>/year-<year>/
      page-0001.jsonl
      page-0001.meta.json      # numFound/items/unique/keys/sha256
      rows.jsonl               # 该分区合并页，原子替换
      partition.json           # complete/empty/unstable/partial + missing/dupes
      repair/                  # 仅 unstable 经 --repair-unstable 时生成
        province-11/ ... province-65/
          page-*.jsonl / page-*.meta.json   # meta 带 repair_province_id
          rows.jsonl / partition.json
          secondary/        # 全国+省页严格合并，逐行 evidence
          extra/            # 有界 size=10/19/17（1090 时 5）重取，独立 raw/evidence
        rows.jsonl             # 31 省按省码顺序拼接，通过校验才写
        repair.json            # complete/unstable + original_num_found
    state/pages.jsonl          # 每页追加状态
    province.jsonl / special.jsonl
    province.csv / special.csv
    manifest.json
    summary.json               # 每页即时更新
  reports/status-events.jsonl
  reports/failures.jsonl
```

- 每页先写 `page-*.jsonl`，再写 `page-*.meta.json`，均为临时文件 + `os.replace` 原子替换。
- `summary.json` 在每页后原子更新，不把整批放在内存。
- 中断恢复：扫描已有页文件和 meta，从第一个缺失页继续；如果 `partition.json` 说 complete 但页文件缺失/不一致，会重新补齐，不会跳过未落盘分区。
- 缓存命中不重复请求；缓存与页文件都在外部 `--root`。
- 退出码：`0` 全部 complete；`2` 有 partial/unstable/blocked。失败分区写入 `failures.jsonl`，`partition.json` 保留 `partial`/`unstable`，不会算 ok。
- 401/403/404/451，或 API `code=1064/1070`：立即停止整个运行并标记 blocked，不绕过。
- 429/5xx/网络错误：指数退避 + 抖动，最多 `--retry` 次。

## 验证（140 / 2026 小样）

样本根目录：

```text
data/gaokao-cn/full-root-test4/batches/verify-140-2026-v4/
```

- `summary.json`：`province=146`、`special=179`、`requests=17`、`status=complete`、`failures=0`。
- `parts/province/school-140/year-2026/partition.json`：`num_found=146/items=146/unique=146/dupes=0/missing=0`。
- `parts/special/school-140/year-2026/partition.json`：`num_found=179/items=179/unique=179/dupes=0/missing=0`。
- 逐页 `numFound` 恒定为 146 / 179；页长度 20×7+6、20×8+19。
- `province_id=11`（院校省北京）；`admission_province_id` 来自 `local_province_name`；专业 `province_id=null`。
- 专业 `major_spe_id`、`major_special_id` 均非空；`special_group` 有/无状态分别记录。
- 抽样对账 10 条：`min`、`min_section`、`local_batch_name`、`spname`、`special_group` 与缓存原始响应一致。
- 幂等：同参数 `--resume` 重跑请求 0 次，`province.jsonl`/`special.jsonl` SHA256 不变。

旧批次对比（只读，未清理）：

| 批次 | 院校行 | 专业行 | 问题 |
|---|---:|---:|---|
| `api-batches/verify-140-2026` | 130 | 140 | 旧业务键去重丢失 16+39 行 |
| `full-root-test4/.../verify-140-2026-v4` | 146 | 179 | 来源 id/整行 hash 保留全部行 |

## 离线验收（独立、只读、可在全量进行中运行）

```powershell
$ROOT = 'G:\gaokao-cn-data\full'
$BATCH = 'gaokao-cn-20261219'
python scripts\gaokao_cn_verify.py `
  --root $ROOT `
  --batch $BATCH `
  --out 'G:\gaokao-cn-data\verify-full-2026-2025.json' `
  --years 2026,2025,2024,2023,2022,2021,2020 `
  --baseline-jsonl 'G:\gaokao-cn-data\entities-3056.jsonl' `
  --legacy-jsonl 'G:\gaokao-cn-data\legacy-entities.jsonl'
```

- `--out` 必须在 `--root` 之外；验收脚本不写批次、缓存、summary 或官方数据。
- 对进行中的批次只读 `partition.json` 为 `complete`/`empty` 且 `rows.jsonl` 已存在的分区；`running` 计入 `skipped_in_progress` 和 `pending`，不宣称完整。`未修复 unstable`、`partial`、`blocked`、`failed`、`error` 另计 `hard_error`：summary 仍在 running 时保持 `in_progress` 但 `ok=false`；summary 最终 complete 后仍判 `failed`，不报 ok。
- 全量完成门禁：只有 manifest 的 `school_count×years×datasets` 组合全部落盘（每个 dataset/year 的唯一校数等于 `school_count`，无多余/遗漏）、`summary.status=complete` 且无 pending/hard error 时，才输出 `report.status=complete`。`summary.status=running` 即使当前分区全部通过，也只能是 `in_progress`；`summary.status=blocked` 或 `complete` 但计划未齐时判 `failed`。
- `ok` 只表示**本次已验收范围**是否通过；进行中的健康批次可以 `ok=true` 但 `status=in_progress`，同时给出 `pending.planned_total/accepted_total/missing_total/by_year_dataset`。不要把 `ok=true` 当成全量完成。
- 没有 `summary.json` 的合成小样保持向前兼容：无 manifest 时按已观察分区判断；有 manifest 时仍要求其规划组合齐全，不能借小样冒充全量。
- 若原 `partition.json=unstable` 且 `repair/repair.json=complete`，验收脚本会把修复当作已核验分区（`partitions.repaired`）：普通省逐省核 31 个 `repair/province-*` 的 `partition.json`、页号、`repair_province_id`、省名→省码、校/年、`rows.jsonl` 和总唯一数；二次补救省逐行核 `secondary/evidence.jsonl` 的来源页、行号、文件/原值 sha256 和同键等值；第三层省核 `extra/partition.json` 中每个 size 的 raw（URL 的 page/size/省码）、页元数据、页号、页长、逐行 evidence 的来源路径/页号/行号/文件与原值哈希，并按全国、省、size10、size19/17 全部证据合并复核 rows/evidence 哈希、遗漏和同键异值。必须与原始全国 `numFound` 严格一致，且 `repair/rows.jsonl` 是按省码顺序的省 rows 拼接；任一条不满足仍算缺。
- 只打开完成的 `page-*.jsonl` / `page-*.meta.json`，跳过 `*.tmp`；`summary.json`/meta 读取遇到 Windows `WinError 5` 会有限重试。
- 逐页核对 `numFound` 恒定、页号连续、meta 的 `items/unique/keys/sha256` 与页文件一致、累计长度/并集唯一数等于 `numFound`；分区 `rows.jsonl` 必须等于按页序拼接的字节。
- 字段核对：`province_id` 是院校所在地，按源值允许 31 个内地省码，以及香港 81、澳门 82（仅当 `school_province` 名称分别为香港/香港特别行政区、澳门/澳门特别行政区时）；`admission_province_id` 是招生省，仍只允许 31 省码，`81/82` 不得作招生省；专业 `province_id=null`；`special_group != major_name`；状态枚举合法。`81/82` 不进入 31 省修复集合。
- 缓存抽查 20 条（可用 `--max-cache-samples` 调整，或 `--no-cache-check` 关闭），按专业 `raw.id`、院校整行 hash 回到 `cache/<dataset>/school-<id>/year-<year>/page-*.json`（含 `fallback-sizeN`）比对原始值；缓存缺失如实计数。
- 支持可选 `--baseline-jsonl`（UTF-8 BOM；旧扁平 `ranking_dev_v1.gaokao_cn_entities` 表，每校 `school_id,title,school_province_score[],school_special_score[]`）与 `--legacy-jsonl`（UTF-8 BOM；另一份 dev 分省年嵌套表，每校 `id,name,data_version,data_schoolprovincescore,data_schoolspecialscore`）。只按 `(school_id,year,province)` 做聚合对照；专业缺 `year` 一律进 `year_missing`，绝不补猜、不继承。baseline 优先用 `admission_province_id`/`local_province_name`；没有时，旧院校用 `province_id`、旧专业用 `province` 的数字串恢复招生省。该回退只在 `load_baseline` 读取旧扁平表时启用，不用于新采集数据或现接口记录。legacy 的旧 `province_id`/专业 `province` 数字串仍只在 legacy 读取时映射。
- 需要旁路实体文件时默认写 `<out>.entities.jsonl`，可用 `--entities-out` 指定；字段保留 `gaokao_cn_entities` 的 `entity_id,school_id,title` 口径，另附 `source/data_version` 与两类来源数组计数；未提供 baseline/legacy 时不生成该文件。
- 退出码：`0` 无硬错误（进行中批次也会是 `status=in_progress`）；`2` 有缺页、重复、meta 不一致、幂等失败、缓存不一致、分区 hard error 或完成门禁不满足。`status=complete` 仅表示 manifest 全组合已落盘且 `summary.status=complete`，不是只看已读分区。

## 1090 长页回退

- API 对个别长专业名分区返回 `code=1090`（单页响应超过 30000 字符）。仅在 1090 时按 `size=10`，再按 `size=5` 重组同一个逻辑 20 行页；每个小页独立缓存为 `page-XXXX.sizeN.json`，逻辑页另存 `page-XXXX.fallback-sizeN.json`。
- 学校 34 专业已核验：第 5 页 `size=10` 有 10 行，整体 `numFound=132`。分页推进必须按逻辑页 20 行计算，不能在停止条件里用实际小页 `size=10`；否则会过早停止、漏页，或在最后一页后多取空页。小页只在同一逻辑页内合并，合并结果仍是一页；修复分省路径同样使用该规则，缓存名带 `.prov<pid>`（如 `page-0001.prov11.size10.json`）。
- 所有小页必须 `numFound` 一致；不使用/不混用超长页缓存；补不齐则分区保持 `partial`，不写最终聚合成功。
- 1064/1070、401/403/404/451 仍立即停止；不会因为 1090 回退而绕过访问控制。

## manifest 与状态

- 旧 manifest（没有 `selected_school_ids_sha256`）允许 `--resume`，保留原 `started_at_utc` 并写 `resumed_at_utc`；有 selection hash 时沿用旧值并核对。
- 状态事件 id 为稳定串：`<batch>:heartbeat:active1`、`<batch>:heartbeat:active0`、`<batch>:task:<final_status>`、`<batch>:<dataset>:<school>:<year>:complete:<unique>`；同 id 去重，不把时间戳塞进 id。
- `task` 只在最终 `complete` 时 `ok=true`；`partial`/`unstable`/`blocked` 均 `ok=false`，不能算成功。
- `jack/status-gaokao` 本分支为空；使用 `jack/unirank-status` 的 gaokao v1 契约，只写本地文件，不发送。

## 当前状态与缺口

1. 批次 `gaokao-cn-20261219` 已于 2026-12-20 12:49 完成：3056 校、2020–2026 两类共 42,784 个分区，逐年验收 6,112/6,112；汇总院校 810,301 行、专业 3,789,629 行。最终核对见 `reports/gaokao-cn/dispatch-20261219.md`。
2. 2021–2026 每年两类均覆盖 31 个招生省份；2020 两类 6,112 份缓存均为 `code=0000`、`data=[]`，无 `numFound` 字段。`empty` 是落地标记，不能回写源响应 `numFound=0`，也不能据此断言无招生。
3. 完成采集不等于所有来源缺口都已解释；不要由单校、单年或单分区样本外推全量，也不要宣称已上线或已修改正式数据。
4. 专业接口没有省码，`province_id=null`；`admission_province_id` 是招生省，不是院校省。旧库同名 `province_id`/`province` 是招生省码，二者不能混用。`plan_count` 仅映射院校 `raw.num`，无确认官方口径，不以 `admissions_display` 代替。
5. `campus` 原始独立字段多数不存在；只能保留 `info`/`remark` 的 `campus_text`。
6. 旧专业记录缺 `year` 不可推断；历史缺口（如 2025 旧院校表无天津/吉林/西藏、校 140 2024 新旧 147/138、专业 461/669、2020 新接口空但旧库有数据）不能互相覆盖。
7. 旧版 `summary.last_error` 是历史字段，最终以 `summary.status/counts/failures`、分区验收和逐页证据为准。
8. 第三方聚合数据不是官方投档线；未改官方批次、线上数据或排名。

## 状态事件

- 仅本地写 `<root>/reports/status-events.jsonl`，不发送。
- 复用 `jack/unirank-status` 的 `gaokao` v1 字段：
  - heartbeat：`v,module,id,at,kind,active,backlog`
  - task：`v,module,id,at,kind,ok`
  - output：`v,module,id,at,kind,action,count`
- 不带 `dataset`/`province_id` 等额外字段；失败任务 `ok=false`；同 id 去重。
- `jack/status-gaokao` 本分支为空，未使用。

## 结束后状态补记（离线）

已完成批次若在多次 `--resume` 中因分区已完成/已修复而早退，可能缺 `output` 事件，旧的心跳也可能仍是 `active=0, backlog=3`。使用独立纯本地脚本补记，不访问网络、不修改 manifest/summary/聚合/分区：

```powershell
python scripts\gaokao_cn_reconcile_status.py `
  --reconcile-status --root <ROOT> --batch <BATCH>
```

- 仅当 `summary.status=complete`、manifest 的 `school_count×years×datasets` 与全部真实分区矩阵一致、`province.jsonl`/`special.jsonl` 与各分区最终 `rows.jsonl`（含已修复 `repair/rows.jsonl`）逐字节对应、存在成功 `task` 事件时执行。
- 对照每个非空分区的最终条数，按 `<batch>:<dataset>:<school>:<year>:complete:<unique>` 稳定 id 只追加缺失的 `output` 事件；既有事件不改。重复运行零新增。
- 若存在 `partial`/未修复 `unstable`、分区条数与 `items/unique/num_found` 不符、聚合多行/少行、summary 计数不符、既有 output 计数错误，则全面预检失败并拒绝写入。
- 最新心跳不是 `active=0, backlog=0` 时追加稳定 id `<batch>:heartbeat:active0:backlog0`；已达标则不追加。stdout 报告补写前后缺失数、总行数、事件数和最后心跳。
- 旧失败 `task` 事件保留；不伪造成功事件。
