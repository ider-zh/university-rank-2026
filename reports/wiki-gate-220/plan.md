# 220 → 227 Wikimedia 内网入口：只读核查与更新方案

（负责人更正口径：正文只取英文与学校主语言的 Wikipedia 条目正文；Wikidata 仅做 QID→sitelinks 映射，不作正文/抽取输入。本方案按此口径。）

## 1. 220 现有代理只读核查（本机实测，不以记忆端口为准）

- 本机身份：SSH 到 `192.168.1.220` 实测主机名 `lambdax220`；本机（worker）在 `192.168.1.230`。到 227 (`192.168.1.227`) ICMP 可达。
- 出境代理：两个 mihomo（Clash.Meta）实例。
  - 主实例 PID 38517：`mihomo -d /home/ider/.config/mihomo`，`mixed-port: 7890`，`bind-address: 127.0.0.1`，`allow-lan: false`，`mode: rule`，`external-controller: 127.0.0.1:9090`。配置 `/home/ider/.config/mihomo/config.yaml`（内含上游线路与凭据，**凭据值不记录在任何文档/消息**）。这就是「Codex 经 220 代理启动」所指的本地混合端口（HTTP CONNECT + SOCKS5 同端口）。
  - 次实例 PID 971162：配置 `/home/ider/workspace/k8s_lab/.state/image-proxy.yaml`，`mixed-port: 17891`，仅回环。
- 缓存/限流现状：mihomo 仅有 `cache.db` 等自身 DNS/连接缓存，**没有 Wikipedia 正文级缓存、条件刷新、按域限速、命中统计**。两个实例都只绑 127.0.0.1，`allow-lan: false`，**未对 LAN 开放，也没有任何 227 专用入口**。
- 其它监听（与本次无关，不动）：`t3code-public-proxy` nginx 127.0.0.1:13774 → 本地 3773（是 Codex 服务的反向代理，不是出境正向代理）；nginx 4219/4220；uvicorn 8127；node 4173/5173 等。
- 连通性实测：从 220 直连 Wikipedia 握手超时；经 `127.0.0.1:7890` 并带明确 UA 时 `https://en.wikipedia.org/wiki/Harvard_University` 返回 200；不带 UA 被 Wikimedia 以 403 拒绝。结论：**220 可经既有本地代理抓取 Wikipedia 正文，必须带明确 UA**。
- 防火墙：220 上 ufw inactive；端口 8899/8890/8891/8892 实测空闲；Python 3.14、systemd --user 可用。

## 2. 已有逻辑核查（只读，复用而非重造）

- 229 `UniDataPipeline`：
  - `/home/ider/workspace/UniDataPipeline/rm_ranking_pipeline/flows/collection/wikipedia_collection_flow.py`：用 `get_all_university_qids()` + `get_wikidata_university(qid).title_en_wikipedia` 得到 univ 名单与英文标题，再并发处理。可复用：univ 名单、QID→英文标题定位。
  - `/home/ider/workspace/UniDataPipeline/src/unidata_pipeline/pipelines/sources/wikipedia_pipeline.py`：`WikipediaService(DatalakeCacheABC)` 用 `@auto_cache` 做持久缓存；流程为 title→page_id→html/page_info/stats。可复用思路：条目定位与持久缓存分层；**不复用其 Wikidata 文本抽取**。
  - `/home/ider/workspace/UniDataPipeline/src/unidata_pipeline/rm_components/client/mediawiki_client.py`：直连既有 `MediaWikiCacheGateAPI`（`http://192.168.50.2:8000`），端点 `/wikipedia/en/query/by-title`、`/parse/by-title`、`/html/by-title`、`/wikidata/query/by-qid` 等，参数 `title/qid + cache_ttl`。可复用：API 契约（lang/title/qid + cache_ttl）与「gate 缓存层」架构。
  - `/home/ider/workspace/MediaWikiCacheGateAPI`：源码仓库仅空壳（README/.gitignore/LICENSE，Initial commit）；实际服务在 `192.168.50.2:8000`，从 220 与 229 现均不可达（路由/防火墙）。**没有可直接部署的代码，但其端点契约值得对齐**。
  - `/home/ider/workspace/UniDataPipeline/dist/llm_extract_wiki_20251201.parquet`：已产出的 wiki 抽取数据，说明正文抽取在 227/229 侧已有承载，220 只做「正文 + 缓存 + 限速」供给。
- 本仓库（university-rank-2026-orca-base）静态站点与 `scripts/` 无 Wikipedia 抓取/代理代码；不重复造榜单逻辑。
- 差异与更新方案：229 的 gate 不可达且无源码，不能作为 227 的入口；新建一个 220 侧、仅服务 227 的小型内容网关，复用既有 mihomo(7890) 作为出境，复用 229 的端点契约风格与 univ/QID 定位口径，但不碰 227 程序、229 数据库与榜单。

## 3. 设计决策（更正口径）

CONNECT 隧道对代理不可见正文，禁止解密 HTTPS。因此**不做通用 CONNECT/SOCKS 开放代理**，而是在 220 上做「受限内容网关」：220 自己作为 HTTPS 客户端经既有 mihomo(7890) 抓取 Wikipedia 正文，把正文通过 LAN HTTP 返回给 227。这样既满足「227 经 220 拉正文」，又能在 220 侧做正文级缓存/限速，且不解密任何客户端隧道、不开放通用代理。

- 入口：`http://192.168.1.220:8899`，仅绑定 LAN 地址，源 IP 白名单仅 `192.168.1.227`（应用内 ACL；ufw 当前 inactive 不额外改 firewall）。
- 允许目标（严格白名单，构造在服务端，客户端不能指定任意 host）：
  - `^[a-z-]+\.wikipedia\.org$` 的 Wikipedia 条目正文（MediaWiki API `action=query&prop=revisions&rvslots=main` 取 wikitext，或 `action=parse`，支持 pageid/revision）。
  - Wikidata 仅 `www.wikidata.org` 的 `wbgetentities&props=sitelinks`（QID→sitelinks 映射），**不返回任何实体描述文本**。
  - 其它目标一律 403；不接受任意 URL 参数（无 SSRF 面）。
- 接口（对齐 229 gate 风格，但正文只给 Wikipedia）：
  - `GET /health`、`GET /stats`
  - `GET /wiki/<lang>/title/<title>?revision=<revid>` → `{lang,title,pageid,revid,timestamp,content,content_format:"wikitext",target,cache,fetched_at}`，含 `X-Cache: HIT|MISS|STALE|NEG`。
  - `GET /wiki/<lang>/pageid/<id>?revision=<revid>` → 同上。
  - `GET /wikidata/sitelinks?qid=Q...` → `{qid,sitelinks:{...}}`（仅映射，非正文）。
  - 429 → `Retry-After: <n>` + `{error:"rate_limited",retry_after:n}`；403 → `{error:"forbidden",reason:"client|target"}`。
- 能力：持久缓存（磁盘 JSON，key=SHA256(规范化请求)，正文 TTL 可配、404 负缓存短 TTL）、条件刷新（ETag/Last-Modified，软过期 `If-None-Match`/`If-Modified-Since`，304 复用正文）、singleflight 并发合并、按域令牌桶限速（默认 4 r/s burst 8，可配）、明确 UA、上游 429 尊重 Retry-After + 指数退避抖动、命中/未命中/负缓存/429/回源计数。
- 安全：不改 mihomo 配置、保留原服务；新服务配置独立；凭据仍只在 mihomo 原配置，网关侧无凭据、不记日志、不进消息/事项/报告/提交/文件名；不解密 HTTPS；无公网暴露。

## 4. 实施与验证计划

1. 代码落在 worktree 分支 `jack/wiki-proxy-220`（`scripts/wiki_content_gate.py` + 配置样例 + 测试 + 文档）；部署到 220 受控目录 `/home/ider/.local/state/wiki-gate-220/`，配置 `/home/ider/.config/wiki-gate-220/config.json`，systemd --user 托管；部署前备份相关路径。
2. 实测：227 侧用 Python 经 `192.168.1.220:8899` 拉英文 + 中文（同校两种语言）Wikipedia 正文；二次请求比对 `X-Cache` 为 HIT 且无回源日志；压测触发 429 并核对 `Retry-After`；请求非白名单目标/非 227 源验证 403。日志脱敏留证。
3. 交接：Orca 消息给 tom 接口与本机测试方法；请求层退避/缓存由 tom 在 227 负责（若需要）；事项 100 评论记录方案/结果；worker 报告含复现与回滚。
4. 回滚：`systemctl --user stop/disable wiki-gate` + 删除部署目录与配置（备份可恢复）；worktree 回退提交；原 mihomo 与其它服务未改动，无需回滚。

## 5. 边界

不改榜单、不公开发布、不动 main、不推送；不解密 HTTPS；禁止通用/公网代理；凭据不出现在任何消息/事项/报告/日志/提交/文件名。未验证项不声称完成。
