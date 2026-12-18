# Harvard offline gallery

本目录仅供开发预览。独立 HTML 使用站点的屋顶书本标记、纸色背景、深蓝文字和红色强调线。它不进入 Astro 路由或 public。授权记录集中在相册的「图片来源与授权」。每张衍生图沿用列出的单图许可。模板仅接收审核后的三语图注、分项、标记、图片字节和署名，模型原始回答与运维记录只保留在内部。

## 在仓库根目录复现

使用 Node 24、项目已有的 sharp、Python 3.14、Pillow 12.1.1 及 requests。已有缓存时可离线运行。首次下载只访问审核通过的 Commons 链接。上游字节或编码器输出改变时校验会中止，应核图及重新固定哈希后再更新。

```sh
python scripts/campus/prepare.py
node scripts/campus/album.mjs
node --test tests/campus-album.test.mjs
python -m http.server 4387 --bind 127.0.0.1 --directory archives/harvard/preview
```

访问 [本地哈佛相册](http://127.0.0.1:4387/Harvard.html)，或直接打开 `archives/harvard/preview/Harvard.html`。浏览图片、切换语言、分项及授权记录均可离线使用。原作和许可的外链仅在点击时访问。完整分项与哈希写入同级预览目录之外的 `archives/harvard/scores.json`。关闭本机 http.server 即停止预览。

## 数据流程

- `links.json` 为从 Commons 的 [Campus of Harvard University](https://commons.wikimedia.org/wiki/Category:Campus_of_Harvard_University)、[Harvard Yard](https://commons.wikimedia.org/wiki/Category:Harvard_Yard)、[Widener Library](https://commons.wikimedia.org/wiki/Category:Widener_Library)、[Memorial Hall](https://commons.wikimedia.org/wiki/Category:Memorial_Hall,_Harvard_University)、[Harvard Stadium](https://commons.wikimedia.org/wiki/Category:Harvard_Stadium) 通过 categorymembers 查询整理出的 30 个文件名。仅链接发现阶段提供学校和文件名。OpenCode 从链接中挑选跨场景样本，模型返回的序号必须回指原表。
- `harvard.json` 是已逐图核对的内部清单。写入前使用 imageinfo 的 extmetadata 核对作者、授权条款、原页与类别。id 是候选序号，originalHash 对应实际下载文件（可能是 Commons 缩略图），hash 对应 WebP，inputHash 对应送入模型的 JPEG，均为 SHA-256。三语 caption 经对照画面、原页和视觉结果精简。rating 保留直连原始输出供复核，不能直接用作正文。
- WebP 最大 1920 × 1440，模型 JPEG 长边最多 768，均按原比例、不放大、自动校正方向并去元数据。严控文件哈希、主机、下载安全上限和栅格解码。所有通过审核的可解码样本都进入相册，相同内容仅解码一次并合并署名。无有效评分时保留图片并标待评。
- 主题 35、技术 30、构图 20 分取直连返回整数。集合多样性 15 分基于本次人工核定的地点或主体、取景类型、光线或季节三类标签。同一标签在去重集合中的出现次数分别记为 a、b、c，采用 `round(8/√a + 4/√b + 3/√c)`。这是预览采用的具体分配方法。低于 70 分、长边不足 1024 或短边不足 480 为开发界面提示阈值，均不参与筛除。

## 227 运行方式

仅在 227 的现有用户下运行。安装器只支持本次检查过的纯 JSON 结构，遇到额外配置或地址变化会中止。首次运行 `python3 configure.py` 创建私有目录和时间戳备份，原子替换用户设置并创建独立校园配置。已有有效配置时直接用下面的 verify。保留既有 1.14.50 CLI 和隔离 1.19.6 二进制，校园流程独立 HOME、无工具、无自动更新或分享，单一内网 provider 和模型。将 configure.py、vision.py、links.json、harvard.json 和所需的哈希命名 JPEG 放在该私有目录中，勿拷贝凭据到仓库。

```sh
cd ~/.local/share/unirank-campus
python3 -c 'from configure import verify; verify()'
python3 vision.py discover
python3 vision.py score
python3 vision.py review 4442c02adaa01d47c0c16436a734d945c083e2c113b6e978934eda49cdc59eb3.jpg
```

score 仅补充审核清单中缺失的分项，按图片和提示哈希复用 ratings.jsonl 的成功记录，每批最多 3 张并行，异常时保存本批结果并暂停后续批次。使用文件锁避免重复运行同一目录的评分。227 上所有识图和复核请求均与新闻共用 8 路租约库，路径见 docs/news-api.md。隔离测试可用 UNIRANK_POOL 指向临时 SQLite 文件。核对输出与画面后按 inputHash 回填 rating，重新生成离线文件。单次审计用 `python3 vision.py 1.19.6:input.jpg direct:input.jpg 1.19.6: direct:`，空文件名专供对照。图像 CLI 会复制为随机目录内的 input.jpg，逐次检查会话模型和附件。直连固定 220 内网地址，拒绝重定向，禁用环境代理。请求只使用现有校园配置，不修改新闻配置，也不读取新闻数据库。

## 回退

本次在 227 建立新校园运行目录，备份时间为 20261218-171052。先确认没有后续用户修改或正在运行的图像任务，之后在 227 执行以下命令。保留备份及历史记录，停用校园配置。无须重启新闻服务。

```sh
cd ~/.local/share/unirank-campus
install -m 600 backup-20261218-171052/opencode.jsonc ~/.config/opencode/opencode.jsonc
mv -n campus.json campus.json.disabled
```

代码在独立提交中，可按提交号单独 revert。预览和缓存均在已忽略的 archives/harvard 内，不影响生产构建。
