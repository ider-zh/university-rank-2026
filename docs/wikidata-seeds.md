# 从 Wikidata 生成 university_seeds

在 Linux 仓库根目录运行。使用与查询库兼容的 DuckDB CLI 和已安装 duckdb 的 Python。输入为通过审计的完整查询空间及同批的两份类别文件。先确认可用空间，`OUT` 指向尚不存在的新目录。每次重跑更换 `RUN` 和 `OUT`。

```sh
df -h /mnt/nvme1 /home/ider
export STATUS_ENABLED=0 PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1
P=/home/ider/workspace/UniDataPipeline/.venv/bin/python
CLI=/home/ider/wikidata-research/data/tools/duckdb-2.0.0/duckdb
WD=/mnt/nvme1/wikidata-research
SPACE=$WD/full-20261207
REVIEW=$WD/university-seeds-20261026-v2.1/review
SHA=3931926d7c6d5a6dd863c6dd8bd7a83b111ca065986b1485c79a3cc7ebae6af1
NAMES=/home/ider/workspace/unirank-alumni/253/rosters/releases/db46ea2d65ced6efcbb94cf786deb2ba6fb763a9a73f9c8c32965be89ed08eb8
RUN=wd20261207-asof20261230-$(date +%s)
OUT=$WD/unirank-university-seeds/$RUN
sha256sum "$SPACE/manifest.json" "$REVIEW/accepted_institution_classes.json" "$REVIEW/taxonomy_decisions.json"
"$P" -m backend.pipelines.batch university-seeds "$RUN" "$SPACE" "$SHA" \
  "$REVIEW/accepted_institution_classes.json" "$OUT" \
  --taxonomy "$REVIEW/taxonomy_decisions.json" --cli "$CLI" --as-of 2026-12-30 \
  --names-from "$NAMES"
```

`batch.py` 将 `university-seeds` 映射到 `backend.ranking.rosters.wikidata`，沿用 ranking 的心跳、任务结果和成功时一份产出的计量。旧 `rosters` 任务继续调用 `rosters.build`，固定输入校验独立。新任务第一行统计来自临时候选池，最后一行是 release ID。结果位于 `$OUT/releases/<manifest.json 的 SHA256>/`。临时池、SQL 工作库和验证指针随构建结束清理。通过验证后同文件系统原子改名，已有文件、目录或软链接均拒绝覆盖。

## 名单口径

1. 沿用 [pool](offline-pool.md) 的直接类型、榜单 ID 和医学补充候选。核对类别与 taxonomy，校验根清单及审计标志。P576、P1366、P7888、P582 和已停办类型的有效值声明在事实和生命周期证据之间按声明 ID、主体、属性、等级和数据交叉核对。
2. `--as-of` 是北京时间起算日，格式 YYYY-MM-DD。保存 `lifecycle.timeline` 生成的时间表，起算日默认 allow 的行省略。`schedule` 按生效日累积，exclude 计入 excluded，review 计入 held，allow 和 future 继续参与站点筛选。起算日这一集合与同输入同日的 `pool/extract.json` 相同。后续每次状态变化生成新 period，读者取不晚于查询日的最新 period。排名用的 send、独立性和院系判断均不参与种子选择。
3. 同时查询主池和医学池 QID 的 `wd.sitelinks`。至少一条记录的 `site_key` 精确命中 Wikipedia 项目白名单即保留，重定向照收。白名单包含 20261207 快照中核对过的 364 个站点，含 simplewiki、zh_min_nanwiki 等。Commons、Wikispecies、Wikidata、Meta、测试站、各语种 Wikisource、Wiktionary、Wikivoyage 等均排除。新快照应只读执行 `SELECT DISTINCT site_key FROM sitelinks ORDER BY 1`，复核新增项目并更新名单和测试。未知键默认不计入。
4. 仅将生命周期放行但缺 Wikipedia 的 QID 计入 `withoutWikipedia`。各期满足 `university_universe.count = excluded + held + withoutWikipedia + count`，`count = site = sum(pools)`。所有行 `hasWikipedia=true`。主池和医学池归属保持不变。
5. 默认名称来自同快照 Wikipedia sitelink。title 依次取英、中、日文非空标题，再按站点键排序取第一个非空标题，全空时保留 QID。aliases 为 title 和上述英中日标题去重排序。可选参数 `--names-from` 指向按清单摘要命名的既有 release。读者按起算日选择旧 period 并校验文件和成员。仅对同 QID 保留旧 title、合并 aliases。旧池、站点标记、国家、生命周期和成员资格均不导入。省略该参数可完全独立构建。
6. country 取唯一 P17 对应的 P297 两位大写代码，P297 优先取 preferred 等级，缺失或仍有歧义沿用 ZZ。清单 pins 记录数据库、根清单、类别、taxonomy、CLI、规则和站点名单摘要。使用外部名称时另记 `pins.names` 中的 release、文件和 SHA256。

## 复验和使用范围

以下命令在临时根目录创建 releases 和 current 链接，调用原版 `read_bundle`、`verified`、`seed_catalog`，逐期核对清单、文件、唯一 QID、成员摘要、数量、站点标志及对账式。

```sh
"$P" -c 'import sys; from pathlib import Path; from backend.ranking.rosters.wikidata import verify; verify(Path(sys.argv[1]))' "$OUT"/releases/*
```

格式为 `unirank-rosters-v1`，`scope=university_seeds`。仅供读取采集种子。这里的 universe 为候选摘要。共享名单中的正式榜单、新闻、获批输入及 wiki-refresh 另有完整契约。旧队列视图仅剔除 life133_block，直接替换共享 current 会造成成员校验或其他读者失败。参见 [229 实跑与迁移前检查](wikidata-seeds-20261230.md)。
