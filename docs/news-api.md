# 院校新闻 API

Astro 继续生成静态页面。新闻只从独立的 Node 24 服务读取，SQLite 数据库放在站点目录之外。服务启动时根据 `src/data/catalog.json` 对应的 `ranking.json` 加载全部学校 QID。切换目录版本时同步文件并重启服务。

## 本机验证

在仓库根目录执行，使用 Node 24 内置的 `node:sqlite`，后端本身无 npm 依赖。

```sh
node --test tests/news-api.test.mjs
node backend/news/server.mjs
```

另开终端执行以下命令。导入文件是一个新闻条目数组，只在内网或本机使用。

```sh
node backend/news/refresh.mjs import Q13371 /path/to/items.json
curl http://127.0.0.1:8787/api/v1/schools/Q13371/news
```

默认本地数据库为 `backend/news/news.sqlite`。服务端和命令行须指向同一个 `NEWS_DB`。可设 `HOST`、`PORT` 及逗号分隔的 `NEWS_ORIGINS` 扩充允许跨域读取的来源。默认允许 HTTPS 的 www.unirank.net、unirank.net 和 university-rank-2026.pages.dev。接口只支持 GET 和 HEAD，未收录学校返回 404，禁止通过 URL、参数或 POST 触发采集。成功响应允许缓存 60 秒。

```json
{
  "schemaVersion": 1,
  "entityId": "Q13371",
  "updatedAt": "2026-12-01T00:00:00.000Z",
  "items": [
    {
      "title": "示例新闻",
      "url": "https://example.org/article",
      "publishedAt": "2026-11-29T12:00:00.000Z",
      "source": "示例大学",
      "language": "zh",
      "sourceType": "official"
    }
  ]
}
```

无成功导入时 `updatedAt` 为 null、`items` 为空。成功导入时记录 UTC 时间，按学校和去除追踪参数及片段的 URL 去重，增量更新，按发布时间倒序返回最新 20 条已发布记录。来源类型仅接受 official 或 media。整批先校验再事务写入，遇空数组、格式错误、采集超时或异常会保留上次内容及更新时间。

## 新闻语言和配图

GET /api/v1/schools/{QID}/news 沿用 v1。每条记录的 `title`、`language`、`url` 始终指向原文。可选的 `translations` 以 `en`、`zh`、`ja` 为键，每个值包含 `title`、`language`、`source`、`model` 和 UTC `translatedAt`。简体中文语言码为 `zh-Hans`。接口没有可用译文时省略该键，直接显示原文和原语种。以下为一条实际标题的部分字段。

```json
{
  "title": "Year in Review: Looking back at NUS in 2026",
  "language": "en",
  "translations": {
    "zh": {
      "title": "年度回顾：回望新加坡国立大学的2026年",
      "language": "zh-Hans",
      "source": "machine",
      "model": "newapi/qwen4-35b-a3b",
      "translatedAt": "2026-12-18T05:56:30.722Z"
    }
  }
}
```

翻译元数据只供审计。站点目前提供中英文路由。新闻组件另支持 ja，未新增日语站点。客户端使用浏览器本地日历日显示相对日期，原始时间戳保留在 time 元素中。新闻区位于学校与校园信息之后，保留 #news、学校 ID 和原文链接。无新闻时隐藏整个区块。

只给已核对的文章关联 `image`，包括站内 `path`、作者 `credit`、授权 `license` 和凭证页 `source`。首条授权图来自 [Futurity 的耶鲁报道](https://www.futurity.org/asteroids-carbon-3356282/)，原图 [Bennu.png](https://commons.wikimedia.org/wiki/File:Bennu.png) 由 NASA Goddard Space Flight Center 和 University of Arizona 制作，页面标明公有领域。未修改的原图存放在 public/news，授权信息见图片版权页。没有授权图或加载失败时改为双栏文字。新图须逐项核对授权、原文关联和版权页，禁止采用任意远程图片地址。

### 摘要与署名

原文摘要和署名分别用可选字段 `summary` 和 `author`。署名按原文显示，优先采用明确的文章署名，过滤机构、摄影说明及联系信息。摘要先匹配原文标题、规范链接、description、文章结构化数据和导语，再尝试按标题和 URL 精确匹配订阅摘要。去除 HTML、重复标题和模板。没有可靠字段就省略。详情按学校、URL、原题持久化，已批准新闻才进入采集。采集循环复用发现模块的域名检查、robots.txt、请求预算、限速和缓存，抓取失败延后六小时。

可选的 `summaryTranslations.zh.summary`、`summaryTranslations.en.summary` 和 `summaryTranslations.ja.summary` 提供站点译文，同对象的 language、source、model 和 translatedAt 记录溯源。模型只翻译已有摘要，原文署名不进模型。未得到当前页面语言的摘要时隐藏该段。署名与本地相对日期同排，摘要至多两行。

在部署目录可执行 `docker compose exec -T collector node backend/news/details.mjs` 手动处理到期的回填任务。使用 `docker compose exec -T collector node backend/news/status.mjs` 查看 details 的摘要、作者、两者都有和翻译数量。

## 后台刷新与审核

采集进程调用 `scripts/news/collect.mjs` 导出的 `collectNews(qid)`。可一次更新多个 QID，或在独立进程中周期运行。指定 QID 必须属于当前目录。只启动一个循环实例，同批去重并串行处理，每校上限 120 秒。每轮结束等待 30 分钟，跳过 6 小时内成功的学校，失败项下轮重试。单次更新忽略过期时间，部分失败时退出码为 1。

```sh
node backend/news/refresh.mjs once Q13371
NEWS_QIDS=Q13371 node backend/news/refresh.mjs loop
```

默认自动发布。设 `NEWS_REVIEW=pending` 让新条目待审，已存在的记录保持不变。可用 SQLite 查询 `SELECT qid,url,title FROM news WHERE status='pending'`，用以下命令调整单条状态。状态可选 approved、rejected 或 pending，后两种不会被后续自动采集重新发布。

```sh
node backend/news/refresh.mjs review Q13371 https://example.org/article approved
```

## 227 部署

部署目录为 `~/project/unirank-news`，按仓库结构放置下列文件。勿复制凭据、测试数据、Git 目录或本地数据库。

- `backend/news/` 下的 mjs 文件及 compose.yaml、`scripts/news/` 下的采集与发现模块
- `src/data/catalog.json`、其指向的 `public/data/<release>/ranking.json` 和同级的 `universities/` 院校身份数据
- 根目录 `npm ci` 后的 `node_modules/sax`、`node_modules/ultrahtml` 和 `node_modules/entities` 三个纯 JS 包。更新锁文件后重新检查这三项与其依赖。

在部署目录执行以下命令，运行用户 UID/GID 均为 1000。`NEWS_QIDS` 和 `NEWS_ORIGINS` 可持久化在部署目录 `backend/news/.env`，保持每行一项。

```sh
cd backend/news
mkdir -p data
export NEWS_ORIGINS=http://127.0.0.1:4323,http://localhost:4323
export NEWS_QIDS=Q13371,Q49108,Q16955,Q16952,Q738236,Q49112
docker compose up -d api
curl http://127.0.0.1:18787/api/v1/schools/Q13371/news
docker compose exec -T api node backend/news/refresh.mjs once Q13371
docker compose --profile collect up -d collector
```

SQLite 使用 WAL，宿主机目录 `backend/news/data/` 必须持久保留。备份时使用 SQLite 在线备份或停掉写入进程后完整备份目录。更新源码后执行 `docker compose restart api`，同时重启使用中的 collector。关闭采集可用 `docker compose --profile collect stop collector`，不会中断读取。

### 本地 OpenCode、增量补译与发现

227 使用独立安装的 OpenCode 1.19.6，保留用户原来的 CLI。Compose 将宿主机 `~/.local/share/unirank-oc/1.19.6/package/bin/opencode` 和只含 newapi provider 的 `~/.local/share/unirank-oc/newapi.json` 只读挂载到 translator。目录权限 0700，凭据文件 0600，只经 SSH 传入，在仓库和部署树之外管理。API、collector 和 Pages 不挂载该文件。用户配置修改前的备份保存在原配置目录。连接 220 的地址沿用现有局域网 HTTP 设置。

每次调用在临时目录使用独立 HOME、最小环境、禁止工具权限、禁共享和插件的 CLI，固定 `newapi/qwen4-35b-a3b` 为唯一模型与辅助模型，不开放模型端口。核对 CLI 完成事件、费用、会话 providerID 和 modelID 后才解析结果。翻译仅发送已批准的标题或已有摘要、学校名和必要语言。发现仅传公开院校信息和候选的序号、类型、标签、主机名和路径，验证器核对真实来源与文章。两者均调用 `openCodeJSON(prompt)`，返回 `{ model, value }`。网关认证、限流和服务错误触发共享退避，单条校验失败仅重试对应任务。

翻译按学校、原始标题、原始语言和目标语言去重，四条以内同校合批，合批标题共计不超过 200 字符。多条标题生成超时后一分钟起单条重试。原文变化时旧译文保留但不再命中。新增文章无需再次导入。翻译失败期间保留原文。标题与摘要轮换，摘要按目标语言独立退避，优先语言游标持久化。每次摘要只请求一个目标，最多三条同校记录、总计 480 字符，翻译字段最多 2400 字符。失败不覆盖任何已有译文。发现与翻译有积压时轮流分配空位。只运行一个 translator，8 个翻译循环在同一事件循环中同步标记在途批次，完成或失败后释放。与校园识图共用 227 本机的 `backend/news/data/inference.sqlite`（容器内 `/data/inference.sqlite`），只存临时令牌、类型和过期时间。新闻租约 150 秒，图片租约 300 秒。总计最多 8 路，其中图片最多 3 路。图片等待时优先获得下一个空位。空闲时新闻可用全部 8 路。只统计接入这一租约库的任务，CLI 启动和校验也会占用名额。

发现按目录持续推进，优先未尝试的院校，每十次给到期重试一次优先机会。可在后台 Compose 的 .env 中设置 NEWS_DISCOVERY_CONCURRENCY（1–16，默认 12）及 NEWS_DISCOVERY_INTERVAL_MS（1000–600000，默认 1000），只需重建 translator。每个并发任务都等到网络、模型及证据复核结束才领取下一校。域名请求仍由共享 SQLite 限速，各校租约每两分钟续期，异常退出后最多十分钟解锁。collector 每 30 秒检查新激活来源并重新核验，常规批次维持半小时间隔与六小时缓存。新闻与翻译、模型限速存放在 `NEWS_DB=/data/news.sqlite`，发现、证据、去重及下载退避独立存放在 `NEWS_STATE_DB=/data/discovery.sqlite`。两个文件均需备份。

```sh
docker compose --profile collect --profile translate config --quiet
docker compose --profile collect --profile translate up -d --no-deps api collector translator
docker compose exec -T collector node backend/news/status.mjs
docker compose logs --tail=20 translator
```

生产 `NEWS_QIDS` 已持久配置为首批抽测的 40 校。上面的六校命令仅供初始部署，生产更新勿覆盖现有列表。统计命令只读，`outsideConfigured` 包含固定名单外的待测、可尝试、已启用和已发布学校，`available` 按每种语言合计原文及实际可用译文。status 中的 inFlight 为未到期的租约数，reasons 是各校最近一次状态分布，流量和速率应按带时间戳的容器日志计算。inference 记录任务类别、结果和本次调用毫秒数，translation 包含排队耗时，discovery 的 phase、checks 和 elapsedMs 区分候选、模型、证据和实际用时。模型租约或退避期间不把校记成失败。停止翻译和发现用 `docker compose --profile translate stop translator`。回退调度器时恢复备份的采集和翻译脚本及 Compose 配置，仅重建 translator 与 collector，保留数据库新增表和期间采集的记录。

宿主机只映射回环地址。生产机还将 `compose.tunnel.yaml` 放在 `compose.yaml` 旁并命名为 `compose.override.yaml`，让 Compose 在重建时自动将 API 加入现有的 `cloudflared-tunnel_default` 网络。collector 保持在独立网络。部署前可用 `docker compose config --quiet` 校验，再用 `docker compose up -d --no-deps api` 更新 API，无需重启隧道。

生产入口 [api.unirank.net](https://api.unirank.net/api/v1/schools/Q13371/news) 通过代理 CNAME 指向已有隧道，专用主机名规则转发到 `http://unirank-news-api:8787`。规则放在兜底 404 前，保留其他规则及顺序。更新后用 `curl -i -H "Origin: https://www.unirank.net" https://api.unirank.net/api/v1/schools/Q13371/news` 核对状态码、跨域响应、来源和时间。

生产构建使用 `PUBLIC_NEWS_API_BASE=https://api.unirank.net`，从干净的 LF 源码构建，检查输出不含本地地址。只将构建后的 dist 部署至现有 university-rank-2026 Pages 项目，保留前一生产部署。由于项目仍连接 Git，下一次推送到生产分支前须确认该分支包含新闻功能，以免自动构建覆盖本次直接部署。

如需回滚，先在 Pages 的部署列表恢复前一成功生产版本。仅回滚前端时无需改动 API。撤销 API 时先核对 DNS 记录 ID 和目标，删除此次新增的专用记录，再从最新隧道配置中仅移除对应规则，核对其他设置保持不变。保留数据库及备份，不要覆盖期间他人新增的规则。

## 本地预览

开发机可通过 SSH 本地转发访问，无需开放额外的公网或局域网端口。

```sh
ssh -N -L 127.0.0.1:18787:127.0.0.1:18787 192.168.1.227
```

保持转发连接，另开本机 PowerShell 终端，从仓库根目录运行以下命令。此构建仅用于本地预览，正式发布前须移除本地地址并重新构建。

```powershell
$env:PUBLIC_NEWS_API_BASE = 'http://127.0.0.1:18787'
npx --no-install astro build
python -m http.server 4323 --bind 127.0.0.1 --directory dist
```

可直接访问 [哈佛大学](http://127.0.0.1:4323/zh/university/Q13371/#news)、[MIT](http://127.0.0.1:4323/en/university/?id=Q49108#news) 和 [耶鲁大学](http://127.0.0.1:4323/en/university/?id=Q49112#news) 的新闻区。新闻从转发端口实时读取，不在 dist 中生成快照。
