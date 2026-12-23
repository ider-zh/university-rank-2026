# 中国高校分省院校线与专业线 · 第一阶段核对

核对日期为 2026-12-19（北京时间）。范围为独立工作区 `jack/province-lines`、线上公开页面和匿名 GET。未开发界面、接入数据、构建或部署，未合并、推送、修改榜单、main 或校园相册分支。

**可供九宫格选型，集成仍有两项阻塞。** 现有公开数据中，省份、批次、科类、招生年份、院校线和专业线均为**无来源**。另需发布方确认线上构建与提交的映射，线上存在当前 main 源码未包含的新闻模块。见[页面骨架清单](province-lines-skeleton.md)和[回滚演练日志](../test-results/province-rollback.log)。

## 1. 生产基线

### 页面与响应

先用 HTTP GET 检查首响应和重定向，再以 Chromium 执行脚本、滚动触发延迟加载并展开列表。以下为线上实测。

| 请求 | HTTP 状态 | 内容与数据路径 |
|---|---|---|
| [中文首页](https://www.unirank.net/zh/) | 200 | 校园一瞥、世界大学排名、学校搜索与地区筛选、五维权重、学科榜、对比选择。列出 1,000 所大学、20 个学科榜，榜单链接通向两类详情。 |
| [Q13371](https://www.unirank.net/zh/university/Q13371) | 308 → [尾斜杠地址](https://www.unirank.net/zh/university/Q13371/) 200 | 哈佛大学。初始 HTML 含学校封面、简介与官网、学校详细介绍、美国校园安全与就业数据、学校与校园信息、百科排名、五维表现、校友与人物。运行时显示最新新闻，展开校友请求 sample 的 alumni.json。 |
| [Q49108](https://www.unirank.net/zh/university/?id=Q49108) | 200，资料 JSON 200 | 通用详情首响应为“正在加载大学资料…”。浏览器读取本校资料、媒体、介绍、概览后显示麻省理工学院。主要区块同上，含新闻和美国补充数据，未见校友与人物。 |

- 本地 `src/pages/[locale]/` 有首页、`university/[id].astro`、`university/index.astro` 和图片授权页，另有根首页。静态详情按 sample 生成，中文六条线上均返回 200，除哈佛外还包括[斯坦福](https://www.unirank.net/zh/university/Q41506/)、[牛津](https://www.unirank.net/zh/university/Q34433/)、[北大](https://www.unirank.net/zh/university/Q16952/)、[清华](https://www.unirank.net/zh/university/Q16955/)和[新加坡国立大学](https://www.unirank.net/zh/university/Q738236/)。其余收录学校可经查询式详情访问。
- 补查北大、清华，两校均显示介绍、校园信息、百科排名、新闻、五维及校友。未见美国补充模块。三条指定页面和这两所中国高校渲染后的正文、导航及详情请求中，均未见按生源省份、批次、科类、年份查询的院校线或专业线。未发现相应本地路由。线上 `/sitemap.xml` 返回 HTML，不能用它证明全站没有未链接页面。

### 提交与线上差异

| 只读检查 | 结果 |
|---|---|
| `git ls-remote origin refs/heads/main` | `1ee3d452c09e606c55171a5bce6d4b0b6a938454` |
| `git rev-parse HEAD origin/main` | 本地 `jack/province-lines` 和远端跟踪指针均为同一 SHA。提交时间 2026-09-28 13:34:59 +0800，主题为修复根路径中文首页。 |
| `git rev-list --left-right --count origin/main...HEAD` 与 `git diff --stat origin/main HEAD` | 0 / 0，提交间文件差异为空，核对开始时工作区干净。 |

线上 HTML 的 release 与本地 `src/data/catalog.json`、`src/data/release.json` 一致。抽取 catalog 的 manifest、ranking、Q49108 和 Q16952 详情，以及 sample 的 ranking/core，线上与本地 JSON 解析后逐份相等，原始字节有差异。

**代码版本不能由 release 反推。** 哈佛线上 HTML 引用 `/_astro/SchoolNews.8DQtQQ3g.js`，两类详情都实际请求新闻。当前提交的两条详情路由和 `src/components/UniversityDetail.tsx` 未接该模块，源码未检出对应 API 调用。响应中未取得构建 SHA。故 `1ee3d45` 是任务指定、远端已核实的 Git 基线，实际生产部署 ID 与 SHA 的对应关系待发布方确认。

后续应从核实过的 **origin/main** 切独立集成分支，本次锚点为 `1ee3d45`。若开工时 main 前进，重新核对差异。若新闻模块仍只在线上存在，先由发布方确认来源并对齐可复现生产版本，避免集成覆盖线上功能。不得以校园相册分支为起点。

## 2. 三档视口、长列表与空态

Playwright 驱动 Chromium 145.0.7632.6，中文环境，DPR 1，尺寸为 CSS 像素，同一会话调整视口。截图来自生产实页，未改样式或替换响应。首屏和局部图为指定视口大小，长图按实际内容高度。学校信息已展开，哈佛另展开校友，安全报告单独取图。

| 截图 | 390×844 | 768×1024 | 1440×900 |
|---|---|---|---|
| 哈佛首屏 | [390](screenshots/province-baseline/harvard-390x844.png) | [768](screenshots/province-baseline/harvard-768x1024.png) | [1440](screenshots/province-baseline/harvard-1440x900.png) |
| 哈佛长图 | [390](screenshots/province-baseline/harvard-full-390x844.png) | [768](screenshots/province-baseline/harvard-full-768x1024.png) | [1440](screenshots/province-baseline/harvard-full-1440x900.png) |
| 哈佛学校信息 | [390](screenshots/province-baseline/harvard-facts-390x844.png) | [768](screenshots/province-baseline/harvard-facts-768x1024.png) | [1440](screenshots/province-baseline/harvard-facts-1440x900.png) |
| 哈佛安全明细 | [390](screenshots/province-baseline/harvard-safety-390x844.png) | [768](screenshots/province-baseline/harvard-safety-768x1024.png) | [1440](screenshots/province-baseline/harvard-safety-1440x900.png) |
| 麻省理工首屏 | [390](screenshots/province-baseline/mit-390x844.png) | [768](screenshots/province-baseline/mit-768x1024.png) | [1440](screenshots/province-baseline/mit-1440x900.png) |
| 麻省理工长图 | [390](screenshots/province-baseline/mit-full-390x844.png) | [768](screenshots/province-baseline/mit-full-768x1024.png) | [1440](screenshots/province-baseline/mit-full-1440x900.png) |
| 麻省理工学校信息 | [390](screenshots/province-baseline/mit-facts-390x844.png) | [768](screenshots/province-baseline/mit-facts-768x1024.png) | [1440](screenshots/province-baseline/mit-facts-1440x900.png) |
| 首页榜单对照 | [390](screenshots/province-baseline/ranking-390x844.png) | [768](screenshots/province-baseline/ranking-768x1024.png) | [1440](screenshots/province-baseline/ranking-1440x900.png) |
| 已收录学校缺补充数据 | [390](screenshots/province-baseline/empty-Q4114428-390x844.png) | [768](screenshots/province-baseline/empty-Q4114428-768x1024.png) | [1440](screenshots/province-baseline/empty-Q4114428-1440x900.png) |
| 学校未收录 | [390](screenshots/province-baseline/unlisted-390x844.png) | [768](screenshots/province-baseline/unlisted-768x1024.png) | [1440](screenshots/province-baseline/unlisted-1440x900.png) |

另附[北京大学手机长图](screenshots/province-baseline/pku-full-390x844.png)及[未指定学校](screenshots/province-baseline/blank-390x844.png)。

| 实测项目（px） | 手机 | 平板 | 桌面 |
|---|---:|---:|---:|
| 两校页面可视宽 / 文档宽 | 390 / 390 | 768 / 768 | 1440 / 1440 |
| 学校信息与新闻可用宽 / 实际宽 | 350 / 350 | 688 / 688 | 1240 / 1240 |
| 学校信息与新闻列数 / 哈佛校友列数 | 1 / 2 | 2 / 4 | 2 / 8 |
| 哈佛 / 麻省理工展开后整页高度 | 8151 / 5883 | 5366 / 4107 | 4588 / 3655 |
| 安全明细可视高度 / 内容高度 | 446 / 450 | 245 / 245 | 163 / 163 |
| 首页榜单容器宽 / 表格宽 | 350 / 984 | 688 / 984 | 1240 / 1240 |
| 榜单实测最大横向滚动距离 | 634 | 296 | 0 |

- **详情**使用定义列表和网格。哈佛首批 8 项、再展开 11 项，麻省理工 8 项加 9 项。两校新闻各 5 条，哈佛校友 16 人。三档未见可见列表或整页横向溢出。哈佛安全明细为局部纵向滚动区，默认条件下手机还可下滚 4 px，存在双层滚动。多项筛选占据较多首屏空间。
- **字号**按计算样式记录。校名在手机为 36 px，其余两档 48 px。区块标题 18 px，详情字段值 14 px，说明 12 px，新闻标题 16 px，校友文字 13 px。首页真实表格表头 12 px、单元格 14 px。手机初始只见选择、名次、大学的一部分，长校名右端及后续指标需横滑，整页本身不横滚。
- **选型检查**应确保长专业名可换行，省份、年份、专业标识和线值能对应。关键分数避免压到说明字号。列多时检查局部横滑提示、行列定位和键盘操作，避免整页横移、双层纵滚及滚动后丢失筛选条件。

### 空态复核

| 线上案例 | 实测行为 | 对新页的要求 |
|---|---|---|
| [美军医学大学 Q4114428](https://www.unirank.net/zh/university/?id=Q4114428) | 学校已收录。补充 JSON 200，`institutions` 为空。明确提示没有可匹配的美国教育部机构数据，不能解读为零事件或零收入。下方学校资料正常。 | 局部缺数应保留学校信息和其他可用区块，缺失不补零。 |
| [伊顿公学 Q192088](https://www.unirank.net/zh/university/?id=Q192088) | 本期榜单无此 ID。[资料地址](https://www.unirank.net/data/catalog-20260913T072051Z/universities/Q192088.json) 返回 200、`text/html`，无法按 JSON 解析。显示“详情加载失败，请重试。”和重试按钮。实际重试一次结果相同。 | 校验状态、内容类型及响应结构。源码仅在资料 404 时提示未收录，线上此例未走该分支。不能将失败归为无招生记录。 |
| [未带 id](https://www.unirank.net/zh/university/) | 页面 200，显示“请从排名列表选择一所大学。”和重试入口。 | 参数缺失应引导选校。另行区分无覆盖、条件无匹配、未公布、服务失败。 |

<a id="data"></a>
## 3. 数据接口与字段清单

### 核查范围

- **本地**按 `git ls-files public/data` 枚举并解析 1,043 份 JSON，递归检查字段路径。目录 `catalog-20260913T072051Z` 共 1,022 份，含 manifest、总榜、20 份学科榜、1,000 份详情。`sample-20260913T072051Z` 共 21 份，含 manifest、质量摘要、核心榜和六校的双语资料及校友。检索分省、批次、科类、专业线、院校线、投档、录取分数、最低分、分数线、高考，均无命中。英文键的分数、学科、年份等命中已按语义检查，`selection.belowCutoffCount` 只是榜单截取统计。
- **线上数据**可对照[总榜](https://www.unirank.net/data/catalog-20260913T072051Z/ranking.json)、[北大资料](https://www.unirank.net/data/catalog-20260913T072051Z/universities/Q16952.json)、[样本核心榜](https://www.unirank.net/data/sample-20260913T072051Z/ranking/core.json)。总榜中 `countryCode=CN` 共 25 条，不能代表全国招生院校覆盖范围。学校所在地、百科简介和新闻均不能确定考生生源省。
- **API**以浏览器请求为准，匿名 GET [哈佛新闻](https://api.unirank.net/api/v1/schools/Q13371/news)、[麻省理工新闻](https://api.unirank.net/api/v1/schools/Q49108/news)、[北大新闻](https://api.unirank.net/api/v1/schools/Q16952/news) 均为 200 JSON，清华同路径也返回 200。观察到的是新闻元数据与条目，未见招生线结构。详情另从同站 `/content/`、`/overviews/`、`/media/`、`/us-data/` 等目录取资料。
- **边界**在 `https://api.unirank.net`，`/docs`、`/openapi.json`、`/api/v1`、`/api/v1/` 均为 404。在 `/api/v1/` 下另查 `docs`、`openapi.json`、`universities`、`rankings`、`schools`、`schools/Q13371`、`admissions`、`province-lines`、`major-lines` 和 `schools/Q16952/` 下的 `admissions`、`province-lines`、`major-lines`，均为 404。后几项为候选路径，未获得正式接口契约。结论限本次公开可见范围，不能排除其他路径或未公开数据。

### 已有字段及用途

以下 catalog 与 sample 均指上面的精确 release。类型参考实测 JSON 与 `src/lib/catalog-types.ts`。缺失处理为对接约束。

| 字段名 | 类型 | 单位或语义 | 缺失处理 | 来源 |
|---|---|---|---|---|
| `universities[].id`、`university.id` | string | 学校 QID | 缺失或无映射时隔离记录，不按校名猜配 | catalog/ranking.json、catalog/universities/{QID}.json，sample/ranking/core.json 也有 id |
| `university.names.zh`、`profiles.zh.name` | string | 校名 | 仅可用核实过的同一 QID 名称回退 | catalog 校详情 |
| `university.countryCode`、`university.continent` | string 或 null | 国家地区代码、大洲 | 空值保留，不能作生源省 | catalog 校详情 |
| `university.sourceScore`、`university.metrics.*`、`university.sourceRank`、`university.siteRank` | number、number、整数、可选整数 | 榜单比例分 0–1、名次 | 不转作高考分或位次 | catalog 总榜及校详情，按各自对象层级 |
| `name`、`rows[].score`、`rows[].rank` | string、number、整数 | 学科名、旧学科榜分数及名次 | 不映射为招生专业或专业线 | catalog/subjects/*.json |
| `profiles.zh.externalRankings[].year`、`sourceSnapshot` | string 或 null、string | 外部排名年份、快照日期 | 无年份保持空，均不能作招生年 | catalog 校详情 |
| `entityId`、`updatedAt`、`items[].publishedAt`、`items[].title` | 实测均为 string | 新闻实体、更新时间、发布时间、标题 | 不从新闻时间或标题提取线值 | API v1 schools/{QID}/news |

### 招生字段缺口

**以下字段名和类型仅供讨论契约，尚无对应返回键或实值。** 每行来源结论同时覆盖所查静态数据和公开 API。招生单位与 QID 可能涉及不同校区、年份和多组代码，映射规则需另行确认。

| 业务字段 / 建议键 | 建议类型 | 单位 | 缺失处理 | 来源 |
|---|---|---|---|---|
| 生源省份 `provinceCode`、`provinceName` | string | 代码、名称 | 无有效省份则隔离，不以学校省份替代 | **无来源** |
| 招生年份 `admissionYear` | integer | 年 | 缺失隔离，不取快照或当前年 | **无来源** |
| 录取批次 `batchCode`、`batchName` | string | 当年当地代码、名称 | 不合并到其他批次，缺标识待核 | **无来源** |
| 科类 `subjectCategory`、选科要求 `subjectRequirements` | string、string[] 或 null | 当地分类、科目 | 未知与明确不限分开，禁止跨制度推定 | **无来源** |
| 招生院校代码 `institutionCode`、校区 `campusCode` | string、string 或 null | 代码 | 保留前导零，映射不唯一则隔离 | **无来源** |
| 招生类型 `admissionType`、专业组 `groupCode` | string 或 null | 类别、代码 | 区分不适用与缺失，不能并入普通类 | **无来源** |
| 专业代码 `majorCode`、名称 `majorName` | string | 代码、名称 | 无法唯一确定专业时不出专业行 | **无来源** |
| 线别 `lineType` | string | 发布口径 | 未明确投档或录取等口径前不比较 | **无来源** |
| 分省院校线 `institutionScore` | number 或 null | 分，精度待定 | 空值标缺，不从专业线取最小值 | **无来源** |
| 专业线 `majorScore` | number 或 null | 分，精度待定 | 空值标缺，不以院校线或组线填充 | **无来源** |
| 位次 `lowestRank`、录取人数 `admittedCount` | integer 或 null | 名、人 | 没有来源则不显示，禁止换算 | **无来源** |
| 原公告 `sourceUrl`、发布时间 `publishedAt`、版本 `version` | string | URL、时间、版本标识 | 追溯信息不全时暂缓发布 | **无来源** |

分数原文、舍入、选科组合逻辑与缺失原因码均待上游定义。零仅表示来源明确给出的零。来源未覆盖、接口错误和单字段为空须分别处理。

### 请转达 tom 的问题

1. 哪一方提供原始公告与授权？两类线分别覆盖哪些省、年、批次、招生类型和学校？何时可提供字段字典和可核验的脱敏回执？
2. 存储端点、桶与环境如何隔离？院校线和专业线的对象键前缀、分区顺序、编码、文件格式与压缩、不可变版本和当前版本指针如何约定？如何列举可用分区？
3. 按招生代码还是 QID 关联？谁维护年度、校区、专业组、专业代码映射？同校多代码、同分不同位次、跨年改名及冲突记录如何处理？
4. “线”分别指何种投档或录取口径？是否含政策加分？批次合并、科类改革、选科组合、缺失与不适用如何编码？是否独立提供位次与人数？
5. 回执走文件、接口还是通知？确认成功和失败结构、版本、对象键、记录数、字节数、校验和、源时间、错误码、重试与幂等标识。怎样判断两张表同版且已完整到达？
6. 对象能否匿名读，还是必须签名读？由谁在服务端签发，过期时间、续签、跨域、缓存、访问范围如何控制？是否已有只读 API、接口文档和错误语义？不在客户端或仓库放密钥。
7. 如何发布更正、撤回和保留旧版？能否按单一清单原子切换两类数据？谁负责回退、缓存失效与回执复核？

## 4. 回滚方案与本地演练

### 后续发布时的操作顺序

1. **发布前留档。** 从发布平台取当前生产部署 ID、实际构建 SHA、可直接恢复的静态产物及校验值、域名路由、缓存配置和数据指针。锁定最后一个正常版本，确认它含新闻模块及两种详情页。记录新版本 ID 和对应提交。未核对前，不能直接把 `1ee3d45` 重建产物当作线上原版。
2. **出现异常时止损。** 若首页或详情回归、线值错配、数据版本不一致，暂停继续发布。核对生产当前指向本次问题版本，若已有其他变更先停止切换并与发布方核对。通过发布平台的历史版本恢复功能，将生产域名指回留档的正常部署 ID。若新增了独立入口或配置，同步撤销；恢复发布前的招生数据指针或移除新增引用，保留对象，勿改榜单 release。仅刷新受影响 HTML、路由清单和数据指针的缓存。
3. **验证。** 无缓存访问前三个 URL，复核 200、308 → 200、200 及麻省理工资料加载成功。检查两校新闻、哈佛校友、北大与清华详情、榜单筛选与数据版本。确认新入口消失，新路径不再提供新功能，浏览器不再请求招生数据。检查 390 和 1440 宽度，记录切换时间、部署 ID 与结果。若有差异，继续保留旧产物，交发布方检查路由、缓存及版本映射。
4. **后续代码恢复。** 在独立恢复分支处理问题提交，保留原历史，避免移动 main。下列为未来操作说明，本次未在业务仓库执行。平台项目、回滚命令和部署 ID 尚未获得，实际线上切换须以该平台已核实的发布记录为准。

### Git 指针命令（PowerShell）

仅用于未来**独立发布仓库**内专用、未被检出的本地发布指针。发布前将核实过的实际生产 SHA 保存在环境变量 `VERIFIED_PROD_SHA`，发布后将本次问题提交保存在 `FAILED_RELEASE_SHA`。两个步骤分时执行。对业务仓库没有预设同名指针。Git 命令本身不会切换线上流量。

```powershell
# 发布前留存。标签名按本次发布唯一命名，已存在则停止。
$good = git rev-parse --verify "$($env:VERIFIED_PROD_SHA)^{commit}"
if ($LASTEXITCODE -ne 0 -or !$env:VERIFIED_PROD_SHA) { throw '缺少已核实的生产提交' }
git tag pre-province-release $good
if ($LASTEXITCODE -ne 0) { throw '保存基线失败' }

# 需要回滚时。只在专用指针仍指向故障提交时切回。
$ref = 'refs/heads/province-release'
$good = git rev-parse --verify 'refs/tags/pre-province-release^{commit}'
if ($LASTEXITCODE -ne 0) { throw '基线不存在' }
$bad = git rev-parse --verify "$($env:FAILED_RELEASE_SHA)^{commit}"
if ($LASTEXITCODE -ne 0 -or !$env:FAILED_RELEASE_SHA) { throw '故障提交未确认' }
git update-ref $ref $good $bad
if ($LASTEXITCODE -ne 0) { throw '指针变化或更新失败，停止并复核' }
if ((git rev-parse --verify $ref) -ne $good) { throw '提交不符' }
git diff --exit-code $good $ref --
if ($LASTEXITCODE -ne 0) { throw '文件树核验失败' }
```

### 本地实测与耗时

[完整日志](../test-results/province-rollback.log)记录 2026-12-19 10:46:44–10:46:48（+08:00）的成功演练。临时裸仓库只读引用本地 Git 对象，未检出工作树。以 `refs/tags/pre-province` 固定 `1ee3d45`，仅在临时索引加入一个标记文件，形成不同文件树的试验提交 `4e00beb`。验证唯一差异后，用 `git update-ref refs/heads/drill <基线提交> <试验提交>` 带旧值校验切回。提交、树 `3a38addda1eeaab206908f2e26f1db47ae17ad81` 及空 diff 均验证通过。临时仓库已清理，原工作区分支、HEAD 及 origin/main 不变。

| 范围 | 时间 | 解释 |
|---|---:|---|
| 解析基线并切回指针 | 0.447 秒 | 本地实测 |
| 切回及提交、文件树、diff 复核 | 0.996 秒 | 本地实测，含上项 |
| 含建仓、准备和清理 | 3.227 秒 | 本地实测 |
| 线上恢复预算 | 约 5–15 分钟 | 预估，假定旧产物可直接恢复。切换 1–3 分钟、缓存生效 1–5 分钟、冒烟验证 3–7 分钟。未做线上演练，需重建或缓存超时则另计。 |

日志位于默认被 Git 忽略的 `test-results/`，已落盘。交接时需单独附带，未改忽略规则。

## 集成前置条件

- [ ] 负责人对照[两页骨架](province-lines-skeleton.md)确认九宫格编号及需要保留的区块。
- [ ] 发布方确认部署 ID、实际 SHA、新闻模块差异、可恢复产物、发布指针及缓存恢复权限。开工前复核 origin/main。
- [ ] tom 确认原始数据授权、对象键、回执、签名读、版本切换方式，提供真实可复核的院校线和专业线来源。
- [ ] 业务方验收生源省、年份、科类、批次、招生单位及专业映射，确认线别、精度、空值和冲突处理。未解决的字段继续标为无来源。
- [ ] 集成环境与榜单、校园相册隔离。约定三档视口与空态验收、版本一致性检查、发布前恢复演练及责任人。
