# 事项 122 · 未过审相册撤回记录

2026-12-19 北京时间。生产 https://www.unirank.net。撤回提交 06c9efc、精确路由撤回 24dc711、四要素门禁与哈佛撤回 501f7a6，均已在 main。

## 暴露与整改

|项目|整改前|整改后|
|---|---:|---:|
|有相册清单的学校|30|0|
|站内公开照片|48|0|
|其中 reviewed=false|32|0|
|未过审清单 URL 返回 JSON|30|0（全部 302）|
|未过审图片 URL 返回 image|48|0（全部 302）|
|哈佛 CDN 直链匿名可取图|16|16（仍 200，缺存储侧删除权限）|

逐校：哈佛 Q13371 16→0；斯坦福 Q41506 3→0；MIT Q49108 2→0；其余 27 校各 1→0。

## 门禁与数据契约

- 发布选择 `scripts/campus/release.mjs` 的 `selectReleased` 由单一的 `reviewed === true` 收紧为四要素同时成立：`reviewed === true`、非空 `reviewer`、非空 `reviewedAt`、`affiliationVerified === true`；再串联原有“授权清单命中、许可与署名完整、状态非 missing/suppressed”。未签署条目不进入清单、不复制图片、不进入构建。
- 输入仍是 `archives/campus-release/<QID>.json` 的 `items[].reviewed` 与 `release-manifest.json` 的 qid+sha256；输出仍是 `campus-album-v1`，字段未改，`reviewed` 不外泄到浏览器。
- 未过审原图仍在 `archives/campus-release`，48 张全部保留，不删源存储；公开目录为 0 张，撤下的 16 张哈佛图转入 `archives/campus-retired` 留证。
- 旧例外关闭：此前“负责人授权即发布”的路径不再绕过审核位。

## 缓存与静态副本

- 源站已无 30 份清单与 48 张图。边缘缓存仍可能命中旧清单，已对 78 个精确路径加 302 到 `/zh/university/`，覆盖 30 份清单和 48 张图，实测全部 302。
- 所有相册图片不再由站点引用，站内副本已移出公开目录。但哈佛 16 张的 CDN 对象仍可匿名直取：2026-12-19 逐个 GET 均返回 200、`image/webp`，尝试 DELETE 返回 403；当前无 SeaweedFS/S3 写权限，无法在存储侧删除或撤权。这是本次整改剩余的公开副本缺口，需存储管理员按 sha256 清单删除 `unirank-campus/Q13371/` 下 16 个对象，或将其桶策略改为私有。待删对象见 `reports/campus-cdn-retained.csv`。
- 2026-12-19 事项 121 独立验收结论：48/48 的 `reviewer`、`reviewedAt`、`affiliationVerified` 全缺，回执只证明内容一致，不替代审核签署；哈佛 16 张一并按待核处理，追加 17 条精确 302（1 份清单 + 16 张图），公开照片由 48 降为 0。
- 2026-12-19 事项 129 网页证据与事项 130 实图复核：129 对 48/48 补 Commons 原作页、许可署名与校属公开证据；130 实看 44 张并继承 4 张重点图，视觉通过 47、图文冲突 0、证据不足 1（Q13371 的 29f56e0aa44e，自行车特写无可见校属标识）。两轮均为 `w129_*` / `vis_*` 新字段，未覆盖或代签历史 `reviewer`、`reviewedAt`、`affiliationVerified`，48/48 仍无人工签署，不构成发布授权。

## 哈佛审核与缺项

- 16 张 `reviewed=true`，但 `reviewer`、`reviewedAt` 均为空，`affiliationVerified` 全部缺失；独立验收未给任何一张签署。
- 校属与审核回执仍是上线前缺项，未用回执、授权或组线替代；在补齐可核验的 reviewer、reviewedAt、校属证据前，哈佛 16 张与其余 32 张同样不发布。

## 状态对账与阻塞

- 48 条授权 = 0 条已签署 + 48 条待核；整改后公开 0 条。
- 生产库无写入、无发布回执，未改新闻、榜单、Hero 轮播与语言切换。
- 阻塞：缺实际 reviewer、reviewedAt、校属证据；哈佛 16 个 CDN 对象需存储侧删除或改私有；Q13371 的 29f56e0aa44e 视觉校属证据不足。事项 121/129/130 的产物已按 `file:` 关联确认，不再是链接缺口。补齐并由负责人确认前，继续隔离，不补签、不发布。
