# 校园相册交接契约 campus-album-v1

本页供 Wikipedia 采集、tom 存储和站点维护人员使用。所有命令从仓库根目录运行，先执行 `npm ci`。操作仅涉及离线文件和本机预览，正式站点发布另行授权。

## 1. 每校交付一份文件

[JSON Schema](../schemas/campus-album-v1.json) 使用 draft-07。[哈佛真实样例](examples/campus-album-v1/Q13371.json) 保留原始交付状态。校验器为 [interface.mjs](../scripts/campus/interface.mjs)。旧版 [harvard.json](../scripts/campus/harvard.json) 保持原样。

```powershell
node scripts/campus/interface.mjs docs/examples/campus-album-v1/Q13371.json
node scripts/campus/interface.mjs docs/examples/campus-album-v1/Q13371.json --publish
```

首条输出 `16 OK`。第二条执行正式准入检查，当前样例因 `affiliationVerified` 缺失返回 `E_ADMISSION`，退出码非零。该参数只做本地校验。文件名必须是 `<QID>.json`，如 `Q49108.json`。文件名、顶层 `qid`、`items[n].qid`、`items[n].key` 首段四者一致，每个 key 的文件名必须等于完整 `sha256` 加 `.webp`。

|字段|定义|
|---|---|
|`version, qid, schoolName, generatedAt, count, credits, items`|版本固定 `campus-album-v1`，学校名称取站点名录。生成时间为带时区 ISO 8601。count 等于本校去重后 items 长度。待审清单的 count 也只表示交付条数。|
|`id, qid, sha256, key, originalHash, inputHash`|候选号、学校、WebP 的小写 64 位 SHA-256、对象键、原图和评审输入各自的哈希。后三种哈希用途独立。|
|`locale.{zh,en,ja}, features`|原始 caption 按中、英、日顺序映射，保留三项特征。图注只写画面事实。|
|`sourceUrl, commonsPage, title, author, license, licenseUrl`|分别取 url、source 与同名字段。顶层 credits 按 sha256 关联所有署名，保留同图不同署名。缺作者、许可、原作页或许可链接时拒绝该批并交回补录。|
|`width, height, bytes, score, flags`|派生项可选。解码、哈希和尺寸验证使用 WebP 本身。score 为 null 或总分 total 及 topic、technical、composition、diversity，上限依次为 100、35、30、20、15。前三项取 rating.theme、technical、composition。多样性按本校去重后特征频次计算，沿用 album.mjs。无评分时不补零。flags.lowScore 表示总分低于 70，smallImage 表示长边小于 1024 或短边小于 480 像素。低分、小图均保留。|
|`reviewed, status, reviewedAt, reviewer, missing`|reviewed 必须为布尔值，status 取 reviewed、pending、missing 或 suppressed。旧数组缺审核时间与审核人，保留 null。missing 列出缺失的原始字段。|
|`affiliationVerified, storageVerified, cdnVerified`|校属审核、入库与 CDN 回读。缺失的校属审核保留缺失。两项存储标志由本批真实回执计算。原清单五项缺失为 reviewedAt、reviewer、affiliationVerified、storageVerified、cdnVerified。|

原始单校数组须显式指定哈佛。混合扁平数组按每条的 qid 分组，禁止从目录推断学校。采集发现按学校与来源去重，审核、入库和发布各自以 `qid + WebP SHA-256` 为唯一键。重复画面归并署名后再评分。

```powershell
node scripts/campus/interface.mjs scripts/campus/harvard.json --raw --qid Q13371 --cache archives/harvard
node scripts/campus/interface.mjs ../campus-doubao-cli/archives/campus-95/pilot-qa.json --raw --cache ../campus-doubao-cli/archives/campus-95/derivatives
```

转换写到 `archives/campus-v1/<QID>.json`，可通过 `--out` 指定离线目录。原始条目中的 url、source、hash、caption 与 rating 由转换器映射。原始评分数据保存在采集侧，站点只接收分项和图注。离线转换需要对应 WebP。缺失文件停止转换，按采集侧记录处理 missing，禁止伪造图像指标。

## 2. 存储与回执

桶 `unirank-campus` 公开读、私有写。QID 自带 Q。对象键 `<QID>/<sha256>.webp` 使用完整哈希，公开前缀 `https://cdn.knogen.com:10444/buckets/unirank-campus/<QID>/`。403 表示拒绝访问，停止该路径并排查授权。404 表示当前路径缺失。目录禁止列举与具体对象可读可以同时成立。

预留索引 `<QID>/index.json`，UTF-8 JSON。以下为空索引格式示例。单条包含 key、sha256、status，状态取 available、missing 或 suppressed。missing 和 suppressed 数组分别列出对应 key。生成时间使用该索引实际生成时间。存储方维护索引，当前哈佛索引 GET 404。

```json
{"version":"campus-album-v1","qid":"Q13371","generatedAt":"2026-12-19T00:00:00Z","items":[],"missing":[],"suppressed":[]}
```

[receipts.mjs](../scripts/campus/receipts.mjs) 只读事项 123 逐校目录。默认根为 `../campus-upload-receipts/reports/campus-storage-20261219`，可用环境变量 `CAMPUS_RECEIPTS` 或校验参数 `--receipts` 传入根目录。`CAMPUS_RUN_ID` 可明确指定批次。未指定时优先选择 intake 快照唯一批次，其次选择 cdn 快照唯一批次。单文件包含多批时需显式选择。各校读取 `<QID>/{intake,cdn,reuse}.jsonl`。

- 使用同一 `runId + qid + sha256` 且 `status=success` 的记录。只读 sha256，禁止拿 hash、originalHash 或 inputHash 代替。intake 与 cdn 独立计算 storageVerified 和 cdnVerified。跨批、failed、duplicate、缺文件或缺目录无法补齐验证。匿名 GET 只作旁证。
- reuse 只统计与 intake 匹配的复用子集。每批每对象只计一次。已入库数减去复用数得到本批新增入库数。发布数仅由独立发布回执确定。
- 正式交付同时要求许可有效、校属审核通过、reviewed=true 且 status=reviewed、两项存储回执同时命中。清单自报 true 无法替代回执。缺任何条件则拒绝正式导出。负责人确认审核人、审核时间和发布授权后方可发布。
- 本次真实批次 `20261218T235345670175Z-c4b762c25344`。哈佛已验证 16，新增写入 0，全部复用，无发布回执。校属审核、reviewer、reviewedAt 保持缺失。MIT 和斯坦福均未开通入库与发布，待授权。

```powershell
node scripts/campus/receipts.mjs archives/campus-v1/Q13371.json archives/campus-v1/Q49108.json archives/campus-v1/Q41506.json
node --test tests/campus-*.test.mjs
```

|错误码|定位|
|---|---|
|`E_FILENAME / E_TOP_QID / E_ITEM_QID / E_KEY_QID / E_KEY_HASH`|文件名格式、顶层与文件名、条目与顶层、键前缀、键中文件名分别不符|
|`E_SCHEMA / E_COUNT / E_DUPLICATE / E_DATE`|结构或字段类型错误、数量不一致、同校哈希重复、日期错误|
|`E_LICENSE / E_CREDITS / E_SCORE / E_FLAGS`|许可不一致、署名缺失、总分不符、标记错误|
|`E_ADMISSION / E_AMBIGUOUS_RUN`|正式准入未通过，错误含条目下标和缺项，或回执有多批歧义|
|`E_HASH / E_FORMAT / E_DIMENSIONS / E_FORBIDDEN / E_READBACK`|对象哈希、格式、尺寸或体积、访问拒绝、读回校验失败|

## 3. 三校预览与 30 校批量接入

当前 [试点名册](../scripts/campus/pilot.json) 有 30 校，隔离清单共 48 条。哈佛 16 条已审，其余 32 条待审。验收页按名册逐校列出清单数、双回执数、复用、待补齐和发布状态，未收到清单的名册院校显示“未接入”。新增学校时同步名册。名册只驱动本地验收页，正式导出使用独立 registry。

现有批次可从同级采集工作区按以下顺序导入。第一条命令只读采集目录，逐份校验、规范化并在本地缓存对应 WebP。哈佛图片相对源清单位于 `../../harvard/`，其余位于 `../derivatives/`。原作名在导入和署名渲染时去除开头的 `File:`，兼容大小写与冒号前后空格，保留实际文件名及 Commons 原页 URL。

```powershell
node scripts/campus/import-preview.mjs ../campus-doubao-cli/archives/campus-95/preview
node scripts/campus/export-site.mjs --preview
node scripts/campus/dev.mjs
```

每所学校只需以下三步。30 校使用同一格式，按已交付数据逐校登记。

1. 落盘 `archives/campus-v1/<QID>.json` 和 `archives/campus/<QID>/<sha256>.webp`。已有哈佛兼容目录 `archives/harvard`。先执行单文件校验。采集方已有 v1 时直接使用，避免重复转换。
2. 在 `scripts/campus/registry.json` 登记下例同形条目。catalog 和 links 相对 scripts/campus，供原采集管线使用。album 相对仓库根，默认 `archives/campus-v1/<QID>.json`。正式导出只遍历 registry。待审校仅放在隔离目录。
3. 运行 `node scripts/campus/export-site.mjs --preview` 和 `node scripts/campus/dev.mjs` 验收。正式条件齐备后，维护者再执行 `node scripts/campus/export-site.mjs` 及站点构建。两者均不上传。

```json
{"Q13371":{"catalog":"harvard.json","links":"links.json","name":"Harvard University","album":"archives/campus-v1/Q13371.json"}}
```

预览在 `archives/campus-preview` 生成隔离清单，`archives/campus-qa-site` 是专用离线副本。脚本只绑定 `127.0.0.1:4422`，仅在该副本启用 `PUBLIC_CAMPUS_QA=loopback` 和专用编译标记。`/campus-qa.html` 展示缺失审核字段与核验情况。`archives/campus-verification` 保存经回执匹配的内部 v1 副本。正式 dist 不含这些文件。待审标记仅用于验收。相册的“已验证”指存储与 CDN 双回执，发布状态单列。

## 4. 前端读取与版本

- 静态页 `/[locale]/university/[id]/` 和 SPA `/[locale]/university/?id=<QID>` 使用 SchoolGallery。站点继续只设中英文路由，相册内部可切换中文、英文和日文。
- 站点导出将已通过校验的 v1 投影为既有 `schemaVersion: 1` 的站点清单，写到 `public/media/<release>/campus/<QID>.json`。浏览器运行时匿名 fetch `/media/catalog-20260913T072051Z/campus/Q13371.json`。图片使用同目录下 `<QID>/<sha256>.webp`。集中署名页在构建时读取同一清单。链接 `/<locale>/image-credits/#<QID>`。不读取 CDN 目录，不需要签名 URL。
- 404、请求失败、空 photos、版本/学校/发布批次不符、任一条校验失败均隐藏整个相册。换校中止旧请求，渲染时再次核对学校。部分语言槽为 null 时按当前语言、英文、中文、日文顺序取有效描述。alt 为“描述 · 总分/100”，缺分只留描述。原始交付要求三语齐全。
- 新的破坏性改动使用 campus-album-v2 和独立目录、Schema、适配器。已有 v1 和原始数组保留并存。站点按 schemaVersion 显式读取。新增字段先同步 schema 和消费者，禁止静默改变字段含义。

### 静态构建的两种覆盖范围

默认构建每种语言预渲染 6 所院校。[`remote_export.py`](../scripts/remote_export.py) 的 `SAMPLE_IDS` 明确列出哈佛、斯坦福、清华、北大、牛津和新加坡国立。[样本契约](data-contract.md) 对这 6 校额外提供双语资料和校友图集。`src/data/release.json` 指向 `sample-20260913T072051Z`，`src/lib/data.ts` 成功读取 `ranking/core.json` 的 6 条记录，静态页的 `getStaticPaths()` 默认遍历这张表。首页把相同 6 校传入 Rankings 的 featured 属性，其余 994 校的链接走 SPA。独立的 `src/data/catalog.json` 指向 `catalog-20260913T072051Z`，其 `ranking.json` 有 1,000 个不同 ID，`universities/<QID>.json` 有 1,000 份详情。

需要核验整份名录时，在独立构建目录显式设置 `UNIRANK_STATIC_SCOPE=catalog`。该选项扩大静态模板遍历范围，首页、榜单链接和 SPA 路由保持原样。6 校继续使用原始样本资料和校友模块，另外 994 校直接读取双语 catalog 资料并省略校友模块。两种构建都不启用相册 QA。仅在确认数据和发布权限后才可另行发布。

```powershell
# 在具有 LF 数据文件的独立副本中执行。测试与构建使用同一范围。
$env:UNIRANK_STATIC_SCOPE = 'catalog'
npm.cmd run build
if ($LASTEXITCODE -eq 0) { node --test tests/campus-build.test.mjs }
Remove-Item Env:UNIRANK_STATIC_SCOPE
```

默认构建省略上述范围变量。已有独立构建时可将 `UNIRANK_TEST_DIST` 指向该产物目录。测试按所选范围对比中英文详情路径、校友模块和两个 SPA 入口。随后逐文件搜索 [30 校快照](../reports/campus-122-pilot.json) 的 32 个 `reviewed=false` 完整哈希，检查相对路径、文件内容及文件本身的 SHA-256，并搜索预览角标。显式指定构建目录或 catalog 范围时，缺少产物会导致测试失败。

2026-12-19 [两种构建实测](../reports/campus-album-122.md) 分别覆盖默认中英文各 6 个详情页和名录中英文各 1,000 个详情页。Astro 分别生成 19 页与 2,007 页，另有一个从 public 复制的状态页。扫描文件分别为 5,087 个与 7,075 个，两次预览角标和 32 个待审哈希均为 0 命中。

## 5. 计数边界

哈佛相册已审清单 count=16，与本批 16 个回执键一一对应。`/api/v1/operations` 的 `data.photos.total` 是全校累计成功评审输入哈希去重数。`backend/status/collect.py` 的 photos() 合并 gallery、restored、verified、ratings，不按学校过滤，排除 bench。该数不可归给 Q13371，禁止用作任何学校图数或准入条件。

本次快照 total=14，首末完成时间 1797585285 与 1797586260，at 为采样时间，added、updated 按北京自然日切分。将该历史窗口与哈佛复核档案交叉比对，id 7 校园秋色航拍 `45f4d158488e`、id 16 怀德纳图书馆盾徽旗 `4db7e1fcc204` 仅在 bench 出现，解释本次 14 与 16 的差额。两者独立保留。采集侧若决定纳入上述两张，应通过真实管线产生 gallery 或 verified 成功记录。
