# gaokao.cn 稳定性样本说明

- 本目录的 `stability-140-2026.json`、`stability-31-2026.json`、`stability-30-2026.json`、`stability-140-2025.json`、`stability-140-2024.json` 是历史公开接口探测记录，只作为样本证据，**不能**外推为“无排序全量稳定”。
- 140/2026 样本中，院校 `numFound=146`、专业 `numFound=179`，该两分区当时逐页 `items == unique == numFound`；这是单校样本，不等于全国所有学校/年份都稳定。
- 后续实际核验发现：2026 院校分区 50、51、53、54、55、58 出现跨页重复；51 `numFound=311` 但只有 304 个唯一键（按 `id` 236、默认排序 310），不能宣称完整。调度者在隔离目录实测 51/2026 的 31 省修复成功，`unique=311` 与原全国 `numFound=311` 一致；这只能说明该分区修复通过，不代表全量已完成。此类分区在 `partition.json` 中保持 `unstable`；只有 `--repair-unstable` 按 31 个 `local_province_id` 重取并通过严格总唯一数校验后，才允许进入聚合。省与省的 `numFound` 可以不同（含 0），只做省内校验和省间合计。
- 若分省重取仍有跨页重复（例如 1986/2026 湖南警察学院 `numFound=87`、87 行但 86 唯一），会从不可变的全国原始页提取同省行，与该省全部缓存页按 `row_key` 合并；只有两边页完整、`numFound` 稳定、同键原值一致且合并唯一数正好 87 时，才写 `repair/province-43/secondary/` 的 `rows.jsonl` 和逐行 `evidence.jsonl`（来源页、行号、文件/原值 sha256）。不伪造 API 页，任一条件不满足仍标缺。
- 单分区入口：`--repair-one --school-id 1986 --year 2026 --dataset province`，只在主进程确认不会访问该分区时使用；只写 repair，不写 summary、不改原分区/原分片。
- 第三层有界补救：若省页有重复且唯一数不足、与已有全国/省证据并集仍不足（实采 206/205），`--repair-one` 会用同一公开 GET、同一 `local_province_id`、无排序，从第 1 页按 `size=10` 重取整省；若仍不足且自身有重复，再每种一次尝试 `size=19`，必要时 `size=17`（不超过 20），只有 1090 才用 `size=5`，其他错误立即停止。每个 size 的原始响应与规范化页独立放 `repair/province-<pid>/extra/size10|19|17|5/`，不覆盖旧页；复跑先读不可变证据、不重发已有请求。完整性要求全国、省、size10、size19/17 四类证据按 `row_key` 合并后同键同值、无遗漏，并集唯一数严格等于 `numFound`；单个页序自身可重复，差一也标缺。所有 evidence 路径统一相对 `school-<sid>/year-YYYY` 分区根（全国 `page-*`、省 `repair/province-<pid>/page-*`、额外 `repair/province-<pid>/extra/sizeN/*`），验收只在该根内解析。`national` 来源核全国分区及来源页 meta 的全国 `num_found`（如 290），省/额外来源核目标省 `num_found`（如 206）；来源页按目标招生省过滤，允许同页混有其他省。旧版主进程不认识 `extra/` 时只可能继续报 `unstable`，不会删除它；结束后新版 `--resume` 直接聚合、不重抓。
- 专业默认排序 `zslx_rank,min desc,desc` 在 140/2026 为 179 行但仅 140 唯一，39 条重复；全量不采用该排序。专业接口没有省码，修复/复取时同样只按 `local_province_name` 映射招生省。
- 所有样本均为公开 GET、无登录、无限速绕过；原始响应中的个人字段未进入本说明。旧的全量 2450 校、30 省、`province_id` 当招生省、`schoolspecialindex` 结论均已作废。
