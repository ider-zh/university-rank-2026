# 事项 122 · 院校相册本地验收

2026-12-19，北京时间。分支 `jack/unirank-campus-album`，从 `04127c5` 独立工作树开始。仅本地开发与演练。未推送、未上线、未上传对象、未修改新闻或排名数据，未写生产状态或任何外部回执。

**本地验收** [30 校清单](http://127.0.0.1:4422/campus-qa.html) · [哈佛中文](http://127.0.0.1:4422/zh/university/Q13371/) · [哈佛英文](http://127.0.0.1:4422/en/university/Q13371/) · [MIT SPA](http://127.0.0.1:4422/zh/university/?id=Q49108) · [斯坦福](http://127.0.0.1:4422/zh/university/Q41506/) · [无相册的新加坡国立大学](http://127.0.0.1:4422/zh/university/Q738236/) · [首页](http://127.0.0.1:4422/)。预览机仅绑定回环地址。重启使用 `node scripts/campus/dev.mjs --serve`。完整重建见[接口交接](../docs/campus-album-interface.md)。

## 基线与来源

- 只读访问 [生产中文页](https://www.unirank.net/zh/university/Q13371)、英文页、中文 SPA 及首页均为 200。生产中文响应 33,790 字节，SHA-256 为 `3871ca4f3ffab60522839ab9f4006a20e05a216d3dd3de7bcb065c8694cdad19`。静态页挂 SchoolHeader、UsSupplement、SchoolNews，未挂 SchoolGallery。SPA 客户端 `UniversityDetail.BYKaUUZu.js` 同样未检出 SchoolGallery 或 /campus/。完整响应及资源摘要见[逐项证据](campus-album-122-evidence.json)。
- 事项 107 的部署记录（`jack/unirank-status:reports/status-107.md`）记载 f9a5e25 在既有 dist 上补充状态页。独立 LF 归档重建 f9a5e25 得 5,085 文件。对照生产的 7 个资源中，SchoolHeader、UsSupplement、SchoolNews、Rankings、React client 五项同名且逐字节相同。生产 CSS `catalog.S_0QCDrb.css` 和 SPA 包与重建的 `catalog.BG4G6By9.css`、`UniversityDetail.BGNm7BV5.js` 不同，未据此猜测当前精确提交。基线采用现网结构、实测资源与既有部署记录。生产状态页 HTML、JS、CSS 与状态分支按 LF 归一化一致。
- 相比 8058eee，04127c5 已在 `src/pages/[locale]/university/[id].astro` 和 `src/components/UniversityDetail.tsx` 接入相册，均位于 Infobox 之后、新闻之前。原 `scripts/campus/export-site.mjs` 从 registry、已审数组与缓存生成清单，原 image-credits.astro 构建时读取清单。旧报告见 [20261218 记录](campus-gallery-20261218.md)。参考工作区有旧截图 9 张，`git ls-tree` 确认该提交的 reports/screenshots 不含受跟踪文件。原 tests/campus-album、campus-site 与 status-campus-contract 测试保留。
- 04127c5 缺少已上线的 `public/_headers` 和 `public/system`。从 f9a5e25 原样补入四个文件，`git diff f9a5e25 -- public` 为空。源码差异仅涉及相册、两入口挂载、署名和样式，没有新闻与榜单冲突。前端增加完整清单校验、换校同步隔离、三语回退、平板三列、灯箱可访问名称与分页播报，署名页逐校隔离损坏清单，移除可见 QID 及原作名称空间前缀。
- 范围外发现：首轮牛津空态与同一生产页仍有“AI 辅助资料摘要 · 待人工复核 · 百科来源”和“背景照片：… 已缩放、背景裁切与遮罩”等原站文案。按协调方要求留作独立事项，本轮不改资料与背景图模块。

## 16 张与全校状态 14 的对账

[证据 JSON](campus-album-122-evidence.json) 按清单顺序记录对象全键、请求状态、MIME、精确字节数、尺寸、图注、总分、评审输入哈希、批次及回执。对 `https://cdn.knogen.com:10444/buckets/unirank-campus/Q13371/` 的匿名目录请求 403，index.json 404。逐个 GET 已知 16 个完整 SHA-256 对象全部 200、image/webp，共 9,636,056 字节，单图 251,482 至 1,016,710 字节。短键探测未命中。目录不可列举，结论仅覆盖这 16 个已知对象。解码、WebP 哈希、三项原始哈希唯一性、四项分数、尺寸与原始数组和 [逐图复核](campus-harvard-20261218.json) 一致。匿名 GET 只作旁证。

[全校状态](https://api.unirank.net/api/v1/operations) 的 `data.photos` 快照为 total=14、added=0、updated=0、at=1797637059、start=1797585285、last=1797586260。at 为采样时间，start/last 为首末完成时间，新增与更新按北京时间自然日切分。`jack/unirank-status:backend/status/collect.py:108` 的 photos() 只按输入哈希合并 gallery、restored、verified、ratings 成功结果，无 qid 维度。**14 是全校累计评审指标，不可归属 Q13371，不参与院校准入或相册计数。**

历史档案交叉比对可解释该窗口的数值差。gallery 的 11 个成功输入、restored 恢复的 id 22、26、verified 的 id 21 合计 14 个。其余两张仅有 bench 记录，分别为 id 7 校园秋色航拍 `45f4d158488e` 和 id 16 怀德纳图书馆盾徽旗 `4db7e1fcc204`。16 张均已审、无重复或淘汰。相册 16 与状态 14 独立保留。若要纳入上述两张，由采集侧决定是否真实重跑并产生 gallery 或 verified 成功记录。回归测试按历史档案检查差额 ID、哈希和数量，拒绝用全校 total 覆盖单校 count。

## 试点、核验与上线前缺项

- [交接文档](../docs/campus-album-interface.md) · [Schema](../schemas/campus-album-v1.json) · [哈佛原始交付样例](../docs/examples/campus-album-v1/Q13371.json) · [30 校逐条快照](campus-122-pilot.json)。名册 `scripts/campus/pilot.json` 与正式 registry 分离。采集工作区 `archives/campus-95/preview` 只读导入 30 份，48 图中哈佛 16 条 reviewed=true，其余 32 条 reviewed=false，全部仅用于隔离验收。27 个 File: 标题前缀已去除，30 份校验全部通过，items 和 credits 以 File: 开头的标题 0 条。保留斯坦福 1280×320 小图、LSE 69 分低分图，JHU 仅有 AMR I, JHU.jpg。MIT id 4 树木图标记校属待核。
- 实读 `campus-upload-receipts/reports/campus-storage-20261219/Q13371/{intake,cdn,reuse}.jsonl`。三份各有 16 条 success，runId `20261218T235345670175Z-c4b762c25344`。以 runId + qid + sha256 与清单逐一相交。**已验证 16、新增写入 0、全部复用、无发布回执**。reuse 是 intake 子集。`archives/campus-verification/Q13371.json` 的 16 个 storageVerified、cdnVerified 均由同批回执设为 true。未写 published。校属审核、审核人 reviewer、审核时间 reviewedAt 保留缺失，预览验收表单列。`--publish` 返回 E_ADMISSION，16 条均缺 affiliationVerified。
- 其他 29 校的审核、存储与 CDN 核验待补齐，入库和发布未开通。正式上线还需负责人明确授权，完成署名许可核验、回归、校属及审核资料补齐，独立记录发布回执。当前不具备上线条件。
- 本地 QA 位于 `archives/campus-preview`、`archives/campus-qa-site`，仅专用本机预览脚本设置 loopback 与编译开关。开发角标受 previewMode 控制。首次检查只覆盖默认构建的 6 校中英文静态详情和该次构建的其他文件。院校 ID 原本存在于榜单、资料和路由，隔离检查针对相册路径和待审图片哈希。

## 补验 · 默认六校和千校构建覆盖面

`scripts/remote_export.py` 的 `SAMPLE_IDS` 固定 6 校。`src/lib/data.ts` 按 `src/data/release.json` 成功读取 `public/data/sample-20260913T072051Z/ranking/core.json`，其中只有哈佛、斯坦福、清华、北大、牛津和新加坡国立。默认 `getStaticPaths()` 遍历这 6 条记录及 zh、en 两个语言，生成 12 个详情页。首页的 featured 与该样本相同，Rankings 将其余 994 校链接到 SPA 查询页。这是样本契约的分工。千校榜单与资料由 `src/lib/catalog.ts` 另读 `catalog-20260913T072051Z`，实测 ranking.json 有 1,000 个唯一 ID，1,000 份独立详情均存在。

补验在独立 LF 副本设置 `UNIRANK_STATIC_SCOPE=catalog` 后执行 `npm.cmd run build`。Windows 的 python3 由临时命令转交本机 Python 3，数据校验和 Astro 生产构建均通过。未启用 QA，也未改变默认路由、榜单或线上数据。静态模板对新增的 994 校读取 catalog 双语资料，校友区块仍仅在有校友样本的 6 校生成。

|构建产物|中文详情|英文详情|Astro 生成页|目录内 HTML|扫描文件|预览角标命中|32 个待审哈希命中|
|---|---:|---:|---:|---:|---:|---:|---:|
|默认 `dist/`|6|6|19|20|5,087|0|0|
|千校 `test-results/coverage-build/dist/`|1,000|1,000|2,007|2,008|7,075|0|0|

每次另有 7 个 Astro 页面，包含根首页、双语首页、双语署名页和两个 SPA 入口。目录内 HTML 还包括复制自 public 的 `system/status.html`。数量统计为本地生成文件与路径核验，未逐校执行浏览器交互。

[构建回归测试](../tests/campus-build.test.mjs) 按名录逐校核对双语路径和相册、新闻挂载点，并核对校友区块实际标记。取 [30 校快照](campus-122-pilot.json) 中 reviewed=false 的 32 个不同 SHA-256，逐一检查每个文件的相对路径、原始字节和文件摘要。独立反例分别将待审哈希放入 HTML、文件名并给真实图片改名，三处全部检出，测试按预期失败。对实际构建执行结果如下。

```text
default  files=5087 html=20 pendingHashes=32 hashHits=0 badgeHits=0
catalog  files=7075 html=2008 pendingHashes=32 hashHits=0 badgeHits=0
```

千校构建日志位于 `test-results/coverage-build.log`，测试输出位于 `test-results/coverage-full-final.log`。复跑时在仓库根设置 `UNIRANK_STATIC_SCOPE=catalog` 和 `UNIRANK_TEST_DIST=test-results/coverage-build/dist`，执行 `node --test tests/campus-build.test.mjs`。默认范围检查不设上述变量。

## 测试和演练

- 最终结果为相册专项 44/44，含回执匹配 12/12。完整 Node 套件原工作树 104/109，隔离 LF 副本 109/109。Python 52/52。30 份输入逐份校验均通过，48 条标题前缀残留 0，中文和英文署名页各 48 项，浏览器提取可见正文均无 File:。首轮检查发现既有校徽署名也嵌入了文件名称空间，在署名页显示时一并去掉前缀，保留作者和文件名。30 校表实测 30 行，缺清单时标“未接入”。
- 回执合成测试覆盖同批成功、跨批、缺 intake、缺 cdn、duplicate、failed、错学校、错 SHA、复用子集、仅有复用、目录缺失和批次歧义。复跑 `node --test tests/campus-receipts.test.mjs`。实际三校首轮结果为哈佛 intake=16、cdn=16、both=16、reused=16、newIntake=0，MIT 与斯坦福各项匹配数均为 0。30 校阶段其余待审条目同样无可匹配回执。
- 30 校最终构建重跑同一回滚演练，冷启 1837 ms，含验证 2133 ms，回滚 76 ms，含验证 187 ms，恢复 73 ms，含验证 172 ms。相册版切换前后校验和均为 `1f7a0b69ced60152c7841f4dc4853a62cebea703c337d52246acaca8e63862fc`，基线校验和与首轮一致。记录见 `test-results/rollback-30.log`。
- `node --test tests/*.test.mjs` 在本机 CRLF 工作树的 5 项旧数据契约失败均指向 quality-summary.json 长度差异。`git ls-files --eol` 显示索引 LF、工作树 CRLF。另将暂存树以 `git -c core.autocrlf=false archive` 导出 LF 副本，预加载仅含 `import sharp from 'sharp'; sharp.cache(false);` 的文件避免 Windows 临时图片锁，重跑完整套件。未修改数据文件或原校验器。
- `python -m unittest discover -s tests -p '*_test.py'` 52/52。Playwright Chromium `python scripts/campus/acceptance.py` 覆盖静态与真实 SPA、三语、键盘循环/焦点恢复/Esc、触摸事件、分页、四种宽度和坏清单。手机为 390 像素模拟视口，触摸通过浏览器 TouchEvent 测试，未用实体手机。
- 两轮 `node scripts/campus/export-site.mjs --preview` 对 30 份清单和 48 个 WebP 的 78 个文件逐字节一致。按相对路径排序、逐文件 SHA-256 后将紧凑 JSON 映射再做 SHA-256，得到 `ba6a4c0e45b531825b03c7c8eaf153c549f568196559156a62df99f4dff7b193`。未排除时间戳。generatedAt 仅在原始转换时生成。正式导出受校属和回执拦截，未绕过。
- 在 `test-results/baseline` 用 `git -c core.autocrlf=false archive -o test-results/base.tar f9a5e25 src public astro.config.mjs package.json tsconfig.json`、`tar -xf test-results/base.tar -C test-results/baseline` 解包，再从该目录运行 `node ../../node_modules/astro/bin/astro.mjs build`。保留前版 dist 与隔离相册副本。`node scripts/campus/rollback-drill.mjs` 在独立回环端口 4423 实测切换。三校验收版冷启 3379 ms，含验证 3808 ms。切回前版 123 ms，含验证 289 ms。恢复相册 104 ms，含验证 274 ms。前后相册中文哈佛 HTML 摘要均为 `3db144af85531d9407b2a0bad1ed028028ab9054ed733717a7061b338bad81bf`，基线为 `887beece868689d3a06d00a6ce4fa1943a9d1a4b14ee3b3cdcbd44c82091b33e`。检查首页、中英文详情、SPA 壳、状态页与保留文件字节一致，新闻组件保留，相册标记有→无→有，清单 HTTP 200→404→200。日志 `test-results/rollback.log`。演练期间 4422 端口独立运行。真实回滚应保留发布前生产部署 ID 与 dist，经授权切回上一成功部署并复验相同检查点。本次没有调用生产控制面。

## 截图

[截图目录](screenshots/campus-122/) 内 Harvard 的 zh、en、ja、tablet、mobile、lightbox、spa 分别为中文桌面、英文、日文局部切换、平板、手机、灯箱、查询入口。MIT 的 preview、mobile、spa-page 证明客户端已渲染两张。Stanford 的 preview、mobile 覆盖全景小图。home 为原站首页。oxford-no-gallery 为三校阶段空态，30 校纳入牛津后改用 nus-no-gallery 验证空态。review 为本地验收表。
