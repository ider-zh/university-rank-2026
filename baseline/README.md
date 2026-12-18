# UniRank 阶段 0：千校排名基线校验（离线交付）

本目录是阶段 0「核对基线」的全部交付物，位于独立 Git 工作区 `unirank-baseline`（分支 `jack/unirank-baseline`）。全程离线：只读取本地冻结快照与本地夹具，不联网、不改其他工作区、不碰新闻/图片工作区、不改线上数据。

放行标准（任务原文）：「重现当前千校及来源分数，说明所有差异。核实旧学科版本、历史估算和师资异常。」

> 设计计划附件已读取：`G:/Users/ider/AppData/Roaming/orca/agent-session-attachments/ddbe58fe-896f-459a-a1a1-550636f65636/UniRank-design-v2-20261218.md`，第 7 节阶段 0 行（交付四项 / 放行标准）与第 2 节「现有资料还在哪里」已对照；`sourceScore/siteRank` 口径与仓库现有代码/docs 交叉核对一致。

## 输入（冻结版本）

- release id：`catalog-20260913T072051Z`（日期 2026-09-13T07:20:51Z）
- 源快照：`20251201`；状态：`provisional`；收录：1,000 所
- 版本指针：`src/data/release.json = sample-20260913T072051Z`（命名前缀与数据目录不一致，日期一致，已记录）
- 冻结副本：`baseline/frozen/`（6 个文件，SHA256、字节数、列名与字段口径见 `FROZEN.md`）
- 原始只读路径：`public/data/catalog-20260913T072051Z/{ranking,manifest}.json`、`reports/catalog-20260913T072051Z/quality.json` 及 `population-backfill/`；备选只读来源 `192.168.1.229:/home/ider/workspace/UniDataPipeline/dist/` 未使用（仓库内已含同版本）。

## 如何运行

Python 3.8+，仅标准库（见 `tools/DEPENDENCIES.md`；`requirements.txt` 为空）。下面的 `PY` 在实测环境为 `/c/Python314/python`；其他环境可用 `python3`。

```sh
# 在工作区根目录执行；PY=/c/Python314/python（或 python3）
PY=/c/Python314/python

# 1) 生成差异清单（默认读 baseline/frozen/，输出到 baseline/reports/）
$PY baseline/tools/verify_baseline.py
#   退出码 0 = 0 条错误；1 = 存在错误。可用 --out-dir 改输出目录。

# 2) 运行离线夹具测试
$PY -m unittest discover -s baseline/tests -p 'test_*.py' -v

# 显式指定输入（等价命令，便于复用到其他快照）：
$PY baseline/tools/verify_baseline.py \
  --ranking baseline/frozen/ranking.json \
  --manifest baseline/frozen/manifest.json \
  --quality baseline/frozen/quality.json \
  --release-pointer baseline/frozen/release-pointer.json \
  --population-summary baseline/frozen/population-summary.json \
  --population-unresolved baseline/frozen/population-unresolved.json \
  --out-dir baseline/reports
```

输出：`baseline/reports/baseline_diff.json`（结构化，含冻结元数据）、`baseline_diff.csv`（扁平差异行）、`baseline_diff.md`（可读清单）、`institution_mapping.csv`（机构映射台账，1,105 行）。

## 四项交付对照（设计计划书第 7 节阶段 0）

| 阶段 0 交付 | 成文位置 | 状态 |
| --- | --- | --- |
| 数据来源台账 | `docs/source_ledger.md`；哈希/字节/字段口径明细见 `FROZEN.md` | 已补齐：含路径、版本、SHA256、字段口径，并对照第 2 节逐来源登记 |
| 评分依赖 | `docs/scoring_dependencies.md` | 已覆盖：可复算列口径/权重版本/依赖字段 + 四类缺口 |
| 机构映射 | `docs/institution_mapping.md`；机器可读 `reports/institution_mapping.csv` | 已补齐：QID↔来源名次↔12 组折叠重复↔Q859363 冲突排除↔师生缺口 79 条 |
| 冻结当前版本 | `FROZEN.md`；冻结副本 `frozen/` | 已覆盖：release/日期/快照/6 份文件哈希与口径 |

## 实测结果摘要

- 校验发现 **13** 项：**错误 0 / 警告 0 / 信息 13**；其中**通过项 7**、**已解释差异 6**。
- 测试：**10 项全部通过**（含一项对真实冻结基线的零错误复核）。
- 通过项：`FREEZE_OK`、`ID_UNIQUE_OK`（1,000 条 QID 唯一非空）、`RECORDS_OK`（与 `selectedIds` 完全一致、无被排除记录泄漏）、`SITE_RANK_OK`、`SOURCE_RANK_OK`、`SOURCE_SCORE_OK`、`SCORING_DEP_OK`。
- 关键差异（均已解释，带证据位置，详见 `baseline_diff.md` / `.csv`）：
  1. 选择漏斗 16,149 源行 → 16,133 源实体 → 10,555 身份通过 → 9,696 资料质量通过 → 1,000 收录。
  2. 12 组完全同分重复记录折叠，保留最小来源名次，造成来源名次间隔。
  3. 1 组分数冲突隔离：Sciences Po `Q859363` 的 `academic_score/total_score` 在不同行不一致，未进入榜单。
  4. `sourceRank` 最大 1,070 而记录仅 1,000；空缺 100% 由折叠重复、排除、准入/质量过滤解释（其中过滤 62 条：quarantined 51 / rejected 7 / eligible 但质量失败 4），无未解释空缺。
  5. `siteRank` 1–1,000 无并列、无逆序，按 `round(sourceScore*1e12)` + QID 稳定排序复算 0 条不一致。
  6. `sourceScore` 全部 ∈ [0,1]，与五维默认权重加权和最大偏差 5.6e-17（容差 1e-9）。
  7. 20 个学科榜均为 `legacy-2025` 旧版；师资/学生人数存在 THE 估算与历史院校，师资异常未重算。

## 评分依赖与缺口

可复算：`sourceScore`、`siteRank`、自定义调权名次（公式、权重版本、依赖字段见 `docs/scoring_dependencies.md`）。
缺口（无法离线复算，需原始依据）：`metrics.*` 的原始来源分数与归一化分母/版本、`sourceRank` 上游完整排名表、20 个 `legacy-2025` 学科评分明细、师资/师生人数的原始分母与异常口径（50 条 THE 估算、6 所历史院校）。缺口不影响阶段 0 对「重现千校与来源分数」的放行，但「核实旧学科版本、历史估算和师资异常」仅限核实其存在与口径边界，未冒充已验证结论。

## 已知边界

- 工具仅校验冻结数据内部一致性与可复算列，不评价业务准入规则本身的正确性。
- 版本指针命名 `sample-` 与数据目录 `catalog-` 前缀不一致（日期一致）；本次以数据目录 release id 为准。
- 设计计划书第 2 节中 OpenAlex/Nature Index、NCES、THE/HESA、国内数据、官网与新闻等来源只登记位置与边界，未离线核对、未参与本次复算；按第 7 节末段「实施前逐项登记」处理。
