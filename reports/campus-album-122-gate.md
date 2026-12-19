# 事项 122 · 未过审相册撤回记录

2026-12-19 北京时间。生产 https://www.unirank.net。撤回提交 06c9efc，精确路由撤回 24dc711，均已在 main。

## 暴露与整改

|项目|整改前|整改后|
|---|---:|---:|
|有相册清单的学校|30|1（哈佛）|
|公开照片|48|16|
|其中 reviewed=false|32|0|
|未过审清单 URL 返回 JSON|29|0（全部 302）|
|未过审图片 URL 返回 image|32|0（全部 302）|

逐校：哈佛 Q13371 16→16；斯坦福 Q41506 3→0；MIT Q49108 2→0；其余 27 校各 1→0。

## 门禁与数据契约

- 发布选择 `scripts/campus/release.mjs` 的 `selectReleased` 新增 `reviewed === true`，与原有“授权清单命中、许可与署名完整、状态非 missing/suppressed”串联。未过审条目不进入清单、不复制图片、不进入构建。
- 输入仍是 `archives/campus-release/<QID>.json` 的 `items[].reviewed` 与 `release-manifest.json` 的 qid+sha256；输出仍是 `campus-album-v1`，字段未改，`reviewed` 不外泄到浏览器。
- 未过审原图仍在 `archives/campus-release`，48 张全部保留，不删源存储；公开目录只保留 16 张。
- 旧例外关闭：此前“负责人授权即发布”的路径不再绕过审核位。

## 缓存与静态副本

- 源站已无 29 份清单与 32 张图。边缘缓存仍可能命中旧清单，已对 61 个精确路径加 302 到 `/zh/university/`，覆盖 29 份清单和 32 张图，实测全部 302，未过审图片无一返回 image。
- 未过审学校不使用 CDN。哈佛 16 张保持 CDN 优先、站内同哈希兜底，CDN 与本地均为既有审核通过内容。

## 哈佛审核与缺项

- 16 张 `reviewed=true`，通过审核位。
- 16 张 `reviewer`、`reviewedAt` 均为空，`affiliationVerified` 全部缺失，48 张全部缺校属核验。校属与审核回执仍是上线前缺项，未用组线或授权替代。

## 状态对账与阻塞

- 48 条授权 = 16 已审 + 32 未审；整改后公开 16 条，与已审集合一致。
- 生产库无写入、无发布回执，未改新闻、榜单、Hero 轮播与语言切换；哈佛 Hero 图 200，英文入口存在。
- 阻塞：校属核验与 reviewer/reviewedAt 缺证；CDN 对象未删除（哈佛仍在用）。若负责人要求校属未核验也隔离，哈佛 16 张需一并下线。
