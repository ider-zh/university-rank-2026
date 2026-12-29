# University Rank 2026

Astro + Tailwind CSS + React 的世界大学静态站点。预处理先审核高等教育机构资格和资料完整性，再按来源综合分保留前 1,000 所学校。支持搜索、地区筛选、五维调权、排序分页、旧版学科榜和四校对比；学校详情及 infobox 按需加载。学校 Logo 和已获取的真实校园主图保存在本地，六所样本大学额外提供校友雪碧图。

当前是开发核验版，不是官方榜单。企业、非高等教育学校及身份不明记录不会直接进入公开排名；收录依据和排除原因保留在质量报告。网站名次在通过筛选的集合内重算，原始分数和来源名次保留用于追溯，不修改源数据库。调权仅重排已入选的 1,000 所学校，不会召回预筛选之外的学校。

## 本地运行

干净检出后从仓库根执行 `npm --prefix frontend ci`，再执行 `npm run test:sample` 和 `npm run dev:sample`。本机样本仅生成两所虚构学校，检查中、英、日首页与详情页，关闭 API 代理。使用终端显示的回环地址访问 `/zh/`、`/en/`、`/ja/`。这条路径无需 Python、历史数据、制品地址或发布锁。

在 `frontend/` 使用 Node.js 24 和 npm 11。依赖由该目录的 `package-lock.json` 锁定。首次使用在该目录执行 `npm ci`。在仓库根执行 `npm run frontend:stage -- <隔离样本目录>`，从已审核的本地样本准备开发资源。该命令校验两份版本指针和目录摘要，保留已存在的资源。

在 `frontend/` 或仓库根执行 `npm run dev`，访问 `/zh/`、`/en/`、`/ja/`。开发代理只接受站点用到的查询与 GET、HEAD 请求。Windows 局域网预览可在前端目录运行 `./scripts/dev-preview.ps1 -Port 4322`。需要额外主机名时在本地配置 Astro 的允许列表。

## 独立验收与发布

`npm run data:content` 处理双语首屏，`npm run data:polish` 处理中文详述。227 使用 `--prepare` 准备候选，在禁发状态下追加 `--freeze` 导出已核账批次。生产用量统一计入 `publication`。229 使用独立签核的只读输入，不带这两个选项，核对签核后消费并出包。230 仅开发和模拟。见[内容处理](docs/content-processing.md)与[中文润色](docs/overview-polish-workflow.md)。离线校验运行 `npm run data:validate -- <隔离数据目录>`。

### 227 共用模型索引

1. 在禁止派发的状态下准备核准库，将 `UNIRANK_MODEL_INDEX` 设为共用索引的绝对文件路径。仅在首次建库时运行一次 `python -B -m backend.harness --root <harness-root> --action init`，无需标准输入。记录返回的非秘密 `indexId`。
2. 将该值固定为 227 所有进程的 `UNIRANK_MODEL_INDEX_ID`。对已有账本逐域使用同一入口和对应的 `--root`，以 `--action index` 读取标准输入 `{}`。冻结旧键用 `--action block` 调用 `block_legacy`，标准输入为含 `task` 和 `reference`（64 位小写十六进制摘要）的 JSON 对象。核对已纳入的请求和冻结的历史键，完成核验及授权后才可显式启用 `--live`。
3. 丢库或标识不符时停止派发，恢复原库与原标识并重新核验。禁止循环初始化或自动接受新标识。模拟和回环测试使用各自的临时库，不能接入正式派发。仅在隔离外网并以 httpx 替身测试正式分支时显式初始化模拟身份。

### 独立前端

单独复制 `frontend/` 到空目录。预置与 `src/data/catalog.json` 和 `src/data/release.json` 版本匹配的公开资源到 `public/{content,data,media,news,overviews,school-profiles,us-data}`，在前端目录依次运行以下命令。

```sh
npm ci
npm run assets:prepare
npm run check
npm test
npm run build
npm run preview
```

发布锁 `assets.lock.json` 由发布端提供，含 `version: 1`、`scope: public`、`rights: approved`、`review: approved`、`catalog`、`sample`、`withdrawalWatermark`、`withdrawn`、`inventory`。用 `scripts/assets.mjs` 的 `inventory(root)` 计算文件数和内容摘要。`withdrawn` 列出已撤回文件的 SHA-256，无撤回时传空数组。构建先核锁，再校验公开数据与媒体，最后输出 `dist/`。私有审核仍在发布端执行。

仅在隔离验收时设置 `UNIRANK_ISOLATED_TEST=1` 使用样本目录生成的 `.cache/isolated.lock.json`。隔离产物仅供本地核查。Pages 使用 `frontend` 为根、`npm run build` 为构建命令、`dist` 为输出，监听 `frontend/*`。生产与预览的公开地址变量见 `.env.example`。

Pages 的干净构建需要随源码提供两份版本指针和已批准的锁。将 `UNIRANK_ASSET_URL` 配成无鉴权、无查询串、无重定向的固定 HTTPS 文件地址。锁的 `archive` 对象必须含压缩包的 `bytes` 和小写十六进制 `sha256`。用 gzip 压缩 USTAR，仅打包上述七个 `public/` 子目录，保留空目录。准备命令先检查压缩字节和摘要，再在临时目录核对内容清单、授权和撤回记录，最后安装。已预置的目录只做离线核对。隔离测试只接受预置目录或本地 `assets.tar.gz`，不会下载生产包。

跨模块联测在仓库根执行 `npm ci`、`npm --prefix backend ci` 和 `npm --prefix frontend ci`，在独立 Python 3.14 环境执行 `python -m pip install -r requirements-dev.txt`。公开契约维护在 `contracts/`，运行 `npm run contracts:sync` 更新前端白名单副本，`npm run contracts:check` 检查漂移。根 `npm test` 依次检查契约、后端及前端。分别运行 `npm run test:node`、`npm run test:python`、`npm run test:frontend` 可定位失败。用 `UNIRANK_DATA_ROOT` 指定隔离数据目录，`UNIRANK_TEST_DIST` 指向已构建的前端目录。

完整回归需要授权的离线验收材料。请在一次性验收检出中按原相对路径预置 `src/data`、`public`、`data`、`archives/campus-release`、`reports`、`samples`、`baseline/{frozen,reports}` 与 `qa/{baseline/inputs,baseline/baseline.json,baseline/baseline.jsonl,selftest/fixtures}`。历史实件测试仍核对原件，部分以检出根为工作目录。档案用例另需将 `UNIRANK_QA_ROOT` 指向[九校冻结样本](qa/README.md#验收工具用法)的绝对目录。用 `npm run data:validate -- <隔离数据目录>` 依次核对样本、目录、媒体、内容、简繁、补充资料与审核记录。请勿将验收材料用于静态站发布。

## 学校档案与省份 API

三语档案只读接口、ETag/last-good/旧资料兜底和隐私优先的 IP 省份接口见 [`docs/profile-api.md`](docs/profile-api.md)。本地可运行 `npm run api:profile`，默认监听 `127.0.0.1:8788`。

浏览器端档案与高考省份请求按以下顺序解析基址：构建/运行时显式设置的 `PUBLIC_PROFILE_API_BASE`（也兼容 `PUBLIC_API_BASE`）优先；页面运行在 `unirank.net` 或 `www.unirank.net` 时默认使用 `https://api.unirank.net`；本地和预览域名默认同源。显式设置为空字符串可强制同源。档案 API 失败时动态详情回退到静态 `school-profile-v1` 文件；省份接口无法确认时不猜测，高考筛选保持手动选择招生省。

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
