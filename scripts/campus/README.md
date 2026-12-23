# Harvard offline gallery

本目录仅供开发预览。独立 HTML 使用站点的屋顶书本标记、纸色背景、深蓝文字和红色强调线。它不进入 Astro 路由或 public。署名集中在站点既有「图片来源与授权」页面，相册内不再弹出来源窗口。每张衍生图沿用列出的单图许可。模板仅接收审核后的三语图注、分项、图片字节和署名，模型原始回答与运维记录只保留在内部。

## 在仓库根目录复现

使用 Node 24、项目已有的 sharp、Python 3.14、Pillow 12.1.1 及 requests。已有缓存时可离线运行。首次下载只访问审核通过的 Commons 链接。上游字节或编码器输出改变时校验会中止，应核图及重新固定哈希后再更新。

```sh
python scripts/campus/prepare.py
node scripts/campus/album.mjs
node --test tests/campus-album.test.mjs
python -m http.server 4387 --bind 127.0.0.1 --directory archives/harvard/preview
```

访问 [本地哈佛相册](http://127.0.0.1:4387/Harvard.html)，或直接打开 `archives/harvard/preview/Harvard.html`。浏览图片、切换语言、分项及内嵌署名授权面板均可离线使用；面板集中列出每张照片的作者、原作、授权链接与原页入口，外链仅在点击时访问。完整分项与哈希写入同级预览目录之外的 `archives/harvard/scores.json`。关闭本机 http.server 即停止预览。

## 数据流程

- `links.json` 为从 Commons 的 [Campus of Harvard University](https://commons.wikimedia.org/wiki/Category:Campus_of_Harvard_University)、[Harvard Yard](https://commons.wikimedia.org/wiki/Category:Harvard_Yard)、[Widener Library](https://commons.wikimedia.org/wiki/Category:Widener_Library)、[Memorial Hall](https://commons.wikimedia.org/wiki/Category:Memorial_Hall,_Harvard_University)、[Harvard Stadium](https://commons.wikimedia.org/wiki/Category:Harvard_Stadium) 通过 categorymembers 查询整理出的 30 个文件名。仅链接发现阶段提供学校和文件名。OpenCode 从链接中挑选跨场景样本，模型返回的序号必须回指原表。
- `harvard.json` 是已逐图核对的内部清单。写入前使用 imageinfo 的 extmetadata 核对作者、授权条款、原页与类别。id 是候选序号，originalHash 对应实际下载文件（可能是 Commons 缩略图），hash 对应 WebP，inputHash 对应送入模型的 JPEG，均为 SHA-256。三语 caption 经对照画面、原页和视觉结果精简。rating 保留直连原始输出供复核，不能直接用作正文。
- WebP 最大 1920 × 1440，模型 JPEG 长边最多 768，均按原比例、不放大、自动校正方向并去元数据。严控文件哈希、主机、下载安全上限和栅格解码。所有通过审核的可解码样本都进入相册，相同内容仅解码一次并合并署名。无有效评分时保留图片，前台不显示分数角标。
- 主题 35、技术 30、构图 20 分取直连返回整数。集合多样性 15 分基于本次人工核定的地点或主体、取景类型、光线或季节三类标签。同一标签在去重集合中的出现次数分别记为 a、b、c，采用 `round(8/√a + 4/√b + 3/√c)`。这是预览采用的具体分配方法。低于 70 分、长边不足 1024 或短边不足 480 的图片仍保留在相册中，前台不展示低分、小图标记。

## 227 运行方式

仅在 227 的现有用户下运行。安装器只支持本次检查过的纯 JSON 结构，遇到额外配置或地址变化会中止。首次运行 `python3 configure.py` 创建私有目录和时间戳备份，原子替换用户设置并创建独立校园配置。已有有效配置时直接用下面的 verify。保留既有 1.14.50 CLI 和隔离 1.19.6 二进制，校园流程独立 HOME、无工具、无自动更新或分享，单一内网 provider 和模型。将 configure.py、vision.py、links.json、harvard.json 和所需的哈希命名 JPEG 放在该私有目录中，勿拷贝凭据到仓库。

```sh
cd ~/.local/share/unirank-campus
python3 -c 'from configure import verify; verify()'
python3 vision.py pipeline
python3 vision.py review 4442c02adaa01d47c0c16436a734d945c083e2c113b6e978934eda49cdc59eb3.jpg
```

`pipeline` 按 registry 遍历院校：发现提示使用各校名称（不固定为 Harvard），从该校相对清单读取链接表，返回序号按清单 `id`（从 0 开始）匹配；仅对选中且复核许可有效、哈希与样本匹配、未评分的样本调度。普通样本直连 Qwen，标记 `hard` 的疑难样本带图走 OpenCode 复核。发现结果按学校、候选表哈希与提示哈希落入本地 `discovery.json`，相同参数第二轮不调模型；评分断点按输入哈希 + 路由 + 提示哈希复用，复核记录不会当成常规直连评分。每批最多 3 张并行，异常保存本批结果并按校汇总成功与失败。`score` 沿用同一调度并关闭发现步骤；pipeline 与 score 复用同一文件锁，227 上所有识图和复核请求仍与新闻共用 8 路租约库，路径见 docs/news-api.md。隔离测试可用 UNIRANK_POOL 指向临时 SQLite 文件。核对输出与画面后按 inputHash 回填 rating，重新生成离线文件。单次审计用 `python3 vision.py 1.19.6:input.jpg direct:input.jpg 1.19.6: direct:`，空文件名专供对照。图像 CLI 会复制为随机目录内的 input.jpg，逐次检查会话模型和附件。直连固定 220 内网地址，拒绝重定向，禁用环境代理。请求只使用现有校园配置，不修改新闻配置，也不读取新闻数据库。

## 回退

本次在 227 建立新校园运行目录，备份时间为 20261218-171052。先确认没有后续用户修改或正在运行的图像任务，之后在 227 执行以下命令。保留备份及历史记录，停用校园配置。无须重启新闻服务。

```sh
cd ~/.local/share/unirank-campus
install -m 600 backup-20261218-171052/opencode.jsonc ~/.config/opencode/opencode.jsonc
mv -n campus.json campus.json.disabled
```

代码在独立提交中，可按提交号单独 revert。预览和缓存均在已忽略的 archives/harvard 内，不影响生产构建。

## 站点相册清单导出

`registry.json` 用于采集。站点构建读取 `archives/campus-release/release-manifest.json` 授权的学校与 WebP 哈希组合，每校上限 `CAMPUS_MAX_PHOTOS` 默认 60。`manifest.mjs` 负责记录归并、三语图注/授权/尺寸/评分校验与 alt 文本；`export-site.mjs` 把校验通过的 WebP 与清单写入站点媒体目录。存储走文件系统接口，可换内存模拟对象存储做往返测试。

```sh
node scripts/campus/export-site.mjs          # 仅导出哈希校验通过的恢复图
```

清单字段：`schemaVersion/release/id/photos[]`；每条含 `hash/url/width/height/caption[zh,en,ja]/parts/total/low/small/credits`。无清单或校验失败的院校不渲染相册。监控复用 `unirank-status` 原始契约，本仓库只保留独立的 campus 快照汇总与本地验证，测试事件不写入生产状态。

## 227 受限上传

`upload.py` 配合 227 上的 `unirank-campus-sign` 签名服务入库：采集端不持有存储凭据，只取单对象短期 PUT 地址；仅 `QID/SHA-256` 且已审核许可的 WebP 放行，已存在对象复用不覆盖，上传后按 CDN 全字节 SHA-256 回读核对。接口、回执与无密钥样例见 `docs/campus-upload-api.md`，测试见 `tests/campus_upload_test.py`。

```sh
python3 scripts/campus/upload.py --qid Q13371 --catalog scripts/campus/harvard.json \
  --assets archives/harvard --token-file ~/.config/unirank-campus/sign-token --apply
```
