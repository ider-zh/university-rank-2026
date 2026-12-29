# 220 Wikimedia 内容网关（仅供 227）

## 定位

从仓库根执行 `python -B -m backend.pipelines.wiki.wiki_content_gate` 前，将 `UNIRANK_DATA_ROOT` 设为可写的绝对数据目录。默认缓存与日志分别为该目录下的 `wiki-gate/cache` 和 `wiki-gate/gate.log`。使用相对配置时同样需要这个数据根。若 `cache_dir` 与 `log_file` 均显式设为绝对路径，可独立运行。

220 上新增的**受限内容网关**，不是通用/公网代理。227 经 LAN HTTP 向它请求 Wikipedia 条目正文；220 自身经既有本地 mihomo（`127.0.0.1:7890`）抓取 Wikimedia，正文级缓存与限速都在 220 完成。**不解密任何客户端 HTTPS 隧道**；原代理服务与配置未改动。

## 接口

- 基址：`http://192.168.1.220:8899`
- 访问控制：仅源 IP `192.168.1.227`；其他来源 403 `{"error":"forbidden","reason":"client"}`
- 允许目标：`<lang>.wikipedia.org` 的 MediaWiki API 正文；`www.wikidata.org` 的 `wbgetentities&props=sitelinks`（仅 QID→sitelinks）。其它目标 403。无任意 URL 参数，无 SSRF 面。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/health` | 存活与健康状态 |
| GET | `/stats` | 命中/未命中/负缓存/429/回源/按域计数与 uptime |
| GET | `/wiki/<lang>/title/<title>?revision=<revid>` | 条目 wikitext（按标题，修订可选） |
| GET | `/wiki/<lang>/pageid/<pageid>?revision=<revid>` | 条目 wikitext（按页 ID） |
| GET | `/wikidata/sitelinks?qid=Q...` | 仅返回 `{qid, sitelinks:{site:title}}` |

正文响应示例（HTTP 200）：

```json
{
  "lang": "en",
  "title": "Harvard University",
  "pageid": 12345,
  "revid": 987654321,
  "timestamp": "2026-01-01T00:00:00Z",
  "content": "...wikitext...",
  "content_format": "wikitext",
  "target": "en.wikipedia.org",
  "cache": "HIT",
  "fetched_at": "2026-12-18T11:00:00+00:00"
}
```

响应头：`X-Cache: HIT|MISS|REVALIDATED|NEG|STALE|RATE`（`NEG`=负缓存 404；`STALE`=回源失败/限流时回退旧正文）。429 时带 `Retry-After: <秒>`，body 为 `{"error":"rate_limited","retry_after":<秒>}`。所有响应 `Cache-Control: no-store`（由网关自身管理缓存）。

## 客户端约定（227 / tom）

- 必须带明确 UA；网关对外请求统一使用配置中的 UA，227 侧无需自带凭据。
- 遇到 429：读取 `Retry-After` 睡眠后重试，并做指数退避 + 抖动；参考实现 `backend/pipelines/wiki/wiki_gate_client.py`。
- 正文为 wikitext；需要 HTML 可后续加 `/wiki/<lang>/parse/...`（当前版本仅 wikitext 与 sitelinks）。
- Wikidata 接口只用于 QID→sitelinks 映射，**不要**把其返回当正文或模型抽取输入。

## 限速与缓存参数（220 侧默认，可配）

- 按域令牌桶：4 r/s，burst 8（配置 `rate_per_second` / `rate_burst`）。
- 正文硬 TTL 7 天；软过期 3600s 后带 `If-None-Match`/`If-Modified-Since` 条件刷新，304 复用正文；404 负缓存 600s。实测当前经本地代理的 MediaWiki action API 不返回 ETag/Last-Modified，因此该路径按无验证头的普通刷新处理；条件刷新能力用 mock 上游单测验证（`backend/pipelines/wiki/tests/test_content_gate.py::RefreshTest`）。
- singleflight 合并同 key 并发（单测验证只回源一次，其余合并请求记 HIT）；上游 429 尊重 `Retry-After` 并指数退避（最多 3 次）。
- UA：`UnivRankWikiGate/1.0 (university-rank-2026; LAN-only; contact: internal)`。

## 部署与回滚

- 从仓库根运行 `python -B -m backend.pipelines.wiki.wiki_content_gate`。配置示例见 `backend/pipelines/wiki/wiki_gate_config.example.json`，访问客户端为 `backend/pipelines/wiki/wiki_gate_client.py`。
- 220 部署目录：`/home/ider/.local/state/wiki-gate-220/`（待部署确认后补准确路径），配置 `/home/ider/.config/wiki-gate-220/config.json`，systemd user 单元 `wiki-gate.service`。
- 回滚：`systemctl --user stop --now wiki-gate.service && systemctl --user disable wiki-gate.service`，删除部署目录与配置（部署前备份可恢复）；worktree 回退提交。mihomo 与其它服务无需改动。

## 安全

无凭据进入代码/日志/消息/事项/报告；上游本地代理无认证；不解密 HTTPS；不开放公网或通用代理；仅 227 + Wikimedia 必需目标。
