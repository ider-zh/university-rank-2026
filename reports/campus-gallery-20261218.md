# UniRank 校园相册开发记录（2026-12-18）

## 基线与保留范围

- 基线提交：`jack/uni-news-api` `c338073`；工作分支在其上保留并行新闻改动（共享 8 路本地推理槽位的新闻发现/翻译/状态），本次未改动新闻抓取、翻译与接口契约，未推送、未部署、未改榜单。
- 已有成果保留：`scripts/campus/harvard.json` 16 条复核记录、`links.json`、`reports/campus-harvard-20261218.md`、独立离线相册模板与既有详情页、新闻模块。
- 本次修复：相册筛选与评分口径、三语局部切换、署名专页与离线内嵌授权、管线调度与限速、本地/模拟存储往返、隔离 mock 端到端验证。

## 一、227 相册调度与视觉管线

- **发现与疑难复核**：OpenCode `1.19.6` 负责候选发现与疑难样本复核；常规视觉评分直连本地 Qwen 网关，不经过 OpenCode 转写。无图对照样本只走对照路由，不进入评分路由。
- **来源与授权留证**：每条记录保留作者、标题、授权、授权链接、Commons 文件页；清单 `credits` 与既有「图片来源与授权」页面一致，相册前台不弹出来源窗口。
- **评分口径**：先按哈希去重，再在去重集合上计算主题/技术/构图/多样性四项细分与总分；低分(<70)、小图(长边<1024 或短边<480)图片保留在相册，前台不展示低分、小图标记；缺分省略分数角标与 alt 分数段。
- **去重与缓存**：按 WebP SHA-256 归并同一画面并合并授权；原图、输入采样、WebP 按哈希缓存。
- **限速与断点**：直连评分在共享槽位并发下经锁串行化最小请求间隔（`UNIRANK_DIRECT_INTERVAL_S`）；已评分输入哈希写入 `ratings.jsonl`，续跑跳过；发现/复核/恢复分别落 `gallery/verified/restored.jsonl`。
- **pipeline 调度**：`vision.py` 提供 `pipeline` 子命令，按 `registry.json` 遍历院校：发现提示使用各校名称（不固定为 Harvard），从该校相对清单读取链接表，返回序号按清单 `id`（从 0 开始）匹配；只对选中且复核许可有效、哈希与样本字节匹配、未评分的样本调度。普通样本直连 Qwen，标记 `hard` 的疑难样本带图走 OpenCode 复核。发现结果按学校、候选表哈希与提示哈希落入本地 `discovery.json`，相同参数第二轮不调模型；评分断点按输入哈希 + 路由 + 提示哈希复用，复核记录不会当成常规直连评分。发现失败明确报错；成功与失败按校汇总，兼容既有目录结构。`score` 命令沿用同一调度、关闭发现步骤，pipeline 与 score 复用同一文件锁和共享推理槽位。
- **多校**：`registry.json` 登记各校清单，调度遍历注册院校；隔离测试用 `UNIRANK_POOL` 指向临时 SQLite。
- **运行入口**：`scripts/campus/prepare.py`（校验/恢复哈希锁定衍生图）、`scripts/campus/vision.py`（发现/复核/直连评分/调度）、`scripts/campus/album.mjs`（评分归并与独立预览）、`scripts/campus/export-site.mjs`（站点清单导出）。

## 二、院校详情页相册与署名

- `SchoolGallery.tsx` 同时接入静态详情页 `[locale]/university/[id].astro` 与 SPA 查询入口 `UniversityDetail.tsx`（`/university/?id=<QID>`）；原页面、补充资料与新闻模块保持不变。
- **三语**：清单保留中/英/日三段描述；站点路由仅中英，相册内部提供中/英/日局部切换，灯箱描述、分项标签、alt 与分数跟随所选语言；日文分项「主題」已校正。
- **响应式与交互**：手机两列、平板三列、桌面四到五列；灯箱支持左右切换、Esc 关闭、触摸滑动、分页计数。
- **评分展示**：缩略图角标仅在有总分时显示 `总分/100`；灯箱内显示四项细分；alt 为「描述 · 总分/100」，缺分仅保留描述。
- **跨校隔离**：切换院校时先清空本地清单，再按新 `id` 拉取；无清单或校验失败时相册区块不渲染，不残留上一校内容。
- **署名专页**：`image-credits.astro` 在构建时读取生成的 campus 清单，按院校校名小标题锚点集中列出每张照片的原作名、作者、授权链接、Commons 原页与本地副本，不展示 QID 技术标识；原有校徽/主图条目与新闻配图条目保留。相册底部链接直达该院校锚点 `/<locale>/image-credits#<id>`；清单与图片由 `export-site.mjs` 从复核记录导出，哈希、尺寸、授权校验通过后写入，公开清单不含提示词、模型原始输出或内部字段。

## 三、存储复查（仅既有授权）

- 只读未授权探测：`http://192.168.1.227:8333/unirank-campus/` 与对象路径返回 `403 AccessDenied`；`https://cdn.knogen.com:10444/unirank-campus/` 返回 `403 Forbidden`。记录为匿名 403，不推断签名或凭据失败原因。
- 未扩大权限、未写入或轮换凭据、未修改公网与网关配置；仓库内不保存 S3/CDN 密钥。
- 本地文件存储与内存模拟对象存储往返：缺失对象读回为 null（404）；被拒对象返回独立的 403 标记，不与 404 混淆。导出时遇到 403 立即中止报错，不向该对象写入本地副本；磁盘写入后按 SHA-256 读回核对；真实对象上传留待既有授权渠道恢复后在 227 执行。

## 四、状态监控契约

- 复用 `unirank-status` 原始契约文件（`modules.json`、`status-v1.json`、`metrics.py` 与上级版本一致，未改写）；本仓库只保留独立的 `campus.py` 快照汇总，由 `gallery/restored/verified/ratings` 本地日志汇总，只输出计数与时间戳，不泄露图片描述、模型输出或身份信息。
- 测试事件只写本地状态，未向生产状态接口发送任何样本。

## 五、测试与构建

- 真实数据：`python scripts/campus/prepare.py` 校验 16 张 WebP 与 16 张 JPEG 全部通过；`node scripts/campus/album.mjs` 生成 16 图、16 项已评分；`node scripts/campus/export-site.mjs` 导出 16 图、0 缺失。
- Node：`node --test tests/*.test.mjs` — 80 项，75 通过；5 项失败为基线已存在的 LF/CRLF 字节契约问题（校友样例、ID 去重、五维一致性、精灵图尺寸、人员顺序），与本次改动无关。
- Python：`python -m unittest discover -s tests -p "*_test.py"` — 52 项全部通过，含管线调度/限速/路由落日志与双校端到端 mock 测试。
- 管线 mock 实测：隔离临时双校目录并自带链接表，默认 `discover=True`、不注入链接映射；第一次运行按序号只调度选中样本，未选样本不推理，疑难样本走复核；第二次运行发现缓存与评分断点同时复用，不再发起任何模型调用；未复核与授权不符条目被跳过。
- 回归覆盖：未复核与授权链接不一致被拒绝、去重先于评分且总分不受重复条目影响、哈希不符与非 WebP 抛错、缺失衍生图跳过、内存存储 404 与 403 区分且 403 中止导出不写入、磁盘读回哈希一致、缺分 alt 省略分数段。
- 本轮未运行长耗时站点构建；`astro build` 此前已成功生成站点。

## 六、离线预览与截图

- 独立离线相册：`archives/harvard/preview/Harvard.html`（本地生成，随 `archives/` 忽略，不入库，可离线打开）；内嵌集中署名与授权弹窗，断网可查看每张照片的作者、原作、授权链接与原页入口，三语切换与灯箱保持可用。
- 站点截图：`reports/screenshots/`
  - `harvard-zh-desktop.png`：静态入口中文相册全貌。
  - `harvard-spa-zh-desktop.png`：SPA 查询入口相册与页面模块完整。
  - `harvard-zh-mobile-gallery.png`：手机两列相册。
  - `harvard-en-gallery.png`：英文相册。
  - `harvard-ja-gallery.png`：相册内部切换日文。
  - `harvard-lightbox.png`：灯箱、分页、四项细分与分数。
  - `stanford-zh-no-gallery.png`：无相册院校概况与新闻保持完整。
  - `standalone-offline-desktop.png` / `standalone-offline-mobile.png`：独立离线预览桌面与手机。

## 七、阻塞与后续

- 227 专桶写权限与 CDN 反代仍为匿名 `403`；真实 WebP 上线需在既有授权渠道恢复后于 227 跑 `prepare.py`/`export-site.mjs`，本仓库不申请新权限。
- 公开站点相册清单与图片为本地产物，已在 `.gitignore` 排除。
- 五个基线数据契约失败受本机换行符影响，需在统一 LF 环境复核，不在本次修复范围。
