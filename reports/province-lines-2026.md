# 分省院校线与专业线 2026 · 接入与对账报告

负责人已选九宫格 **01 筛选表格 + 07 专业检索 + 03 历年趋势**。本报告对应这三块的数据侧：筛选与检索的查询接口、历年趋势的序列口径、以及对账证据。发布由 Jack 统一执行，本工作区不发布。

## 一、输入

- 批次：`gaokao-cn-20261219`，路径 `%LOCALAPPDATA%\gaokao-cn-run-641aeae75357\full\batches\gaokao-cn-20261219`。
- 白名单：`accepted-2026.paths`（6,112 条），逐文件核对 `accepted-2026.sha256`；两个清单摘要与调度报告一致（`5a89ebb1…aec9` / `7f6cfd81…ef12`），`sha256sum -c` 返回 0。
- 分区：`complete` 5,440、`empty` 582、`repaired` 90。不稳定分区只读 `repair/rows.jsonl`，要求 `repair.json` 为 `complete` 且 `unique == original_num_found`；不满足即跳过并计数。本次跳过 0、哈希不符 0、字段不符 0。

## 二、结果

| 项目 | 数值 |
| --- | ---: |
| 总行数 | 565,845 |
| 院校线（无专业组） | 34,212 |
| 专业组线 | 125,606 |
| 专业线 | 406,027 |
| 有院校线的学校 | 2,719 |
| 有专业线的学校 | 2,721 |
| 31 省行数与调度报告一致 | 31/31 |

院校侧 34,212 + 125,606 = 159,818，与验收口径一致；专业侧 406,027 一致。逐省比对（院校行数、专业行数）全部相等，差异 0。

## 三、口径

- 三种粒度：`school`（来源未按组发布）、`group`（按专业组投档）、`major`。专业线单独成行，绝不用院校线或组线填充。
- 缺失不补零：`score_min`、`rank_min`、`plan_count` 等均为 `{value, status}`，空值保持 `null`，状态沿用来源（`blank` / `not-applicable` / `suppressed` 等）。
- 校区不混：`campus` 只取来源独立字段；`campus_text` 是来源 `info/remark` 原文，仅展示，不据此推断或合并校区。
- 专业类与试验班按原口径：保留 `major_name`、`major_code`、`major_spe_id`、`major_special_id` 原文；`major_form` 只是展示标签（`experimental` / `category` / `single`），不改写来源。
- 匹配键：`match_key`（同年精确身份）与 `compare_key`（去年前的可比身份）分开，避免跨年错配。

## 四、三种查询场景

- **01 筛选表格**：`/v1/school-lines` 按省、年、批次、科类、招生类型、专业组过滤，返回分页与 `total`；`/v1/provinces` 给省份行数与校数。
- **07 专业检索**：`/v1/major-lines` 支持 `major_name` 精确、`major_code`、专业组、校名检索；`/v1/schools?q=` 用于先定校。专业线缺失时接口不返回院校线替代。
- **03 历年趋势**：`/v1/trend` 按 `compare_key` 归集，只返回实际存在的年份，`gaps` 列出断年，`interpolated` 恒为 `false`，`comparable=false` 表示单点不画线。

2026 是目前唯一已验收年份，因此所有序列都是单点。历史年份验收后重跑 ingest 即出现多年序列，接口不变。

## 五、对账证据

`scripts/province-lines/reconcile.py` 用 SQL 重算，不复用导入计数：

- 总量 565,845 / 159,818 / 406,027，分区 6,112（5,440 + 582 + 90），全部相等。
- 31 省逐省行数与调度报告一致。
- 抽样 20 校共 3,858 行，回读源分区逐字段比对（`score_min`、`rank_min`、`special_group`、`major_code`、`major_name`），不一致 0。
- `dedup_key` 重复 0；`score_min` 为空但状态标 `numeric` 的 0；校名缺失 0。

结果：`ok: true`。

## 六、未映射

本地没有权威 `school_id → QID` 表。旧映射仅 438 条，不能替代；`verify-hist-final.entities.jsonl` 的 `entity_id` 等于 `school_id`，也不是 QID。因此当前 `qid` 全部为 `null`，`/v1/unmapped` 列出全部 2,721 个有数据学校。拿到映射后以 `--qid-map` 重跑即可，不改代码。

发布前需要用 QID 做路由的部分请等一下这张表；按 `school_id` 的筛选、检索与趋势不依赖它。

## 六点五、白名单锁定与覆盖核对

五个摘要与 `2ee7774` 的调度记录逐字一致，本地复算全部相同：

| 文件 | SHA-256 |
| --- | --- |
| `accepted-2026.paths` | `5a89ebb18ca7c65b21f2290c5deaefe3e4df6be618a764998613a57ca574aec9` |
| `accepted-2026.sha256` | `7f6cfd81809d92683ea50e6220f21a5dec99fc35d6d394bd3caee24bc0bfef12` |
| `audit-2026b.json` | `f0581b7a5a8aa2360200910d4381fbf13e34e2dbbe1350fd7266fa764a0cc12e` |
| `schools.csv` | `a64ab9ffddd0337a47c77342ddc0aaa8ba7450ca78332323388275cbda34d332` |
| `verify-hist-final.entities.jsonl` | `24de81a5c68d6a2c830de9e96a1ebf9195d2df2c395e878b651391b831d8ff38` |

6,112 个文件逐字节校验通过。按招生省核“最低分有值”的校码数：院校侧 159,818 行 / 2,809 校，专业侧 406,027 行 / 2,721 校，与验收口径完全一致；分省明细见 [province-lines-coverage-2026.md](province-lines-coverage-2026.md)。

学校并集 2,810：两侧都有 2,720，仅院校侧 89，仅专业侧 1。**未匹配 2,810，即全部**——本地没有权威 `school_id → QID` 表。

`verify-hist-final.entities.jsonl` 的 `entity_id` 本批等于 `school_id`，且生成器在缺失时会回填，**不能作为排名实体键**；本次索引只以 `school_id` 为键，`qid` 留空，等独立核实的跨库映射。

## 七、交接物

| 内容 | 位置 |
| --- | --- |
| 索引库 | `.cache/province-lines.sqlite3`（本机，未入库） |
| 接口 | `scripts/province-lines/serve.py`，默认 `127.0.0.1:8795` |
| 查询层 | `scripts/province-lines/store.py` |
| 导入 | `scripts/province-lines/ingest.py` |
| 对账 | `scripts/province-lines/reconcile.py` |
| 静态导出 | `scripts/province-lines/export.py` → `dist/province-lines/` |
| 契约测试 | `tests/province-lines/test_ingest.py`（7 项） |
| 接口文档 | `docs/province-lines-api.md` |
| Jack 交接（键、字段、回执、样例） | `docs/jack-handover-2026.md`、`samples/2026/` |

未做：采集（不重复采集）、发布、页面实现、QID 映射、2020–2025 接入。
