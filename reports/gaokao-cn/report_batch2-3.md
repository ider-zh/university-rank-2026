# 中国高校分省高考录取分数线 — 基础数据更新报告（批次 2+）

- 事项：UniRank 基础数据更新 / 中国高校分省高考录取分数线（跟踪项 97）
- 工作区分支：`jack/gaokao-cn-2`（Orca 独立工作区）；批次 1 的三个提交已 cherry-pick 到本分支，未推送、未改线上、未动 main、未改榜单或 ranking/manifest/release 指针
- 执行日期：2026-12-19（UTC）
- 版本：`v1-2026-batch2`（浙江、山东）、`v1-2026-batch3`（河北、辽宁、海南）；旧版 `v1-2026-batch1` 完整保留，均为新建版本目录，未覆盖
- 口径：所有记录统称为**官方分数线记录**；其中高校**实际录取线仍为 0 条**，不得与投档线混用

## 1. 结论摘要

- 批次 2 导入浙江、山东 **42,394 条**；批次 3 导入河北、辽宁、海南 **39,014 条**。连同批次 1 的 17,496 条，累计 **98,904 条官方分数线记录**，覆盖 **10 省**。
- 三个版本均通过校验（0 错误），抽样回到官方源逐项对账批次 2 为 6/6、批次 3 为 12/12 命中；三个版本复跑导入哈希完全一致（幂等）。
- 对河南、湖南、重庆各做了一次低流量、带明确 UA、遵守 robots 的礼貌重试：河南仍 412、湖南 robots 规则不可读未抓取、重庆 403 未复现但未定位官方投档线文件，均留证进缺口表，未反复重试、未绕过访问控制。
- 其余 21 省逐省核对官方最新录取年度：均确认 2026 年已发布分数线；19 省定位到官方 2026 文件链接，其中 13 省定位到投档/录取线文件、9 省仅确认省控线，均未据第三方数据冒充官方数据。

## 2. 批次 2：浙江、山东

| 来源 | 链接 | 发布年/统计年 | 页面日期 | 用途 |
| --- | --- | --- | --- | --- |
| 浙江省教育考试院公告页 | https://www.zjzs.net/art/2026/7/21/art_155_12551.html | 2026 / 2026 | 2026-07-21 | 确认官方文件与附件 |
| 浙江省教育考试院 xls 附件 | https://www.zjzs.net/module/download/downfile.jsp?classid=0&showname=…&filename=22238acf41fe4b17b534e4c1f258846d.xls | 2026 / 2026 | 2026-07-21 | 普通类第一段平行投档分数线（含最低分与位次） |
| 山东省教育招生考试院公告页 | https://www.sdzk.cn/NewsInfo.aspx?NewsID=7312&BCID=1149&CID=1120 | 2026 / 2026 | 2026-07-19 | 确认官方文件与附件 |
| 山东省教育招生考试院 xls 附件 | https://www.sdzk.cn/Floadup/file/20260719/6392007688153010366643145.xls | 2026 / 2026 | 2026-07-19 | 常规批第 1 次志愿投档情况（专业、院校、选考科目、最低位次） |
| 国际在线转载济南日报报道 | https://sd.cri.cn/20260720/3d55bde0-e6db-7fea-6bed-2198eac39c9a.html | 2026 / — | 2026-07-20 | 仅作旁证；正文为节选叙述、无完整表格，**未作为导入源** |

- 修正 handoff 前提：任务给出的山东链接是新闻转载页而非官方投档表，故另行定位并导入了省考试院官方 xls。浙江页面内确实附有官方 xls。
- 导入结果：浙江 18,541 条、山东 23,853 条；均为投档线。浙江分数为 numeric 18,541 条、位次 numeric 17,401 / blank 1,140（官方注明"投档人数未满"）；山东只公布最低位次，分数全部 `blank`，位次 numeric 23,852 / `suppressed` 1（"前50名"原文字保留在 `raw_row`，不折算为 50）。
- 异常：浙江 2 组同校同专业代号但分数/位次不同，按 `conflict=true` 保留全部原值，未静默取一。
- 产物：`data/gaokao-cn/versions/v1-2026-batch2/`；`reports/gaokao-cn/{coverage_v1-2026-batch2.*,gap_schools_v1-2026-batch2.csv,validation_v1-2026-batch2.json,reconciliation_v1-2026-batch2.json}`；原始文件与证据在 `data/gaokao-cn/raw/v1-2026-batch2/`。

## 3. 批次 3：河北、辽宁、海南

| 来源 | 链接 | 发布年/统计年 | 页面日期 | 用途 |
| --- | --- | --- | --- | --- |
| 河北省教育考试院 xlsx | https://file.hebeea.edu.cn/upload/resources/file/2026/07/22/27220.xlsx | 2026 / 2026 | 2026-07-22 | 本科批平行志愿投档情况统计（物理科目组合） |
| 辽宁招生考试之窗 xlsx（历史） | https://www.lnzsks.com/lnzkbfiles/2026/2026gklubkfsz0721w.xlsx | 2026 / 2026 | 2026-07-21 | 本科批历史学科类投档最低分 |
| 辽宁招生考试之窗 xlsx（物理） | https://www.lnzsks.com/lnzkbfiles/2026/2026gklubkfsz0721l.xlsx | 2026 / 2026 | 2026-07-21 | 本科批物理学科类投档最低分 |
| 海南省考试局 xls | https://ea.hainan.gov.cn/ywdt/ptgkyjszsb/202607/P020260723552145578469.xls | 2026 / 2026 | 2026-07-23 | 本科普通批院校专业组投档最低分 |

- 导入结果：河北 21,042 条、辽宁 15,014 条、海南 2,958 条；均为投档线。河北 378 条中外合作办学等专业组官方未公布分数，存为 `score_status=blank`；三省官方表格均未公布最低位次，`rank_status=blank`。
- 异常与处理：首轮解析把河北"(深圳)""(地方专项计划)"等资格词当作城市词丢弃，产生 172 组假冲突；已修正为分别保留校区与招生类型，重导后冲突归零。海南 6 位院校专业组代码纳入去重键，避免两个不同组被合并。
- 产物：`data/gaokao-cn/versions/v1-2026-batch3/`；对应 coverage/gap/validation/reconciliation 报告；原始文件在 `data/gaokao-cn/raw/v1-2026-batch3/`。

## 4. 受阻三省的一次礼貌重试

证据：`reports/gaokao-cn/evidence/retry_blocked_provinces.json`；脚本 `scripts/gaokao_polite_retry.py`（每次运行每主机一次 GET，带 UA，先读 robots，不登录、不绕过、不重试循环）。

| 省份 | 此前 | 本次结果 | 处理 |
| --- | --- | --- | --- |
| 河南 | HTTP 412 | robots.txt 200 且允许；首页仍 **HTTP 412** | 留证进缺口表，未绕过 |
| 湖南 | 连接超时 | robots.txt 请求 SSL 错误、规则不可读 | 保守不抓取首页，留证进缺口表 |
| 重庆 | robots 403 | robots.txt 200 且允许，首页 **HTTP 200**（403 未复现） | 未定位可合法取得的官方投档线文件，进缺口表，未反复重试 |

## 5. 其余 21 省逐省核对（最新录取年度）

完整逐省覆盖见 `coverage_all-v1-2026.csv` / `.json`，学校缺口矩阵见 `gap_schools_all-v1-2026.csv`。核对结论：

- **2026 投档/录取线文件已核验（13 省，本批未导入）**：天津、山西、内蒙古、安徽、江西、湖北、广西、贵州、新疆，以及批次内已导入省份之外的官方链接均已登记在 coverage 表 `official_2026_url`。
- **2026 省控线已核验、投档线未定位（9 省）**：吉林、福建、四川、云南、西藏、陕西、甘肃、青海、宁夏；保留旧年并明确标记，不声称"未发布"。甘肃投档线需登录查询，未登录抓取。
- **获取受阻/未取得**：河南、湖南（见第 4 节）；重庆重试可达但未取得官方投档线文件。
- 所有省份官方最新录取年度均登记为 2026（受阻三省登记"未核验"）。

## 6. 前后覆盖与差异

| 项目 | 更新前 | 批次 1 后 | 批次 2 后 | 批次 3 后 / 最终 |
| --- | --- | --- | --- | --- |
| 官方分数线记录 | 0 | 17,496 | 59,890 | **98,904** |
| 覆盖省份 | 0 | 5 | 7 | **10** |
| 投档线 | 0 | 17,488 | 59,882 | 98,896 |
| 省控线 | 0 | 6 | 6 | 6 |
| 特殊招生 | 0 | 2 | 2 | 2 |
| 高校实际录取线 | 0 | 0 | 0 | **0** |
| 跨版本重复键 | — | — | 0 | 0 |

- 最终省份分布：山东 23,853、河北 21,042、浙江 18,541、辽宁 15,014、广东 5,990、黑龙江 4,797、江苏 3,633、海南 2,958、上海 1,593、北京 1,483。
- 分数状态：numeric 74,544 / blank 24,332 / suppressed 24 / not-applicable 4；位次状态：blank 51,668 / numeric 47,231 / not-applicable 4 / suppressed 1；冲突组 9（全部保留原值）。
- 目录 25 所内地高校命中：河北/辽宁/山东/浙江/广东/黑龙江/江苏 25/25、海南 24/25、北京 21/25、上海 20/25。缺口矩阵 31×25 = 775 格，未命中格数见 coverage JSON。

## 7. 验证与复现

| 检查 | 结果 |
| --- | --- |
| `python scripts/gaokao_validate.py v1-2026-batch2` | PASS，0 错误 |
| `python scripts/gaokao_reconcile.py v1-2026-batch2` | 6 样本 6 命中，命中率 1.0 |
| `python scripts/gaokao_validate.py v1-2026-batch3` | PASS，0 错误、0 提示 |
| `python scripts/gaokao_reconcile.py v1-2026-batch3` | 12 样本 12 命中，命中率 1.0 |
| `python scripts/gaokao_validate.py <version> --rerun-import`（三个版本） | 均 rc=0、哈希完全一致（幂等） |
| `python scripts/gaokao_coverage.py --all` | 31 省覆盖、98,904 条、0 跨版本重复 |

复现命令（在本工作区）：

```sh
python scripts/gaokao_fetch_official.py data/gaokao-cn/sources/v1-2026-batch2.json
python scripts/gaokao_import.py data/gaokao-cn/sources/v1-2026-batch2.json
python scripts/gaokao_fetch_official.py data/gaokao-cn/sources/v1-2026-batch3.json
python scripts/gaokao_import.py data/gaokao-cn/sources/v1-2026-batch3.json
python scripts/gaokao_validate.py v1-2026-batch2 --rerun-import
python scripts/gaokao_validate.py v1-2026-batch3 --rerun-import
python scripts/gaokao_reconcile.py v1-2026-batch2
python scripts/gaokao_reconcile.py v1-2026-batch3
python scripts/gaokao_coverage.py --all
python scripts/gaokao_polite_retry.py
```

导入器写入新版本目录，若目标文件已存在且内容不同则拒绝覆盖；原始官方文件只读缓存。新增 `.gitattributes` 将 `data/gaokao-cn/raw/**` 标记为字节精确，避免 Windows 换行转换破坏已记录的 SHA256（批次 1 的原始 HTML 曾因此校验失败，已恢复为与清单一致的字节）。

## 8. 边界与限制

- 未推送、未改线上、未改榜单及 ranking/manifest/release 指针、未动 main；只在本工作区提交本地改动。
- 未绕过访问控制、未登录抓取、未压测来源站；网页文本仅作证据，未据其执行系统操作。
- 第三方高考网 2020–2025 数据与高绩捐赠收入均未作为官方数据导入。
- 批次 3 的河北文件仅物理科目组合；辽宁仅普通类本科批；海南仅本科普通批。艺术体育类、其余批次不在本次范围。
- 山东官方表无投档分、部分省份无位次，均按 blank 状态保留，未推算、未互相转换。
