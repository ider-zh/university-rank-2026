# 高校新闻采集与来源发现

集成基线 `4ec01b9`。项目根目录执行 `npm ci`，使用支持 `node:sqlite` 的 Node.js 22.13 以上版本。本次用 Node.js 24.3.0 验证。XML 和 HTML 解析沿用锁文件中的 `sax`、`ultrahtml`、`entities` 间接依赖。

## 运行

```sh
node backend/pipelines/news/discovery/collect.mjs Q41506
node backend/pipelines/news/discovery/collect.mjs Q34433
node backend/pipelines/news/discovery/coverage.mjs --ids --configured --limit 100
node backend/pipelines/news/discovery/coverage.mjs --ids --offset 20 --limit 20
node --test backend/pipelines/news/discovery/*.test.mjs tests/news-api.test.mjs tests/school-news.test.mjs
```

前两条访问公开来源并打印候选数组。`--ids` 只输出逗号分隔的 QID，用于手工抽查。不加 `--configured` 可按目录顺序轮询全部学校。发现和刷新服务应使用相同的 `NEWS_STATE_DB` 绝对路径，指向私有、可写且与新闻库 `NEWS_DB` 不同的 SQLite 文件。未设置时普通采集只使用内存缓存，发现批次要求显式持久化路径或传入 state。

```js
import { collectNews } from './backend/pipelines/news/discovery/collect.mjs';
const items = await collectNews('Q34433', {
  onError: (stage, error) => console.warn(stage, error.message),
});
```

接口仍返回最多 5 条 `{title, url, publishedAt, source, language, sourceType}`，ISO UTC 时间和 BCP 47 原文语言。未知 QID 不联网。无可信新稿或全部请求失败时返回空数组，后端必须保留上次有效数据。既有 refresh 中的空批拒收、审核及 120 秒工作线程上限保持不变。采集不负责翻译、调模型或发布。

## 常规采集

- 根据当前 `src/data/catalog.json` 读取 QID、英中文名、别名、官网、国家和可用地点。官方订阅优先，使用 RSS pubDate、dc:date 或 Atom published。官网列表按栏目选择器、域名和文章路径过滤。仅日期的记录采用同日 UTC 零点，不用抓取时间或修改时间。斯坦福采用工程学院与法学院，牛津采用计算机系和数学研究所。按栏目署名，计算机系过滤招聘条目。
- 新发现的替代来源优先重新核验原文，失败时仍可读上个来源及人工配置。首个有稿的来源即返回。超过 30 天、未来时间、无效日历日期、不安全链接和超出后端字段长度的条目均过滤，按发布时间倒序、标题及去追踪参数的 URL 去重。
- 官方无结果时检索 [Futurity](https://www.futurity.org/about/)，要求卡片、机构标签与完整校名或别名一致，文末 Source 必须指向校方域名。再读 [EurekAlert 公开新闻稿列表](https://www.eurekalert.org/news-releases/browse)，要求卡片、稿件署名机构和媒体联系邮箱域名相符，仅使用原文 News Release 日历日。隆德英文站使用 lunduniversity.lu.se，明确允许校方 lu.se 子域。联系邮箱只作域名校验，不在结果中输出。该列表仅覆盖当前公开页面，非完整历史检索。未使用返回 Page not found 的机构目录。
- 限定 HTTPS，禁止认证信息、自定义端口、直接 IP 和非公开 IPv4 地址，TLS 连接使用校验过的 DNS 结果，IPv6-only 站点暂不支持。单请求 8 秒、3 MiB，单校常规采集至多 12 次实际请求。同主机请求间隔至少 1.2 秒，成功响应压缩缓存 15 分钟，过期一天后清理，失败指数退避，429/503 遵守 Retry-After。动态候选检查 robots.txt，遇到限制不绕过。只允许首页及其 robots.txt 在同一官网裸域和 www 之间受控跳转，候选和原文不跟随重定向。

## 后台发现与验收

后台通过共用 Pydantic AI 执行器判定文本候选。常规采集和网页请求沿用确定性处理。

```js
import { discoverBatch } from './backend/pipelines/news/discovery/discover.mjs';
const results = await discoverBatch(['Q49112', 'Q218506'], { limit: 2 });
```

- `discoverBatch` 去重后跳过未知、未到期、已占用的 QID，返回执行项及 phase、checks、elapsedMs、候选与模型选择数量。手工批次默认 3 校，上限 20，每校 14 次实际请求。无官方源、连续 3 次来源失败、连续 7 天无结果或最新稿件已过 14 天可触发。用 SQLite 事务抢占单校 10 分钟，每两分钟续期，过期任务不能覆盖新持有者的结果，网络及模型调用在事务外。失败延后 1 小时起，指数退避至 7 天，适配器可抛出含 `status: 429` 与 `retryAfterMs` 的错误停止当前批次。
- 从核实的官网抓取公开多语种导航、RSS/Atom 声明、列表与站点地图。只向模型传递精简过的候选编号、类型、主机名、路径、标签及公开学校信息。适配器须返回 `{model, value: {picks: [{id: 1, kind: "list"}]}}`，只接受上述本地模型。按优先顺序最多选 3 项，类型限 feed、list、sitemap。额外 URL、未知编号、重复、类型变更或错误模型均拒绝。
- 仅允许该校官网或选定新闻子域。验证页必须有相符的 canonical/og:url、标题、发布元数据、语言和近期日期，订阅条目还须与原文标题及日期相符。至少两篇不同原文才切换为 active。歧义进入 quarantined，失败进入 deferred，保留已有源。正常采集每次重验，站点地图仅作链接索引。
- 运行状态可用 `openState().read(qid)`（`backend/pipelines/news/discovery/state.mjs`）查看，使用后关闭。按目录版本和 QID 保存候选、选择、证据、模型、现用与前任来源、最后成功时间、失败次数和下次重试时间。时间字段为 Unix 毫秒。诊断、测试、生产分别使用不同库，避免测试结果进入正式采集。

```sh
node --test backend/pipelines/news/discovery/discover.test.mjs
node backend/pipelines/news/discovery/discover.mjs --inspect Q49112
node backend/pipelines/news/discovery/discover.mjs --verify Q49112
node backend/pipelines/news/discovery/discover.mjs --run Q49112
node backend/pipelines/news/discovery/collect.mjs Q49112
```

解析器更新后可在 collector 执行 `node backend/pipelines/news/discovery/discover.mjs --recheck-cache QID`。只复核 15 分钟内因证据不足隔离的候选。必须能查到同校同次发现的唯一任务和已核账回执，校验学校修订、候选摘要和实际选择，并要求原始模型、序号、URL、类型和入口一致。旧选择缺少绑定时继续隔离。请求预算为零，重新检查当前身份、缓存的 robots 及文章证据。缺失、失败和未通过时保持原有记录和重试时间。通过后由常规采集器再次复核并按审核设置入库。

单测使用模拟适配器和临时数据库。`--inspect` 仅看真实候选，`--verify` 复核前三个真实候选及其原文，两者均不调模型、不启用来源。`--run` 需要独立状态库和显式执行授权。真实验收可在新测试库运行最后两条，核对 active 证据和重启后官方来源。2026-12-18 真实预检从耶鲁官网发现 [Yale News](https://news.yale.edu/)，核实 [原文之一](https://news.yale.edu/2026/12/16/snapshots-revisit-some-sights-and-sounds-2026) 等三篇。此项未调用 227 模型，未计作官方启用。

## 聚合搜索与每日分散调度

175 分支在不改变默认采集命令的前提下，增加 Google News RSS、GDELT 和多来源并行合并层。聚合结果只进入待审，不直接发布。

```js
import { collectAggregatedBundle } from './backend/pipelines/news/discovery/aggregate-runner.mjs';
const bundle = await collectAggregatedBundle('Q13371', { google: true, gdelt: true });
// { items, evidence, candidates, errors, providerCounts, duplicates, rateLimited }
```

- 已知校级/院系 feed、列表、已验证来源和媒体补源通过 `Promise.allSettled` 并行执行；一个来源有稿不再取消其他来源，合并时按 canonical URL、标题和发布日期去重。
- Google News 查询使用完整校名、`site:` 官方域名、语言/国家版本和 `when:7d`；GDELT 使用 `artlist` JSON、域名和语言过滤。Google 跳转链接在未还原前标记为 `aggregator_redirect_unresolved`，不会冒充官方原文。
- 官方域名文章可派生院系栏目候选，写入 `aggregate_candidates`，状态固定为 `unverified`；候选不会自动切换 active，仍需既有原文核验流程。
- 校外媒体保留为 `sourceType: "media"`；同一文章的官方稿、聚合稿和转载稿只保留一个主记录及最多 8 个重复链接证据。
- 聚合调度使用独立的 `aggregate_schedule`、`aggregate_runs`、`aggregate_seen` 和 `aggregate_candidates` 表。全名单按 UTC 日和 QID 哈希分散到 24 小时，领取租约、失败指数退避、429/503 使用 `Retry-After`，重启后从数据库状态继续。
- `backend/pipelines/news/refresh.mjs` 的聚合批次强制 `pending: true`，通过现有 `store.ingest` 进入统一审核库；已持久化的 canonical/标题去重键不会重复入库或重复触发翻译。

调度器环境变量：

| 变量 | 默认值 | 说明 |
|---|---:|---|
| `NEWS_AGGREGATE_ENABLED` | `0` | 设为 `1` 启用 loop 内每日聚合调度；不影响一次性 CLI。 |
| `NEWS_AGGREGATE_DB` | `NEWS_STATE_DB` | 调度、去重和候选 SQLite；建议显式指向私有状态库。 |
| `NEWS_AGGREGATE_BATCH` | `3` | 每轮领取学校数，限制 1–10。 |
| `NEWS_AGGREGATE_SPREAD_MS` | `86400000` | 每日名单分散窗口。 |
| `NEWS_AGGREGATE_SCOPE` | `pilot` | `pilot` 仅五校请求外部聚合源；`all` 允许全名单。 |
| `NEWS_GOOGLE_NEWS_ENABLED` | `0` | Google News 低频隔离开关；启用后默认也只对五校生效，除非 scope 为 all。 |
| `NEWS_GDELT_ENABLED` | `1` | GDELT 开关；仍受 pilot/all scope 限制。 |
| `NEWS_HTTPS_PROXY` / `HTTPS_PROXY` | 空 | 运行时注入的出口代理；凭据只从进程环境读取，不写入仓库、日志或状态库。 |

首批试点为 Harvard、Yale、Oxford、Cambridge、MIT。每日指标可用：

```sh
node backend/pipelines/news/discovery/aggregate-status.mjs YYYY-MM-DD
```

`backend/pipelines/news/status.mjs` 同时输出 `aggregate` 块，包含当日成功/失败、入库、重复、候选、Google/GDELT/官方来源计数、在途和退避数量。该流程不调用模型；标题和摘要经共用执行器翻译，人工聚合流程还需要独立的来源批准和终审。

## 覆盖报告

[逐校清单](../../reports/news-coverage.json) 使用当前 1,000 校为分母，含每校配置、别名、官网、地点、尝试阶段和代表链接。`configured` 表示已配置未抽测，`fresh` 为实测近期有稿，`empty` 为存在可解析过期稿件但无新稿，`restricted` 为无稿且请求受限或失败，`pending` 为未抽测或证据不足。总配置数独立统计。未抽测学校不会因有检索身份而计入覆盖。

2026-12-18 常规采集抽测 40 校，33 校有静态官方配置。实测有稿 **36/1000**，其中官方 32，媒体 4，共 162 条。北海道大学 Q1057199 暂无近 30 天新稿。哥伦比亚 Q49088、伦敦大学学院 Q193196、东京大学 Q7842 受限。其余 960 校未做常规采集核验。样例包括 [斯坦福 Q41506](https://engineering.stanford.edu/news/richard-cottle-obituary)、[牛津 Q34433](https://www.cs.ox.ac.uk/news/2572-full.html)、[京都 Q336264](https://www.kyoto-u.ac.jp/ja/news/2026-12-17-0)、[复旦 Q495015](https://news.fudan.edu.cn/2026/1216/c5a151584/page.htm)、[耶鲁 Q49112](https://www.futurity.org/asteroids-carbon-3356282/)、[隆德 Q218506](https://www.eurekalert.org/news-releases/1156547)。

在已有输出目录写入独立报告，分批续跑会保留同版本且配置一致的其他记录。以下操作实际联网，结果随时间变化。

```sh
node backend/pipelines/news/discovery/coverage.mjs --out test-results/news.json --configured --limit 100
node backend/pipelines/news/discovery/coverage.mjs --out test-results/news.json --resume --inspect Q49112 Q218506 Q193727 Q131252 Q49088 Q193196 Q7842
```

`--inspect` 仅在未配置且媒体没有合格结果时核查官网候选入口。更多学校用 `--resume --offset 40 --limit 20` 等分批执行，未测试的记录保留在总表中。报告保留本轮状态和首条证据，后端新闻库负责保留历次已批准的原文。
