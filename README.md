# University Rank 2026

前端使用 Astro、Tailwind CSS 和 React。静态站发布三语页面、样式、界面词典和图标。浏览器从[站点 API](contracts/site-v1.md)读取获准公开的榜单、学校资料与媒体地址。搜索、地区筛选、五维调权、排序、分页与四校比较共用本批次的收录集合。综合分以 0 到 1 的原值乘 100，学科分按接口原值展示。先对全部收录学校排名，再筛选。

## 本地运行

使用 Node.js 24 和 npm 11。在源码根执行以下命令。

```sh
npm --prefix frontend ci
npm run dev
```

Windows 上的局域网开发预览可以从 frontend 目录运行 ./scripts/dev-preview.ps1 -Port 4322。请按需配置允许的开发主机名。

访问终端显示的回环地址。默认中文入口为 /，三语入口为 /zh/、/en/、/ja/。开发服务器为同源的只读 API 请求提供代理。使用本地网关时，请将 PUBLIC_API_BASE 设为网关地址，并在后端允许本地站点的实际来源。开发与预览测试可使用独立的浏览器测试命令，详见下文。

## 独立验收与发布

`npm run data:content` 处理双语首屏，`npm run data:polish` 处理中文详述。227 使用 `--prepare` 准备候选，在禁发状态下追加 `--freeze` 导出已核账批次。生产用量统一计入 `publication`。229 使用独立签核的只读输入，不带这两个选项，核对签核后消费并出包。230 仅开发和模拟。见[内容处理](docs/content-processing.md)与[中文润色](docs/overview-polish-workflow.md)。离线校验运行 `npm run data:validate -- <隔离数据目录>`。

### 227 共用模型索引

1. 在禁止派发的状态下准备核准库，将 `UNIRANK_MODEL_INDEX` 设为共用索引的绝对文件路径。仅在首次建库时运行一次 `python -B -m backend.harness --root <harness-root> --action init`，无需标准输入。记录返回的非秘密 `indexId`。
2. 将该值固定为 227 所有进程的 `UNIRANK_MODEL_INDEX_ID`。对已有账本逐域使用同一入口和对应的 `--root`，以 `--action index` 读取标准输入 `{}`。冻结旧键用 `--action block` 调用 `block_legacy`，标准输入为含 `task` 和 `reference`（64 位小写十六进制摘要）的 JSON 对象。核对已纳入的请求和冻结的历史键，完成核验及授权后才可显式启用 `--live`。
3. 丢库或标识不符时停止派发，恢复原库与原标识并重新核验。禁止循环初始化或自动接受新标识。模拟和回环测试使用各自的临时库，不能接入正式派发。仅在隔离外网并以 httpx 替身测试正式分支时显式初始化模拟身份。

### 独立前端

Cloudflare Pages 选用下表中与项目根目录对应的一行。使用 Node.js 24 和锁文件安装依赖。构建期间不访问站点 API。前端目录应只含版本控制下的公开源码。构建会拒绝遗留在 public 下的业务数据和媒体。

| Pages 根目录 | 构建命令 | 输出目录 |
| --- | --- | --- |
| frontend | npm run build | dist |
| 仓库根 | npm --prefix frontend ci && npm run build | frontend/dist |

在空目录中单独放入 frontend 的内容，依次执行以下命令。

```sh
npm ci
npm run check
npm test
npm run build
npm run test:browser
npm run preview
```

本地合成样本使用 npm run test:browser，需设置 CHROME_BIN 指向本机 Chromium 或 Chrome。测试只在测试进程拦截 API 请求。预览使用编译时配置的公开基址。生产域名 unirank.net、www.unirank.net 和 university-rank-2026.pages.dev 默认使用 https://api.unirank.net，其他域名默认同源。使用自定义媒体域名时需要核对 public/_headers 的 img-src 白名单。自定义 Pages 域或分支预览域需配置 PUBLIC_API_BASE，并核准 API 与新闻服务的跨域来源。显式空值表示同源。状态页保持独立专域读取、禁止缓存和索引。

保留输出中的 _headers 和 _redirects。Pages 通过[站内重写](https://developers.cloudflare.com/pages/configuration/redirects/)将 /{locale}/university/{Qid}/ 交给同一语言的详情壳，兼容 ?id= 与 ?school= 旧入口。页面加载后更新学校标题。榜单筛选、权重、比较与分页保存在 URL，切换语言时保留查询和锚点。沿用原布局的 noindex 策略。

可见页面约每分钟复核站点版本，回到前台立即复查。直接请求版本化的学科、单校、招生分片和相册。并发冲突仅自动复查一次。404 的可选分区省略，故障可手动重试。媒体授权与撤回校验由后端发布和服务层完成。发布前先验证新网关与快照，再切换页面。需要回退时选择与最新撤回要求相符的已核准快照，前端可独立回退到兼容的静态壳。

跨模块联测在仓库根执行 `npm ci`、`npm --prefix backend ci` 和 `npm --prefix frontend ci`，在独立 Python 3.14 环境执行 `python -m pip install -r requirements-dev.txt`。公开契约维护在 `contracts/`，运行 `npm run contracts:sync` 更新前端白名单副本，`npm run contracts:check` 检查漂移。根 `npm test` 依次检查契约、后端及前端。分别运行 `npm run test:node`、`npm run test:python`、`npm run test:frontend` 可定位失败。用 `UNIRANK_DATA_ROOT` 指定隔离数据目录，`UNIRANK_TEST_DIST` 指向已构建的前端目录。

完整回归需要授权的离线验收材料。请在一次性验收检出中按原相对路径预置 `src/data`、`public`、`data`、`archives/campus-release`、`reports`、`samples`、`baseline/{frozen,reports}` 与 `qa/{baseline/inputs,baseline/baseline.json,baseline/baseline.jsonl,selftest/fixtures}`。历史实件测试仍核对原件，部分以检出根为工作目录。档案用例另需将 `UNIRANK_QA_ROOT` 指向[九校冻结样本](qa/README.md#验收工具用法)的绝对目录。用 `npm run data:validate -- <隔离数据目录>` 依次核对样本、目录、媒体、内容、简繁、补充资料与审核记录。请勿将验收材料用于静态站发布。

## 学校档案与省份 API

三语档案只读接口、ETag/last-good/旧资料兜底和隐私优先的 IP 省份接口见 [`docs/profile-api.md`](docs/profile-api.md)。本地可运行 `npm run api:profile`，默认监听 `127.0.0.1:8788`。

在役动态档案与高考地域查询可通过 PUBLIC_PROFILE_API_BASE 单独配置。详情优先显示与当前学校、发布标识相符的动态档案。站点 API 还提供同版本档案、简介与目录。缺少地域信息时可手动选择招生省。相册增量使用 PUBLIC_CAMPUS_API_BASE，新闻使用 PUBLIC_NEWS_API_BASE。各自未配置时使用公共基址。

## 学校新闻

中英日详情页在浏览器中按学校 QID 请求 `GET https://api.unirank.net/api/v1/schools/{QID}/news`。如需使用其他接口，在启动或构建前设置 `PUBLIC_NEWS_API_BASE` 为可公开的服务地址（不含 `/api/v1`）。跨域服务需允许页面来源，浏览器不发送凭据。构建不请求新闻，也没有静态新闻回退。

新闻按发布时间倒序显示最多八条，区分校方和媒体，保留原文标题、语言、来源、UTC 日期与原文链接。接口不可用、返回其他学校的数据或没有有效条目时隐藏该区块。可用 `/zh/university/Q13371/#news`（哈佛）或 `/en/university/?id=Q49108#news`（MIT）直达有新闻的学校。

人工翻译通过 `backend/pipelines/news/translation-ledger.mjs` 的 `await resumeTranslation(db, id, jobs, options)` 取回预览。独立复核后调用 `await approvePreview(db, kind, key, target, preview, { options })`，等待核账和写入完成再关闭数据库。来源发生变化、原文撤回或未核账的结果保持冻结。

聚合人工入口为 `node backend/pipelines/news/aggregate/agent-entry.mjs <动作> <槽位>`，槽位 1 至 4。按 `inspect`、`approve`、`title`、`summary`、`preview`、`release` 分步核验。227 在 `NEWS_AGGREGATE_ROOT/state/agent-191/` 保存仅所有者可读的审批副本，含绑定当前代码、名单与运行环境的 `pins.json`、原始 `source.json`、独立终审的 `decision-<槽位>.json` 及对应 `.sha256`。升级后由审批方重新核准摘要。选源许可只覆盖选源，发布前须复核三语稿及两次翻译的当前核账凭据。程序调用需等待 `preview` 与 `releaseOne` 返回。

## 重新导出

```sh
npm run data:export
npm run data:catalog
npm run data:media
npm run data:supplements
```

`data:export` 导出六校媒体样本；`data:catalog` 在导出前完成院校资格筛选、质量检查和前 1,000 所预排名，再生成详情与对应学科榜。原始数据与审核记录留在数据处理环境。

样本：哈佛、斯坦福、清华、北大、牛津、新加坡国立。校友采用固定种子，从每校影响力候选池抽取最多 16 人。人物教育关系尚未逐人核实。

- [数据契约](docs/data-contract.md)
- [首批样本与验证结果](docs/sample-milestone.md)
- [排名和 infobox 实现说明](docs/rankings-and-infobox.md)
- [当前院校准入与预排名](docs/admission.md)
- [本地图片、授权与 CDN 迁移](docs/media-acquisition.md)
- [南京大学与多伦多大学 Logo 修正](docs/logo-corrections-20260927.md)
- [校徽覆盖率检查与本轮补充](docs/logo-coverage-20260927.md)
- [模型简介与简体中文处理](docs/content-processing.md)
- [详细学校介绍、美国收入与校园安全数据](docs/us-data-and-overviews.md)
- [Qwen 全量中文简介检查、润色及审校工作流](docs/overview-polish-workflow.md)
- [师生人数补全与来源审计](docs/population-backfill.md)
- [调研报告](docs/research-2026-09-13.md)
- 完整质量报告：`reports/<当前 release>/quality.json`

后续重点：抽查院校准入结果，处理身份待确认与分数冲突记录，扩大经过授权核验的校园照片覆盖。图片 URL 使用本地静态路径，后续可以迁移到 CDN。
