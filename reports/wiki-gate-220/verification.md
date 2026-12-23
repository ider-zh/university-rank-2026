# 220 Wikimedia 内容网关：实测、复现与回滚

（更正口径：正文仅英文与学校主语言的 Wikipedia 条目正文；Wikidata 仅 QID→sitelinks 映射。所有日志与本报告均不含凭据。）

## 一、交付物与部署

- 代码（worktree 分支 `jack/wiki-proxy-220`，未推送）：`scripts/wiki_content_gate.py`、`scripts/wiki_gate_config.example.json`、`scripts/wiki_gate_client.py`、`tests/wiki_content_gate_test.py`、`docs/wiki-content-gate-220.md`、`reports/wiki-gate-220/plan.md`。
- 220 部署：程序 `/home/ider/.local/state/wiki-gate-220/`，配置 `/home/ider/.config/wiki-gate-220/config.json`，systemd user 单元 `wiki-gate.service`（enabled，监听 `192.168.1.220:8899`）。
- 备份：部署前备份目录 `/home/ider/.local/state/wiki-gate-220-backup-20261218T111033Z/`。
- 原 mihomo 代理（127.0.0.1:7890 / 17891）、t3code nginx 及其它服务均未改动；服务配置中无任何凭据。

## 二、实测结果（均经 192.168.1.227 → 192.168.1.220:8899）

1. **两语言正文抓取**：哈佛大学英文 `en/title/Harvard University` → 200、X-Cache MISS、pageid 18426501、revid 1389574589、wikitext 162113 字符；中文 `zh/title/哈佛大学` → 200、MISS、pageid 36668、revid 95731984、wikitext 64763 字符。条目均带可追溯修订号与时间戳。
2. **缓存回放**：二次请求两语言均 `X-Cache: HIT`，content 与首次逐字一致（sha256 一致），日志耗时从 1869.9ms / 9792.7ms 降为 6.3ms / 3.1ms；stats 中 `hit` 0→2、`miss` 保持 2、按域回源计数不变。服务重启后再次请求仍为 HIT（磁盘持久缓存）。
3. **限速与退避**：
   - 突发 30 并发：18 个请求返回 429、`X-Cache: RATE`、响应头与 body 均含 `Retry-After: 1`（其余 12 个为 404 负缓存 NEG）。
   - 确定性测试（临时把 `rate_per_second` 设为 0.2、burst 1，测后已恢复 4.0/8）：第 1 次 200 MISS，第 2 次 429 RATE + `Retry-After: 2`，参考客户端按 Retry-After 睡眠 2.2s 重试 → 200 MISS。证明 429 返回与客户端退避可用。
4. **越权拒绝**：非白名单语言/目标 `/wiki/evil.example/...` 与 `/wiki/en.wikipedia.org/...` → 403 `reason: target`；通用抓取端点 `/fetch?url=...` → 404（无 SSRF 面）；从 220 本机（非 227）访问 → 403 `reason: client`。
5. **Wikidata 仅映射**：`/wikidata/sitelinks?qid=Q13371` → 200、MISS、152 个 sitelinks；`enwiki=Harvard University`、`zhwiki=哈佛大学`；响应键仅 `{qid,sitelinks,target,cache,fetched_at}`，无 labels/descriptions/claims。负缓存：不存在条目连续两次请求均为 `X-Cache: NEG`。
6. **单元测试**：220 上 12/12 通过，含 ETag→304 复用正文（REVALIDATED）、singleflight 并发 8 请求仅 1 次回源且其余记 HIT、ACL/正则/缓存往返/限速桶等。

脱敏日志样本（220 `gate.log`，无凭据）：

```json
{"ts":"2026-12-18T11:11:15+00:00","client":"192.168.1.227","path":"/wiki/en/title/Harvard%20University","status":200,"x_cache":"MISS","target":"en.wikipedia.org","ms":1869.9}
{"ts":"2026-12-18T11:11:35+00:00","client":"192.168.1.227","path":"/wiki/en/title/Harvard%20University","status":200,"x_cache":"HIT","target":"en.wikipedia.org","ms":6.3}
{"ts":"2026-12-18T11:14:47+00:00","client":"192.168.1.227","path":"/wiki/en/title/UnivRankRateTestSecond","status":429,"x_cache":"RATE","target":"en.wikipedia.org","ms":1.0}
```

## 三、复现步骤

前置：227 可 SSH；参考客户端在 227 的 `/tmp/wiki_gate_client.py`（worktree 源 `scripts/wiki_gate_client.py`）。

```sh
# 在 227 上
scp <worktree>/scripts/wiki_gate_client.py 227:/tmp/wiki_gate_client.py
python3 /tmp/wiki_gate_client.py --path /health
python3 /tmp/wiki_gate_client.py --lang en --title "Harvard University" --out /tmp/h-en.json
python3 /tmp/wiki_gate_client.py --lang zh --title "哈佛大学" --out /tmp/h-zh.json
python3 /tmp/wiki_gate_client.py --lang en --title "Harvard University" --out /tmp/h-en2.json   # X-Cache: HIT
python3 /tmp/wiki_gate_client.py --path /stats
python3 /tmp/wiki_gate_client.py --qid Q13371                                                  # 仅 sitelinks
python3 /tmp/wiki_gate_client.py --path "/wiki/evil.example/title/X"                            # 403
```

单元测试（220）：

```sh
cd /tmp/wiki-gate-stage && python3 -m unittest discover -s tests -p "wiki_content_gate_test.py" -v
```

## 四、回滚步骤

```sh
# 在 220
systemctl --user stop --now wiki-gate.service
systemctl --user disable wiki-gate.service
rm -rf /home/ider/.local/state/wiki-gate-220 /home/ider/.config/wiki-gate-220 \
       /home/ider/.config/systemd/user/wiki-gate.service
systemctl --user daemon-reload
# 如需恢复部署前状态：从 /home/ider/.local/state/wiki-gate-220-backup-20261218T111033Z/ 拷回 state/ 与 config/
```

worktree 侧回退：`git revert <本任务提交>`（分支 `jack/wiki-proxy-220`，不推送）。mihomo 与其它服务无需回滚。

## 五、限制与未验证项（如实说明）

- 当前经本地代理的 MediaWiki **action API 不返回 ETag/Last-Modified**，因此线上该路径按普通刷新处理；条件刷新（304 复用正文）能力通过 mock 上游单测验证，未在线上真实 304 场景验证。
- 突发并发还会触发 Wikimedia 自身 429（其 Retry-After 较长，曾使客户端 20s 超时）；生产默认按域 4 r/s、burst 8 限速，227 侧应尊重 Retry-After 并设置超时/最大退避。
- 227 侧程序未由本任务改动；测试使用参考客户端在 227 主机 `/tmp` 下完成，tom 仍需把接口接入其抽取程序。
- worker 侧 `orca bot item comment 100` 返回「Only a bot writes items」，方案与结果已按要求写入 `reports/` 并通过进展消息回传，请协调者补到事项 100。
- 未改榜单、未公开发布、未动 main、未推送；未解密 HTTPS 隧道。
