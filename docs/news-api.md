# 院校新闻 API

Astro 继续生成静态页面。新闻只从独立的 Node 24 服务读取，SQLite 数据库放在站点目录之外。生产 API、采集与发现共用私有全量名单，按 QID 热更新。[名单发布、切换与回退](news-discovery-rollout.md) 包含生成命令、部署次序和只读事件契约。

## 本机验证

在仓库根目录使用 Node 24，执行 `npm --prefix backend ci`，指定隔离的 `NEWS_DB` 和 `UNIRANK_ROSTER_ROOT`。

```sh
node --test tests/news-api.test.mjs
node backend/api/news/server.mjs
```

另开终端执行以下命令。导入文件是一个新闻条目数组，只在内网或本机使用。

```sh
node backend/pipelines/news/refresh.mjs import Q13371 /path/to/items.json
curl http://127.0.0.1:8787/api/v1/schools/Q13371/news
```

默认本地数据库为 `backend/api/news/news.sqlite`。服务端和命令行须指向同一个 `NEWS_DB`。可设 `HOST`、`PORT` 及逗号分隔的 `NEWS_ORIGINS` 扩充允许跨域读取的来源。默认允许 HTTPS 的 www.unirank.net、unirank.net 和 university-rank-2026.pages.dev。接口只支持 GET 和 HEAD，未收录学校返回 404，禁止通过 URL、参数或 POST 触发采集。成功响应允许缓存 60 秒。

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

无成功导入时 `updatedAt` 为 null、`items` 为空。成功导入时记录 UTC 时间，按学校和去除追踪参数及片段的 URL 去重，增量更新，按发布时间倒序返回最新 8 条已发布记录，分页使用 cursor。网站只展示首批 8 条。来源类型仅接受 official 或 media。整批先校验再事务写入，遇空数组、格式错误、采集超时或异常会保留上次内容及更新时间。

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

翻译元数据只供审计。站点提供中、英、日三语路由。客户端使用浏览器本地日历日显示相对日期，原始时间戳保留在 time 元素中。新闻区位于学校与校园信息之后，保留 #news、学校 ID 和原文链接。无新闻时隐藏整个区块。

只给已核对的文章关联 `image`，包括站内 `path`、作者 `credit`、授权 `license` 和凭证页 `source`。首条授权图来自 [Futurity 的耶鲁报道](https://www.futurity.org/asteroids-carbon-3356282/)，原图 [Bennu.png](https://commons.wikimedia.org/wiki/File:Bennu.png) 由 NASA Goddard Space Flight Center 和 University of Arizona 制作，页面标明公有领域。未修改的原图存放在 public/news，授权信息见图片版权页。没有授权图或加载失败时改为双栏文字。新图须逐项核对授权、原文关联和版权页，禁止采用任意远程图片地址。

### 摘要与署名

原文摘要和署名分别用可选字段 `summary` 和 `author`。署名按原文显示，优先采用明确的文章署名，过滤机构、摄影说明及联系信息。摘要先匹配原文标题、规范链接、description、文章结构化数据和导语，再尝试按标题和 URL 精确匹配订阅摘要。去除 HTML、重复标题和模板。没有可靠字段就省略。详情按学校、URL、原题持久化，已批准新闻才进入采集。采集循环复用发现模块的域名检查、robots.txt、请求预算、限速和缓存，抓取失败延后六小时。

可选的 `summaryTranslations.zh.summary`、`summaryTranslations.en.summary` 和 `summaryTranslations.ja.summary` 提供站点译文，同对象的 language、source、model 和 translatedAt 记录溯源。模型只翻译已有摘要，原文署名不进模型。未得到当前页面语言的摘要时隐藏该段。署名与本地相对日期同排，摘要至多两行。

在隔离的采集环境中从仓库根执行 `node backend/pipelines/news/details.mjs`，处理到期的回填任务。

## 后台刷新与审核

采集进程调用 `backend/pipelines/news/discovery/collect.mjs` 导出的 `collectNews(qid)`。可一次更新多个 QID，或在独立进程中周期运行。指定 QID 必须属于当前目录。只启动一个循环实例，同批去重并串行处理，每校上限 120 秒。每轮结束等待 30 分钟，跳过 6 小时内成功的学校，失败项下轮重试。单次更新忽略过期时间，部分失败时退出码为 1。

```sh
node backend/pipelines/news/refresh.mjs once Q13371
node backend/pipelines/news/refresh.mjs loop
```

默认自动发布。设 `NEWS_REVIEW=pending` 让新条目待审，已存在的记录保持不变。可用 SQLite 查询 `SELECT qid,url,title FROM news WHERE status='pending'`，用以下命令调整单条状态。状态可选 approved、rejected 或 pending，后两种不会被后续自动采集重新发布。

```sh
node backend/pipelines/news/refresh.mjs review Q13371 https://example.org/article approved
```

## 服务边界

`backend/api/news/compose.yaml` 定义只读 API，数据库挂载自 `NEWS_DATA_DIR`，发布名单挂载自 `UNIRANK_ROSTER_ROOT`。在该目录执行 `docker compose config --quiet` 检查已获授权环境的配置。数据库和名单须持久保留。

采集、翻译、聚合与状态任务的宿主机模板在 `infra/news/`。准备运行目录时参照 `infra/news/worker.env.example` 和 `infra/news/roster.env.example`。采集及模型执行与只读 API 分开运行，先核验模型调用、审批、用量回执和中断恢复权限。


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
