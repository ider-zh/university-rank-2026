# 229 离线构建记录 · 2026-12-30

最终版本共 26,285 条，逐条验证有 Wikipedia sitelink，三期均通过原版 roster_client 的完整读取。实跑耗时 5 分 53 秒，持久输出约 2.6 MiB。229 上的版本目录为

```text
/mnt/nvme1/wikidata-research/unirank-university-seeds/wd20261207-asof20261230-mzlh2S7P-names/releases/f0f9b34935ce43394b3580f5b4c375038136ee59a237c6950b26d8d99b329b7c/
```

| 文件或成员集合 | SHA256 |
|---|---|
| manifest.json，亦为 release ID | `f0f9b34935ce43394b3580f5b4c375038136ee59a237c6950b26d8d99b329b7c` |
| lifecycle.json | `52f72888e33ea19e27a8222b09ea4b53c1a99847fb9a24eef4db9c0105b17c84` |
| 2026-12-30 和 2026-12-31 的 jsonl.gz | `6177959d69fd644566f17d7bbcea1a1c1b98c4d809a536ec7911aff3b094f550` |
| 上述两期 qidDigest | `fb0aa1fd5f5dc6e7f000925078714648b1140090e954ef81cc5e70ab7304ed14` |
| 2027-03-01 的 jsonl.gz | `f5b29d6e30f001c099dc139ef21c8126d867ed9940af9b1d8f03b0c2eb994731` |
| 2027-03-01 的 qidDigest | `95dfd9e416b5c5c7bd1149343298be42e601de23e839b701f87483076254f56f` |

## 范围和复跑

基线为 `ce8dce6bfb44e9ca1402fa2a7b6f70b2fe12ce09`。实际构建使用 `e19aeb0d2b46f6c3da40a4f01bca8d46778b3dae` 的 Git 归档。测试补充提交为 `f95b627e3b70f1807d96e76210fed1d3004f6b68`。两个提交的 backend 内容相同。源码和测试均在 229 的独立临时目录解包。未在既有工作区执行或改写项目代码。

按[工作流命令](wikidata-seeds.md)执行，实跑批次号为 `wd20261207-asof20261230-mzlh2S7P-names`，北京时间起算日为 2026-12-30。运行前 `df -h` 显示 NVMe 可用 365 GB，home 和 /tmp 所在盘可用 405 GB。NVMe 根目录无创建权限，产物放在可写的 wikidata-research 下。首次只读枚举站点遇到文件描述符限制，后续 SSH 会话设 `ulimit -n 32768`。Python 3.13.0，duckdb 1.4.4，pytest 9.0.2，DuckDB CLI 2.0.0。隔离运行使用 `STATUS_ENABLED=0`、`PYTHONDONTWRITEBYTECODE=1` 和独立的 UNIRANK_ROSTER_ROOT、UNIRANK_DATA_ROOT。

| 输入 | SHA256 |
|---|---|
| full-20261207/manifest.json | `3931926d7c6d5a6dd863c6dd8bd7a83b111ca065986b1485c79a3cc7ebae6af1` |
| query.duckdb | `40e80e6aef5ce3284c384367335b9448a949586fb24de6c60bdd95679aa2db9c` |
| accepted_institution_classes.json | `17e7683e4359c1842a2c883e2956b3d227b3ba8be8728034908d07fee2531f33` |
| taxonomy_decisions.json | `f27accc8e91f03a12099e6b5eb283c59d8f0013917c36a3928b26d4321eaacf6` |
| DuckDB CLI | `c41f957db5645d545a9caef430994cf262d24fad9297fef70c691395aadb43fb` |

只读检查 `sitelinks` 得到 snapshot_id、entity_id、site_key、title、sitelink_json 五个 VARCHAR 列。全库 960 个站点键，364 个在白名单内。另有 11 个以 wiki 结尾的键，包括 abstractwiki、commonswiki、foundationwiki、mediawikiwiki、metawiki、outreachwiki、sourceswiki、specieswiki、wikidatawiki、wikifunctionswiki、wikimaniawiki。仅凭后缀会误收。最终构建仅从旧 release 的已验证种子文件读取名称和别名。

## 成员核对

首次独立试跑只使用 sitelink 标题，成员相同，但 3,867 条与旧别名没有交集。该对照版本保留在同级批次 `wd20261207-asof20261230-mzlh2S7P`，摘要为 `1ab357677657cb3befee4f1e6c9d5c87a7c4eab54210e519e73b8441b46e2b1d`。最终版本启用 `--names-from`，逐期核对原 title、原 aliases 和 pool 全部保留。12 月 30 日有 3,867 条补充别名。P297 优先取 preferred 后，主池国家代码与旧版完全一致。医学池 927 条由 ZZ 补为两位国家代码，余下 50 条仍为 ZZ。临时 SQL 数据、验证指针和归档工作目录已清理。

旧版位于 `/home/ider/workspace/unirank-alumni/253/rosters/releases/db46ea2d65ced6efcbb94cf786deb2ba6fb763a9a73f9c8c32965be89ed08eb8/`。按 2026-12-30 读取旧版时选中 2026-12-26，种子文件 SHA256 为 `43e3471c770ae240cfc16ad2b21e992e66f61f45de2c230b1779a23ee6b9a935`。两版候选全集均为 41,486，主池 39,790、医学补充池 1,696。成员摘要为 `712ff924e1a0d6862088cf5a07989213c75a30a1c83abc442678e865e16507bb`。

| 北京时间生效日 | exclude | review | 生命周期放行 | 放行后无 Wikipedia | count = site | 主池 | 医学池 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 2026-12-30 | 2,145 | 223 | 39,118 | 12,833 | 26,285 | 25,308 | 977 |
| 2026-12-31 | 2,158 | 210 | 39,118 | 12,833 | 26,285 | 25,308 | 977 |
| 2027-03-01 | 2,159 | 210 | 39,117 | 12,833 | 26,284 | 25,307 | 977 |

12 月 30 日放行 39,117 个 allow 和 1 个 future，与 `pool/extract.json` 同口径。排名 send 另计 18,425。12 月 31 日有 13 项从 review 转为 exclude，种子不变。Q482703 釜山教育大学有 6 个 Wikipedia 站点，2027-03-01 才按 P576、P7888 退出。Q3044628 利比里亚大学保留，国家代码 LR。

| 12 月 30 日状态 | 有 Wikipedia | 无 Wikipedia |
|---|---:|---:|
| allow | 26,284 | 12,833 |
| future | 1 | 0 |
| exclude | 1,836 | 309 |
| review | 172 | 51 |

从旧全集独立提取 QID，检查其成员摘要与新全集一致，再用只读 DuckDB 对全部 QID 回查未过滤的站点键。按新 `lifecycle.json` 逐期应用 schedule，与含白名单站点的集合求交，并逐期同 `seed_catalog` 和旧版同日 site=1 集合比对。交叉情形按生命周期优先计数，309 + 51 个无 Wikipedia 链接且已拦截的实体只计入 exclude 或 review。可按下表复核 12 月 30 日差集。

| 旧集合 | 与新种子交集 | 仅旧集合 | 仅新种子 |
|---|---:|---:|---:|
| 39,118 条全量 | 26,285 | 12,833 | 0 |
| 26,285 条 site=1 | 26,285 | 0 | 0 |
| 12,833 条 site=0 | 0 | 12,833 | 26,285 |

旧版 `bool(links)` 依赖上游已筛过的 links。本快照中严格站点判断与旧 site=1 的双向差集为空。被剔除的 12,833 个 QID 中，12,538 个没有任何 sitelink，295 个只有其他项目。其他项目中 commonswiki 出现 290 次，ruwikinews 5 次，specieswiki 2 次，itwikivoyage 和 enwikivoyage 各 1 次，部分 QID 有多个项目。

旧获批 1,000 校中 994 校仍在种子内。其余 6 校均有 Wikipedia 记录，原因如下。

| QID | 学校 | Wikipedia 站点数 | 处理依据 |
|---|---|---:|---|
| Q15574 | University of Adelaide | 34 | exclude，P1366、P576、P7888 |
| Q15576 | University of South Australia | 23 | exclude，P1366、P576、P7888 |
| Q3443159 | University of the Sciences in Philadelphia | 3 | exclude，P1366、P7888 |
| Q772421 | St George's, University of London | 12 | exclude，P1366 |
| Q587326 | Tokyo Institute of Technology | 38 | review，explicit_no_end |
| Q6423659 | Knoxville College | 2 | 全集外。单查有 enwiki、ptwiki 和 Commons。P31 为 Q15243209、Q189004、Q3914，未命中准入类别、三榜 ID 或医学补充 |

## 回归与验收

在 229 的归档根目录运行，P 取工作流中的虚拟环境解释器。

```sh
"$P" -m pytest -q -p no:cacheprovider -o pythonpath=tests --import-mode=importlib \
  tests/wikidata_seeds_test.py tests/institution_pool_test.py tests/data_batch_test.py \
  tests/*roster*_test.py backend/agents/profiles/tests/test_roster.py -rs
"$P" -m unittest discover -s tests -p 'shared_rosters_test.py'
"$P" -m unittest discover -s tests -p 'status*_test.py'
```

- 指定 Python 测试集 42 项通过，另有 4 个子测试通过。扩展运行在同一 pytest 命令追加 `tests/lifecycle_test.py tests/institution_eligibility_test.py`，共 58 项通过、1 项跳过、4 个子测试通过。相同扩展范围在基线去掉新增测试文件后为 51 项通过、1 项跳过、2 个子测试通过。均无失败。跳过项为 `tests/lifecycle_test.py::Cases::test_frozen` 所需的 LIFECYCLE_ARCHIVE 未配置。
- 单独运行 shared_rosters 20 项通过，已计入 pytest。状态测试 77 项通过。基线加上新缺失声明用例后，P7888 和 P582 两个子测试均复现漏检，修复后通过。使用原生 CLI 对同一合成库重复构建两次，摘要一致。
- Windows 工作树运行 `npm run contracts:check` 核对 5 份契约。临时归档中根和 backend 离线安装锁定依赖，`node --test tests/status-contract.test.mjs tests/status-campus-contract.test.mjs tests/news-roster.test.mjs` 在 Windows 和 229 各 9 项通过。范围限于离线候选、名单、批处理与状态契约，未做全站构建和前端测试。

## 后续在 227 使用前

这次全程离线，未连接 227，未推送、部署、启停服务、改队列或切换发布。源和本次清单均为 `publication_allowed=false`。后续使用需要另行授权，并核对使用范围及发布条件。

1. 仅供种子读者时，在 227 建独立的 rosters 根目录。把版本目录复制到其 releases 下，复核清单 SHA256、全部文件、各期 QID 和别名。用独立 current 和 UNIRANK_ROSTER_ROOT 验收 Research 和扫描读者。确认有效日、旧版回退和状态监控后，再为这组读者安排切换。
2. 若要替换共享 current，先准备完整共享版本。保留已批准的榜单、新闻和身份输入，补齐 universe 数据、labels、生命周期输入及对应 pins、ranked_university_union 和逐期 wiki-refresh。按获批顺序复算 refresh 与种子的交集。组合后重新计算文件及清单摘要，使用新的 release ID。
3. 在隔离队列副本对齐站点字段、生命周期元数据及 `bind.py` 的 university_seeds 视图。旧视图只剔除 life133_block，仍含 site=0。需同时落实站点条件，验证 `check_views`、`monitor.rank_scope`、队列领取约束、跨日生效、`eligible_refresh` 及其他读者。保留既有历史记录和生命周期规则。
4. 获批变更窗口内备份原指针和一致的队列状态，按已验证方案协调队列与读者切换。复查成员摘要、各池计数和任务状态，异常时同步回退到原版本与匹配的队列状态。
