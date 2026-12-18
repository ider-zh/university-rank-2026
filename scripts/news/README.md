# 官网新闻采集

在项目根目录执行 `npm ci` 后，使用 Node.js 22.12 或更高版本。沿用当前根锁文件中的 `sax`、`ultrahtml`、`entities`，升级 Astro 或改变安装布局时需确认这些间接依赖仍可解析。

```sh
node scripts/news/collect.mjs Q49108
node scripts/news/collect.mjs Q49112
node --test scripts/news/collect.test.mjs
```

前两条命令实时访问外网，仅把数组打印到标准输出，错误写入标准错误。测试全程离线。

```js
import { collectNews } from './scripts/news/collect.mjs';
const candidates = await collectNews('Q13371');
```

返回最多 5 条 `{title, url, publishedAt, source, language, sourceType}`。时间为 ISO UTC，语言为 BCP 47，来源类型为 `official` 或 `media`。可通过第二个参数传入 `onError(stage, error)` 记录采集错误。未知 QID、全失败、无可靠匹配都返回空数组。**后端收到空数组应保留上次有效数据**。后续可在返回候选与写入数据库之间加入审核。模块不写文件、不调度任务、不返回摘要或审核结论。

## 选择顺序

1. 按 `src/data/catalog.json` 读取当前全量院校目录，拒绝目录以外的 ID。已配置订阅的学校先读官方 RSS 或 Atom 的原始发布时间。
2. 缺订阅、加载或解析出错、没有有效新条目时读官网 HTML 栏目。只取白名单内的文章链接。清华列表的本站 HTTP 原文链接转为 HTTPS。清北仅标注日历日期，按同日 UTC 零点保存，同日按原列表顺序排列。
3. 官网无有效结果或未配置时，用院校全名查询 [Futurity 公开搜索](https://www.futurity.org/?s=Yale+University)。只读取搜索结果中最多 6 个通过域名和路径检查的文章页面，两篇一组。搜索卡片、文章院校标签都必须匹配全名或已知别名，另要求文末 Source 链接指向目录中的学校域名或其子域，核对国家域名与国家代码。只读原文 `article:published_time`，不请求文末外链。Futurity 主要覆盖合作院校，按其[转载说明](https://www.futurity.org/about/)保留署名和原文链接。

每层过滤未来、无效、超过 30 天的条目，按原始发布时间降序，对标题和去除查询参数及片段后的 URL 去重。首个有结果的层即返回，不用媒体稿补满官方条数。每次请求最多 8 秒、3 MiB，不跟随重定向。建议调用方按需刷新、缓存结果并限制并发。

## 2026-12-18 联网核验

| QID | 已核对入口 | 实测结果 |
| --- | --- | --- |
| Q49108 | [MIT News RSS](https://news.mit.edu/rss/feed)、[Research](https://news.mit.edu/topic/research) | RSS 5 条，单测 HTML 5 条 |
| Q13371 | [Harvard Gazette RSS](https://news.harvard.edu/gazette/feed/)、[Archives](https://news.harvard.edu/gazette/archives/) | RSS 5 条，单测 HTML 5 条 |
| Q738236 | [NUS News RSS](https://news.nus.edu.sg/feed/)、[Latest Stories](https://news.nus.edu.sg/) | RSS 5 条，单测 HTML 3 条 |
| Q16955 | [清华新闻网最新动态](https://www.tsinghua.edu.cn/news/zxdt.htm) | HTML 5 条 |
| Q16952 | [北京大学新闻网新闻纵横](https://news.pku.edu.cn/xwzh2.htm) | HTML 5 条 |
| Q41506 | [Stanford Report](https://news.stanford.edu/news-archive) | HTML 403，解析规则待实测，媒体无合格结果 |
| Q34433 | [Oxford News](https://www.ox.ac.uk/news) | HTML 403，解析规则待实测，媒体无合格结果 |
| Q49112 | 无官网配置，使用 Futurity 的 Yale University 搜索 | 3 条媒体稿，[首条原文](https://www.futurity.org/asteroids-carbon-3356282/)发布时间为 2026-12-10T18:26:27Z |

GDELT DOC JSON 实测返回 HTTP 429，另一次请求超时，未接入运行路径。未将检索发现时间用作原文发布时间。上表是当次实测，新闻随时间变化，不能推断全量学校均有新闻。
