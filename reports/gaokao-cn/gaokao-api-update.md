# gaokao.cn 两类分数线更新：小样与全量入口（校正版）

日期：2026-12-19（CST）
状态：现行报告；旧版“30 省 / 2450 校 / `province_id` 招生省 / `e_sort` 稳定 / `schoolspecialindex`”均已作废。

## 结论

- 两类公开接口已跑通，全量入口为 `scripts/gaokao_cn_full.py`，离线验收为 `scripts/gaokao_cn_verify.py`。
- 140/2026 小样：院校 146 行（24 个招生省）、专业 179 行（9 个招生省）；逐页 `numFound` 恒定，146/146、179/179 唯一，重复 0。
- 专业默认排序会重复：179 行仅 140 唯一（39 条重复）；现行两类均用 `no_sort`（省略 `e_sort/e_sorttype`）。
- 2020 在 140 样本两类均 `numFound=0`，记 `empty`；2021–2025 尚未全量测。
- 全量名册为外部 3056 校 CSV；旧 2450 校口径不再使用，不能用它宣称全量。
- 未修改官方 `v1-2026-batch1`、`public/data`、排名或线上数据；未 commit / push。

## 产物

```text
scripts/gaokao_cn_full.py        # 分页采集、断点续跑、1090 回退、原子分片、最终聚合
scripts/gaokao_cn_verify.py      # 离线只读验收
tests/gaokao_cn_offline_test.py  # 43 项离线回归（含 31 省 repair、二次补救、第三层 size10/19/17/5 四类证据 union、全国/省 numFound 区分与混省页、真实 year 根路径、单分区入口、港澳所在地）
schemas/gaokao-cn-score-v2.json  # 现行口径
docs/gaokao-cn-api.md            # 校正后的接口契约
docs/gaokao-cn-full-runbook.md   # 全量启动 / 断点 / 离线验收
reports/gaokao-cn/verify-140-2026-v4.json
reports/gaokao-cn/offline-acceptance-2026-12-19.md
data/gaokao-cn/full-root-test4/batches/verify-140-2026-v4/
```

## 现行命令

```powershell
# 全量（由调度者启动；--root 必须在仓库外）
python scripts\gaokao_cn_full.py `
  --root <外部 root> --school-csv <3056 校 UTF-8 BOM CSV> `
  --batch <batch> --years 2026,2025,2024,2023,2022,2021,2020 `
  --datasets both --delay 1.0 --jitter 0.3 --timeout 30 --retry 4

# 断点
python scripts\gaokao_cn_full.py ... --resume

# 对有跨页重复/不稳定的分区按 31 省严格修复（可选；不覆盖原全国页）
python scripts\gaokao_cn_full.py ... --resume --repair-unstable

# 仅修复一个已落盘 unstable 分区；不写 summary、不改原分区/原分片
# 若省页 206 行仅 205 唯一，会按同一 local_province_id 用 size=10 整省重取；仍不足时
# 每种一次尝试 size=19、必要时 size=17（1090 才用 size=5），全部证据同键同值且并集恰好 numFound 才成功
python scripts\gaokao_cn_full.py --root <外部 root> --batch <batch> `
  --repair-one --school-id 1986 --year 2026 --dataset province

# 离线验收（可对进行中批次运行；--out 在 root 外）
python scripts\gaokao_cn_verify.py `
  --root <外部 root> --batch <batch> --out <独立报告>.json `
  --years 2026,2025,2024,2023,2022,2021,2020 `
  --baseline-jsonl <可选> --legacy-jsonl <可选>
```

## 关键口径

- `province_id`：院校所在省（院校接口原值）；专业接口无省码，输出 `null`。
- `admission_province_id`：仅由 `local_province_name` 映射；缺失记 `province_source=missing`，不猜测。
- `year`：两类接口均保留；专业接口实际返回 `year`，缺年不补猜。
- `batch_name`（来源批次名）与 `collection_batch`（采集批次）分列；专业通常无 `local_batch_id`。
- `major_spe_id`（`spe_id`）与 `major_special_id`（`special_id`）分列；专业组 `special_group/group_status` 不当作单专业。
- 校区：`campus` 有原字段则保留，`campus_text` 保留 `info/remark`；不按名称猜。
- 分数/位次/人数：数值 + `*_status` + `*_display` + 整条 `raw`；0、缺失、`-` 分开。
- 去重：专业用来源 `id`，院校用完整行 sha256；`business_key` 不用于丢弃来源行。
- 第三层 union 的 `national` 来源核全国分区/全国页 meta 的全国 `num_found`（可大于目标省），省与额外来源核目标省 `num_found`；来源页按目标招生省过滤，允许同页混有其他省。
- 第三方聚合不是官方投档线；未改官方批次、线上数据或排名。

## 状态与缺口

1. 3056 校 CSV 已由调度者在隔离目录提供；批次 `gaokao-cn-20261219` 于 2026-12-19 启动，长期运行，尚未完成；本工作区不读取或控制该外部 root。
2. 2020 在 140 样本为空；2021–2025 未全量测；全量尚未完成，不能宣称完整。
3. 校区粒度和前端历史别名/合并关系待提供；当前不猜。
4. 专业接口无省码，只能用 `local_province_name` 映射招生省。
5. 历史口径必须保留差异：旧院校 `province_id` / 旧专业 `province` 是招生省码；旧专业缺 `year` 不可推断。已知缺口：旧院校表 2025 无天津/吉林/西藏；校 140 于 2024 新库院校 147/旧 138、专业 461/旧 669；现接口 2020 空但旧库有数据。不能互相覆盖。
6. `jack/status-gaokao` 本分支为空；状态使用 `jack/unirank-status` 的 gaokao v1，只写本地，不发送。
