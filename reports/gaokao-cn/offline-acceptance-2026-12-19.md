# gaokao.cn 离线验收交付（2026-12-19）

## 范围

- 只读验收；未访问外部 `--root`、调度者进程、私有日志或 229 主机；未新增联网请求；未提交/推送。
- 本轮新增 `scripts/gaokao_cn_verify.py`、`tests/gaokao_cn_offline_test.py`；修改 `scripts/gaokao_cn_full.py` 的 1090 回退、页连续性、断点 manifest、`--repair-unstable` 分省修复与最终聚合过滤。
- 未改 `data/gaokao-cn/api-batches/verify-140-2026/`、`data/gaokao-cn/full-root-test4/`、`schemas/`、官方数据或线上排名。
- 已清理本轮冗余样本 `full-root-test*`（保留已验证 `full-root-test4`）、`sample-schools-3.csv`、废弃 `scripts/gaokao_cn_api.py`；未动 `verify-140-2026` 原件、`_diag.py` 和调度者文件。

## 最终执行结果（2026-12-20）

调度者已完成真实执行：批次 `gaokao-cn-20261219` 于 2026-12-20 12:49（CST）全量采集状态 `complete`，3056 校、2020–2026 两类共 42,784 个分区，逐年验收均为 6,112/6,112；汇总院校 810,301 行、专业 3,789,629 行。2021–2026 每年两类均覆盖 31 个招生省份。

2020 两类 6,112 份缓存已逐一核实：原始响应为 `code=0000`、`data=[]`，没有 `numFound` 字段。`empty` 是落地状态，不能写成源响应 `numFound=0`，也不能据此断言该校该年无招生。最终核对以 `reports/gaokao-cn/dispatch-20261219.md` 为准。

## 实测（已有 140 / 2026 样本）

| 项目 | 结果 |
|---|---:|
| 分区 | 2（province + special），complete |
| 页 | 17（8 + 9） |
| 行 | 325（146 + 179） |
| 逐页 `numFound` | 146 / 179，全分区恒定 |
| 页长度/唯一 ID | 与 meta、`numFound` 一致 |
| 分区重复/缺页 | 0 / 0 |
| 缓存抽查 | 20/20 命中，0 不一致 |
| `rows.jsonl` 与页拼接 | 2/2 字节一致 |
| 验收状态 | `complete`，`ok=true` |

报告：`reports/gaokao-cn/verify-140-2026-v4.json`。

## 离线回归

`python tests/gaokao_cn_offline_test.py -v`：**43 项通过，0 失败**。新增覆盖：

- 31 省 `--repair-unstable`：北京 2 行 + 浙江 1 行 + 其余空，总数 3 严格对上；原 `partition.json` 保持 `unstable` 证据；
- 多省不同 `numFound`（5/3/2/4）且 27 省空：验收逐省核，不做跨省 `numFound` 一致性比较，总唯一数 14 对上；
- 首次运行即发现的 new unstable（无旧 partition.json）在同一次 `run_full` 内调用修复，不要求先跑一轮 `--resume`；
- 全量状态门禁：`summary.status=running` 时即使已落盘分区全部通过，也只报 `in_progress`；`summary.status=complete` 但 manifest 的 `school_count×years×datasets` 未全部落盘时判 `failed`；`blocked`、`partial` 或未修复 `unstable` 分区令 `ok=false`，running 时仍保持 `in_progress`，最终 complete 后判 `failed`；无 summary 的合成小样继续按已观察分区兼容；
- 旧扁平 baseline 与 legacy 省码：baseline（`ranking_dev_v1.gaokao_cn_entities`）优先 `admission_province_id`/`local_province_name`，缺失时旧院校 `province_id`、旧专业 `province` 数字串恢复招生省；该回退仅限 `load_baseline`，不用于新采集数据。legacy 是另一份嵌套表，数字省码映射仅限 legacy。缺 `year` 不猜测、不参与校年省 join。
- 总唯一数不等于原全国 `numFound` 时拒绝，`repair.json` 写 `unstable`；
- 二次补救：全国与省页各有 87 行/86 唯一且重复内容不同，按 `row_key` 合并为 87 唯一；写 `secondary/rows.jsonl` + 逐行 `evidence.jsonl`，原省页/全国页保留；验收可核证据并保持字节幂等；
- 第三层真实目录：全国页在 `year-2026/page-*.jsonl`、省页在 `year-2026/repair/province-11/page-*.jsonl`；所有 evidence 路径统一相对 `year-2026` 根，national/province/size10/size19 均被计入并通过独立验收；预置 190 行 size10 缓存后只补 size10 最后 2 页和 size19 的 11 页（13 次请求），复跑 0 请求且结果字节不变；
- 全国/省 numFound 区分与多省页：全国 290（含 84 行其他招生省，且来源页混省）、省 206，national evidence `num_found=290`、省/额外为 206；合法证据可由主程序与独立验收重验，`build_extra_repair` 再跑 0 请求；篡改全国分区 `num_found` 或全国页 meta 均被双方拒绝；
- 第三层有界重取：省页 206 行/205 唯一，`size=10` 完整取回 206 行但仅 200 唯一；再按 `size=19` 改变边界后与全国/省/size10 四类证据按 `row_key` 合并，恰好 206 唯一才接受，`extra/partition.json` 记录 `province-extra-size10+size19`；复跑请求数不变、结果字节幂等；删除任一 raw 页、漏页、同键异值或篡改证据均验收失败；
- 第三层边界回退：`size=19` 仍只有 205 唯一时，再每种一次尝试 `size=17`；`size17` 补齐后 `sizes` 保留 `[10,17,19]`（含短页 19）并验收通过；`size19`、`size17` 都不足时不写成功分区；
- 第三层 1090：`size=10` 被拒后自动从第 1 页改用 `size=5`，仍要求 206 唯一；其他 API 错误直接失败；
- 破坏二次补救证据的 `sources` 后，验收不再计 `repaired`，并报 hard error；
- 单分区 `--repair-one` 只写 repair，不写 summary、不改原 `partition.json`；
- 学校所在地港澳：院校 `province_id=81/82` 仅在 `school_province` 名称匹配香港/澳门时通过；81/82 仍不能作招生省，专业 `province_id` 仍必须为空；31 省修复集合不变；
- 现场 1986/2026 湖南警察学院已用 `--repair-one` 补齐，复跑返回 `already_complete`，31 省 87 行/87 唯一；
- 1090 分省修复缓存后缀 `.prov11.size10`，逻辑页按 20 行推进，不再按小页 `size=10` 提前停止或多取空页；
- 验收脚本把通过校验的 repair 计为 `partitions.repaired`，并将被改坏的省分片判为缺、不返回 `complete`。

`python tests/gaokao_cn_reconcile_status_test.py -q`：**6 项通过，0 失败**（独立离线状态补记）：

- 完整批次缺 2 个 output，补记 2 条并把 `active=0,backlog=3` 更新为 `backlog=0`；summary 与两个聚合字节不变；复跑 0 新增、状态文件字节不变；
- 已修复 `unstable` 分区按 repair 最终条数补记 output；
- `partial` 分区拒绝且不写状态；
- 既有 output 计数错误拒绝；
- 聚合多一行拒绝；
- 多校聚合按路径字典序（`school-10` 在 `school-2` 前）而非数字顺序校验。

原有覆盖：

- 缺页（页号不连续）、重复键、空分区；
- 1090 长页按 `size=10` 回退、fallback 缓存命名与断点命中；
- 旧 manifest 无 selection hash 的 `--resume`，保留 `started_at_utc`，全程 0 请求；
- v1 状态字段过滤、同 id 去重、失败任务 `ok=false`；验收命令读取 `reports/status-events.jsonl`，summary 为 complete 但最后 task 为 false 时判失败；
- baseline/legacy 的 UTF-8 BOM、嵌套解析、缺 year 只记录不补猜；
- 验收脚本对进行中批次返回 `in_progress`，缺页返回 `failed`/退出码 2。

## 关键修正

- `pages_consistent()` 现在要求页号从 1 连续、每页 `items/unique` 与 keys 一致、`numFound` 恒定；缺页分区只能 `unstable`，不进最终聚合。
- `write_partition_summary()` 对无页、缺页、重复、数量不符一律不写 `complete`。
- 1090 回退只重组同一逻辑 20 行页，小页独立缓存，校验 `numFound` 一致；1064/1070/401/403/404/451 仍立即停止。
- 最终 `province.jsonl`/`special.jsonl` 只拼接 `complete/empty` 且 `pages_consistent()` 为真的分区；原 `unstable` 只有在 31 省 repair 全部通过、总唯一数严格等于原全国 `numFound` 时才进入聚合，否则标缺。
- 状态 id 稳定化；`task ok=true` 仅最终 `complete`。

## 运行命令

```powershell
# 离线验收；--out 必须在 --root 之外
python scripts\gaokao_cn_verify.py `
  --root <外部全量 root> `
  --batch <批次> `
  --out <独立报告>.json `
  --years 2026,2025,2024,2023,2022,2021,2020 `
  --baseline-jsonl <可选 entities.jsonl> `
  --legacy-jsonl <可选 legacy.jsonl>
```

- 进行中批次只读 `complete/empty` 分区，`*.tmp` 永不打开；`summary`/meta 的 Windows `WinError 5` 有限重试。
- baseline/legacy 缺 `year` 全部进 `year_missing`；仅按 `(school_id,year,province)` 做共同键对照。
- 旁路实体默认 `<out>.entities.jsonl`，保留 `entity_id,school_id,title` 口径。

## 状态与缺口

1. 批次 `gaokao-cn-20261219` 已于 2026-12-20 12:49 完成：3056 校、42,784 个分区，逐年 6,112/6,112。离线验收脚本可在外部 root 上再次运行；最终核对见 `reports/gaokao-cn/dispatch-20261219.md`。
2. 2021–2026 每年两类均覆盖 31 个招生省份。2020 两类 6,112 份缓存均为 `code=0000`、`data=[]`，无 `numFound` 字段；`empty` 只是落地标记，不能反写源响应 `numFound=0`。
3. 完成采集不等于所有来源缺口都已解释，也不表示已上线或修改正式数据；不能由样本或覆盖省份数推断所有学校都有记录。
4. 专业接口无省码，`province_id=null`；招生省只由 `local_province_name` 映射，缺失不猜。`plan_count` 仅映射院校 `raw.num`，无确认官方口径，不以 `admissions_display` 代替；专业门类/专业类走 `raw.level2_name`、`raw.level3_name`。
5. 校区粒度和前端历史别名仍待提供；当前不按名称猜校区。
6. 历史库旧院校 `province_id`/旧专业 `province` 是招生省码，旧专业缺 `year` 不可推断；已知缺口（旧院校表 2025 无天津/吉林/西藏、校 140 2024 院校 147/旧 138、专业 461/旧 669、2020 新接口空但旧库有数据）保留差异，不互相覆盖。
7. 旧版 `summary.last_error` 为历史字段，最终以 `summary.status/counts/failures`、分区验收和逐页证据为准。
