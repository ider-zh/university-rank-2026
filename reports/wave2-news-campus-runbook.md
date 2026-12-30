# Wave 2 · News 与 Campus 割接手册

2026-12-31 北京时间。执行人 Ava。当前只完成 229 热预同步、挂载、代码与隔离验收。227 的生产写入者继续运行。下文的割接和回滚命令仅供窗口内执行。

## 放行条件

1. **先解决 227 News API 旧连接。** 容器目录挂载只读，进程为 1000:1000。实际挂载发行版 `d8e1f3cf…` 的 `backend/api/news/server.mjs` 启动时调用一次 `openStore`，`store.mjs` 持有一个 `DatabaseSync` 到进程退出。rename 后，新连接能看见新文件，已有连接仍在旧 inode。Ava 需先安排 API 在文件更换时重新打开只读连接，在隔离实例连续替换两次并对同一学校请求验证均读到新值，同时验证无 503。单次重启只解决当次替换。API 改造不在本分支范围内。
2. **复核 Ava 部署的隧道。** 229 的 unirank-wiki-proxy-tunnel.service 已启用且运行中。代理经 127.0.0.1:17890 从 227 转发，WikiGate 用 127.0.0.1:18899。保留 229 自己的 ~/.config/unirank/wiki-proxy.env 和备份，严禁从 227 覆盖。保留 Wiki 的 96-egress-tunnel.conf 及两个 wiki-*-229 release。HTTPS_PROXY、WIKI_HTTPS_PROXY 均已指向本地代理，NO_PROXY 和 no_proxy 含 192.168.0.0/16。内网模型网关 192.168.1.220:13499 TCP 握手成功。实测隧道 CONNECT 200，Google News 地区版 RSS 和 Commons API 均为 HTTP 200。GDELT 返回 HTTP 429，按来源限流策略退避，窗口内复核配额和上游可用性。
3. 确认两端时钟、名册、账本和程序版本一致。窗口前核对状态采集和聚合程序，割接期间冻结人工审核、发布入库和名册变更。若需要合并新的模型账目，先由 Ava 完成分域对账。不要用 227 的整份索引覆盖 229 正在更新的 Wiki 索引。

在 229 运行以下复测，只输出站点、返回码和 HTTP 状态。

```bash
systemctl --user is-active unirank-wiki-proxy-tunnel.service
python3 -B - <<'PY'
from pathlib import Path
import shlex, socket, subprocess
from urllib.parse import urlsplit
with socket.create_connection(('192.168.1.220',13499),timeout=5):
    print('gateway TCP ok')
env = {}
for line in (Path.home()/'.config/unirank/wiki-proxy.env').read_text().splitlines():
    name, _, raw = line.partition('=')
    if name in ('HTTPS_PROXY','WIKI_HTTPS_PROXY','NO_PROXY','no_proxy'):
        env[name], = shlex.split(raw, comments=True)
for key in ('NO_PROXY','no_proxy'):
    assert '192.168.0.0/16' in env[key].split(',')
for name in ('HTTPS_PROXY','WIKI_HTTPS_PROXY'):
    value = env[name]
    proxy = urlsplit(value)
    assert (proxy.scheme,proxy.hostname,proxy.port) == ('http','127.0.0.1',17890)
    sites = ['https://commons.wikimedia.org/w/api.php?action=query&format=json&meta=siteinfo'] if name.startswith('WIKI') else [
        'https://news.google.com/rss/search?q=Harvard%20University%20when%3A30d&hl=en-US&gl=US&ceid=US%3Aen',
        'https://api.gdeltproject.org/api/v2/doc/doc?query=Harvard&mode=artlist&format=json']
    for url in sites:
        r = subprocess.run(['curl','-qs','--max-time','40','--connect-timeout','6',
            '-o','/dev/null','-w','%{http_code} CONNECT=%{http_connect}',url],
            env={'HTTPS_PROXY':value,'NO_PROXY':env['NO_PROXY'],'PATH':'/usr/bin:/bin'},capture_output=True)
        print(url,r.returncode,r.stdout.decode())
PY
curl -qsI --noproxy '*' --max-time 15 -o /dev/null -w '%{http_code}\n' https://news.mit.edu/rss/feed
```

## 热同步与读写边界

229 的 `/data/unirank/state/` 为真目录。下表为 `du -sb`，含先前已有的内容。所有链接目标均为持久 bind。修改前备份至 `/data/unirank/config/fstab.bak-wave2`，仅追加五项。逐项 `sudo -n mount` 并核对同一 inode。`sudo -n findmnt --verify` 返回 0，零解析错误、零错误，原先的 `/mnt/nvme0/swapfile` 警告仍在。Wiki 挂载、运行目录及桥接 unit 保持原样。

| state 子目录 | 229 挂载点 | 字节 |
| --- | --- | ---: |
| news-data | ~/project/unirank-news/backend/news/data | 676776866 |
| news-host | ~/.local/share/unirank-news-host | 133039714 |
| unirank-oc | ~/.local/share/unirank-oc | 271288851 |
| news-aggregate | ~/.local/share/unirank-news-aggregate | 250620842 |
| unirank-campus | ~/.local/share/unirank-campus | 7202218630 |

- 229 通过严格主机密钥检查直拉 227。News 名册和前版名册已同步。227 用 `mode=ro` 打开源库，在私有临时目录执行 SQLite backup 并将副本切到 DELETE 日志模式，传至 229 后逐库 quick_check 为 ok。news、discovery、inference、pilot 的字节数依次为 7348224、666443776、12288、241725440，权限 0600。临时目录已清理。
- host 仅取 bin、runtime、check.py、snapshot.py、yaml、installed.sha256。locks 和 tmp 为 0700，预检会创建两个空锁文件。runtime 中软链接为 0。Node v24.24.0 和 opencode 2.6.7 的 SHA-256 均通过 check.py。newapi.json、campus.json 和 ~/.config/unirank/wiki-proxy.env 为 ider 所有、0600，代理目录 0700。
- 聚合目录排除备份、开关、临时锁和 pid。名册链接已解析，两端 published.json 摘要一致。229 系统 Python 3.10 不提供 hashlib.file_digest，check.py 使用 agent-250/venv 的 3.14.2。复制的 gnews-venv 原指向 /usr/bin/python3，229 已将其中 bin/python3 指向本机 uv 的 3.14.2 基础解释器。`gnews-venv/bin/python -IB scripts/news-aggregate/gnews_adapter.py` 用无条目的离线 RSS 返回 0 和 0.8.6。后续重同步须保留该解释器链接。
- 229 之前已有 Campus 树。合并顶层 JSON、JSONL 和 discovery-20261221-blind 下除 stream、rollback、锁以外的内容。stage 占 6883423985 字节，双向 dry-run 覆盖 46003 个普通文件，传输 0。原有 stream 和 rollback 留在原位，永远不回写。release 下 ranking.json 可读，排名与 baseline 摘要匹配 stage/coverage.json。旧 release/scripts/campus 链接指向 229 未安装的 ~/project/unirank-campus/scripts/campus，当前固定版从自身 backend 包加载 cycle 和 worker，读取 release/public/data 下的排名，未使用旧脚本链接。
- collector 的 refresh.mjs 经 collect.mjs 调 network.mjs。229 用 Node v24.24.0 加载原版 downloader，以内存缓存替身逐个请求 sources 的 33 个首选 feed 或列表。31 个直连成功，伯克利两次超时，多伦多返回 403。原版 node:https 指定 agent: false，给 Node 传 --use-env-proxy 和不可达的测试代理仍可直连 MIT。单独添加环境变量无法改变此路径。
- 229 专用副本仅对 https://news.berkeley.edu/feed/ 和 https://www.utoronto.ca/news 两个精确 URL 通过 curl 走隧道，禁止自动重定向，保留 8 秒、3 MiB 和正文检查。其余来源及动态发现保留原有直连、IPv4 校验、robots 与请求预算。在隔离副本用原解析器读取伯克利 10 条、多伦多 21 条、MIT 50 条。这是单轮入口测试，未遍历动态发现的全部页面。translator 经 harness 使用 news 锁、共享槽位和账本。Campus 的 commons_proxy() 从文件直接读取 WIKI_HTTPS_PROXY，设置 CAMPUS_PROXY_HOST=127.0.0.1 后验证通过。
- 原 pilot.mjs 只接受 220 的地址。pilot-229.mjs 将主机及端口校验固定为本地隧道，并向 curl 传递 NO_PROXY。其余行为保留，以只读连接读取 LIVE_NEWS_DB 和 discovery 缓存，按 rolling 模式搜索 Google News RSS 与 GDELT，写入 state/pilot.sqlite。它不写 PG。227 的 aggregate-status 每 30 秒读 pilot 的 dispatcher、队列、任务和候选记录，写 state/sources.json 和状态 events.db，按业务 ID 去重。它只看本机 pilot.lock，迁移后内部 sources.json.running 不能表示远端运行状态。公开快照用 229 的服务状态与 dispatcher.busy 校正 active，collections 从镜像 pilot 和已发布 news 读取。
- Campus cycle 在 stage 中维护队列、批次、已验收结果、图片及游标。gallery.jsonl 的写入者是独立的 collection/vision.py 的 persist_jsonl，cycle 不运行它。顶层 JSONL 无需回传。227 campus-stream 继续读取 stage 并发布到 PG/S3 和 stream/public，网关、API 均留在 227。

## 预检与验收记录

229 以 ider 运行。下列六条各自返回 0。两个固定 release 下还单独校验了 SOURCE、名册、stage、release 和 endpoint("HARNESS")，均返回 0。

```bash
a=$HOME/.local/share/unirank/agent-250
p=$a/venv/bin/python
h=$HOME/.local/share/unirank-news-host
(cd "$a/releases/wiki-global-229" && "$p" -B -m infra.harness.service check news)
(cd "$a/releases/wiki-global-229" && "$p" -B -m infra.harness.service check campus)
(cd "$a/news" && "$p" -B -m infra.harness.service check news)
(cd "$a/campus" && "$p" -B -m infra.harness.service check campus)
"$p" -B "$h/check.py" translator
"$p" -B "$h/check.py" collector
```

- `$a/news` 指向 releases/b5cfedbc，`$a/campus` 指向 releases/df8cb8f9。各自 WorkingDirectory 加载该版 infra.harness.service，ExecStart 为 `$p -B -u -m infra.harness.service run news` 和 `$p -B -u -m infra.harness.service run campus`。live 校验 HOME/domain 和 SOURCE 相等，chdir 到该 release 后执行 translate.mjs 或 cycle --limit 31。wiki-global-229 仅用于对照 check。
- 229 隔离目录 `/data/unirank/code/wave2-news-campus`，STATUS_ENABLED=0，PYTHONPATH 为当前目录与 /data/unirank/code/integration-src。基线 27 项通过。`.venv/bin/python -m pytest -q migration_tools_test.py news_campus_wave2_test.py` 返回 0，共 57 项。模板目录执行 `systemd-analyze --user verify ./unirank-news-* ./unirank-campus-*` 返回 0。工作树 `npm run contracts:check`、`node --test tests/status-contract.test.mjs tests/status-campus-contract.test.mjs`、`python -B -m unittest discover -s tests -p "status*_test.py"` 通过 5 份契约、8 项 Node 和 77 项 Python 测试。
- 227 使用 /tmp/w2news.XXXXXXXX 的 collector 副本，STATE、events.db、history.db、两个 public 输出与收件箱全部隔离，禁用线上硬编码的 alumni 上报子进程。加载 ~/.config/unirank-status/catalog 和 NEWS_AGGREGATE_PUBLICATION_DB。分别在无 News 文件、229 实际采样经 `--receive-news --inbox "$tmp/news-229.json" --apply` 写入后，运行 `python3 -B -m infra.unirank_migration.status_bridge --collector "$tmp/collector" --inbox "$tmp/wiki-229.json" --target-public "$tmp/public" --apply`，两次 rc 0 且 validate_public 通过，Wiki 结果一致。临时目录已清理。
- 两端临时目录使用真实 SSH、rsync 和合成数据库，以停机断言替身验证 final_import、连续两次 push_db，损坏第三次文件时 quick_check 拒绝，旧库保留且临时文件清除。真实 pilot 的隔离副本试传用时 1.7 秒，约 1.35 MB 上行。生产写入、业务执行、定时调度及整站构建均未执行。

## Ava 割接步骤

各主机以 ider 执行，使用 Bash、`set -euo pipefail` 和 `umask 077`。每一步失败都停在当前阶段。切换前备份双方被替换的代码、unit、状态库和开关，保留至少 48 小时。下面的 SRC 指 Ava 审核通过的本提交所在目录，需在相应主机设置。只逐文件部署，禁止整目录覆盖。

### 1. 先升级 227 接收端

227 执行 `export XDG_RUNTIME_DIR=/run/user/1000`。确认 status_bridge.py 与本提交基线之间的线上改动已合并。将本版 status_bridge.py 和 news_campus_wave2.py 放入 ~/project/unirank-migration/infra/unirank_migration，先校验共用 common.py 已存在。用同目录临时文件加 rename 原子更新。保持 95-bridge.conf、collect.timer 及 229 Wiki 桥不变。等下一轮采集并检查。

```bash
cd ~/project/unirank-migration
systemctl --user is-active unirank-collect.timer
systemctl --user show unirank-collect.service -p Result -p ExecMainStatus
python3 -B -m infra.unirank_migration.status_bridge --collector "$HOME/project/unirank-status" --dry-run
stat ~/.local/share/unirank-status/{wiki-229.json,public/snapshot.json}
```

确认两文件仍持续更新且采集成功。此时没有 news-229.json，旧三字段校验及输出保持原样。禁止将测试 inbox 放入真实目录。

### 2. 准备 229，不启动

将相同两份 Python 文件原子安装至 /data/unirank/tools/infra/unirank_migration。229 已有旧版 Campus unit，先备份。只安装以下八个模板。不要覆盖 Wiki 或 bridge 的 unit。以下命令持续使用同一个 229 shell。

```bash
export XDG_RUNTIME_DIR=/run/user/1001
cd "$SRC/infra/unirank_migration/units"
systemd-analyze --user verify ./unirank-news-* ./unirank-campus-discovery.*
install -m 0644 ./unirank-news-* ./unirank-campus-discovery.* ~/.config/systemd/user/
systemctl --user daemon-reload
cd /data/unirank/tools
a=$HOME/.local/share/unirank/agent-250
p=$a/venv/bin/python
h=$HOME/.local/share/unirank-news-host
g=$HOME/.local/share/unirank-news-aggregate
export PYTHONPATH=/data/unirank/code/integration-src
export NEWS_DATA_DIR=/data/unirank/state/news-data CATALOG=catalog-20260913T072051Z
wave() { "$p" -B -m infra.unirank_migration.news_campus_wave2 "$@"; }
for d in "$g" "$h" "$HOME/.local/share/unirank-campus" "$HOME/.local/share/unirank-oc" "$HOME/project/unirank-news/backend/news/data"; do
    findmnt -M "$d"
done
systemctl --user is-active unirank-wiki-proxy-tunnel.service
wave prepare-egress --dry-run
wave prepare-egress --apply
test -s "$h/runtime-229/backend/news/refresh.mjs"
test -s "$g/scripts/news-aggregate/pilot-229.mjs"
wave sample-news --dry-run
wave final-import --dry-run
wave sync-back --dry-run
wave stage-back --dry-run
```

prepare-egress 校验两个源文件的 SHA-256 并执行 Node 语法检查。Ava 须在停止 227 写入前执行 --apply，生成单独的 runtime-229 和 pilot-229.mjs。原 runtime、pilot.mjs 和 env 均保留。已在隔离目录验证生成和重复执行，实际挂载点只执行了 dry-run。源文件版本变化或副本内容冲突时先审查差异，保留原文件及旧副本。后续如更新原 runtime 的其他依赖，也需先归档旧副本并重新生成。对照 227 的 CATALOG 行，变更时同步调整 sync-back unit。确认两个 release 的 readlink -f 与预检记录一致。检查 229 的用户级 systemd 能运行带 ProtectSystem 和 ProtectHome 的服务。check 命令验证程序条件，未启动实际沙箱。

### 3. 隔离 227 写入者

**保持运行**的组件包括 unirank-news-api 容器、unirank-news-aggregate-status.timer 和 service、unirank-campus-stream.timer 和 service、unirank-campus-api.service、unirank-api-gateway、PG、S3、unirank-collect.timer。保留 227 的 news-aggregate/enabled，状态服务也依赖此文件。先取消调度，若 Campus 周期在执行，等待其自然结束。227 执行以下命令。

```bash
export XDG_RUNTIME_DIR=/run/user/1000
systemctl --user disable --now unirank-news-aggregate.timer unirank-campus-discovery.timer
while systemctl --user is-active --quiet unirank-campus-discovery.service; do sleep 10; done
systemctl --user stop unirank-campus-discovery.service unirank-news-aggregate.service
systemctl --user disable --now unirank-news-collector.service unirank-news-translator.service
cd ~/project/unirank-migration
python3 -B -c 'from infra.unirank_migration import news_campus_wave2 as w; w.inactive(w.NEWS_UNITS+w.CAMPUS_UNITS)'
```

aggregate.service 和 campus-discovery.service 是 static，只 stop，禁用各自 timer。确认所有服务均为 inactive、MainPID=0，所有 timer 为 inactive。检查 Docker 无对应写入容器。此时用 227 本地私有备份目录保存四库停机快照和 roster，示例中 `$save` 应记录在窗口日志中。

```bash
save=$(mktemp -d "$HOME/wave2-227.XXXXXXXX")
python3 -B - "$save" <<'PY'
import sys, shutil
from pathlib import Path
from infra.unirank_migration import news_campus_wave2 as w
root = Path(sys.argv[1])
w.export_snapshots(root/'db')
shutil.copy2(w.REMOTE_NEWS/'roster.json', root/'db')
PY
```

确认未决 WAL 已由写入者正常退出或受控 checkpoint 合并。四个库中任一 -wal、-journal 非空时先排查连接。对 WAL 库，在 227 上由 Ava 确认写入已停后执行 `PRAGMA wal_checkpoint(TRUNCATE)` 并确认 busy=0。回滚日志由 SQLite 正常恢复。切勿直接删除日志。替换前先处理 API 持久连接。

两端运行以下只读核对。预同步时 news/campus 分别是 73/11 行 turns、675/22 行 executions，域内摘要一致。共享索引中的 Wiki 行会继续增长。若域内摘要有差异，保持单写者隔离，由 Ava 对账补齐后再继续。

```bash
(cd ~/.local/share/unirank/agent-250/runtime && python3 -B - <<'PY'
import hashlib, sqlite3
def read(path):
    return sqlite3.connect('file:'+path+'?mode=ro',uri=True)
index=read('index/model-index.sqlite')
for d in ('news','campus'):
    ledger=read('harness/'+d+'/turns.sqlite')
    print(d,hashlib.sha256('\n'.join(ledger.iterdump()).encode()).hexdigest())
    for sql in ('select * from executions where domain=? order by business',
                'select r.* from requests r join executions e using(business) where e.domain=? order by r.id'):
        rows=index.execute(sql,(d,)).fetchall()
        print(d,len(rows),hashlib.sha256(str(rows).encode()).hexdigest())
PY
)
```

### 4. 最终导入和启动 229

```bash
wave final-import --apply
(cd "$a/news" && "$p" -B -m infra.harness.service check news)
(cd "$a/campus" && "$p" -B -m infra.harness.service check campus)
"$p" -B "$h/check.py" collector
"$p" -B "$h/check.py" translator
wave stage-back --dry-run
```

final-import 要求 229 已加载上述 unit 且所有相关服务和 timer 停止，227 的写入者也已停。同步 stage 和聚合非数据库状态，排除锁、pid 和由 227 生成的 sources.json。227 生成四个只读快照，229 接收并全量验证后逐文件原子替换，同时更新 roster.json。期间失败保持两边停写，修复后重跑。多个文件不构成同一事务。

Ava 确认五个开关。预同步不复制 host 和 aggregate 的启用文件。最后检查时 229 runtime 下已可见 news.enabled、campus.enabled，仍需在窗口内确认。以下命令仅在上述步骤全部通过后执行。

```bash
touch "$a/runtime/news.enabled" "$a/runtime/campus.enabled" "$h/collector.enabled" "$h/translator.enabled" "$g/enabled"
systemctl --user enable --now unirank-news-collector.service unirank-news-translator.service
systemctl --user enable --now unirank-news-aggregate.timer
systemctl --user start unirank-news-aggregate.service
systemctl --user is-active unirank-news-collector.service unirank-news-translator.service unirank-news-aggregate.service
systemctl --user start unirank-news-sync-back.service
systemctl --user enable --now unirank-news-sync-back.timer
systemctl --user enable --now unirank-campus-discovery.timer
systemctl --user list-timers 'unirank-news-*' 'unirank-campus-*'
```

聚合原调度为北京时间 05:35、用户管理器启动后 2 分钟及 Persistent 补跑，pilot 可能持续运行。Campus 保留 04:17、随机延时 5 分钟、精度 1 分钟，Persistent 可能立即补跑。每轮结束由 ExecStopPost 调用 stage-back，包括非零退出。rsync 只在 stage/ 之间传输，排除 *.lock 和 cycle.lock，无删除，逐文件 rename。失败检查日志后先 `wave stage-back --dry-run` 再 `wave stage-back --apply`，无需重复模型任务。

### 5. 对账和观察

- 229 用 `journalctl --user -u unirank-news-sync-back.service -n 30` 和 `systemctl --user show unirank-news-sync-back.service -p Result -p ExecMainStatus` 核对连续至少三轮。每 15 秒调度，非阻塞 flock 防并发。先在 NVMe 生成独立 news 和 pilot 备份，rsync 用原文件作差分基准，写入目标父目录私有随机子目录。227 再确认停写、quick_check、chmod 0600 和 os.replace。磁盘实际写入量仍包括完整副本，观察时延、空间和 NVMe 写入量。传输中断后核查隐藏 .wave2-* 残留。旧库与已成功发布的另一库分开处理。
- 229 随后通过独立 `--receive-news` 发送快照。227 的 ~/.local/share/unirank-status/news-229.json 与 wiki-229.json 分开。时间戳最多超前 5 秒、延迟 120 秒，拒绝倒序和非法字段。227 使用原采样时间，过期由公开投影识别。Wiki 始终只有 wiki、ranking、refresh。回到步骤 1 的校验命令并检查两个 inbox 和 snapshot 时间。news、translation、history.db 增量仍由 227 根据本地 news.sqlite 生成。
- 顶层 discovery 用 collect.discovery 的 CATALOG 口径，预同步样本共 9696 条、尝试 9674 条。其 heartbeat 是最近尝试时间，长时间没有尝试会显示过期。workflows.discovery 用 discovery_four 的排名范围，样本 1000 所、完成 978 所，含覆盖时间、24 小时计量、任务和队列。旧版顶层也曾采用这 1000 所的覆盖口径，切换前后顶层数字不可直接对比。学校名由 227 本地名册查出。slots 用 expires > now × 1000 计数，translation 工作流另按 title、summary 更新当前槽位和运行状态。collector 与 translator 的 running 来自 229。
- 两轮以上对照 227 文件 inode、新连接查询结果和 API 实际响应，避开 CDN 的 60 秒缓存。核对来源、新闻更新、翻译、聚合任务及积压。Campus 首轮后核对两端 stage/latest.json、cycle.json 和新增 accepted，检查 227 的 stream 任务成功且发布游标前进。保持 227 单元文件及备份至少 48 小时。

## 回滚

1. 若尚未启动 229 且未回传，直接保留 227 原数据，跳到第 4 步。否则先在 229 停调度、等待本轮完成，停写后核对。不要同时运行两端写入者。

```bash
systemctl --user disable --now unirank-news-sync-back.timer unirank-news-aggregate.timer unirank-campus-discovery.timer
systemctl --user stop unirank-news-sync-back.service
while systemctl --user is-active --quiet unirank-campus-discovery.service; do sleep 10; done
systemctl --user stop unirank-campus-discovery.service unirank-news-aggregate.service
systemctl --user disable --now unirank-news-collector.service unirank-news-translator.service
"$p" -B -c 'from infra.unirank_migration import news_campus_wave2 as w; w.inactive(w.NEWS_UNITS+w.CAMPUS_UNITS+w.SYNC_UNITS)'
```

2. 229 若已有进展，保留两端当前快照，在 227 写入者仍停、229 全部停写时回传最新的四个数据库和 stage。禁止直接复制活跃 WAL。若传输失败，保持停写并修复重试。禁止拿窗口前的旧备份覆盖已确认的新进展。

```bash
wave stage-back --apply
"$p" -B - <<'PY'
from infra.unirank_migration import news_campus_wave2 as w
root = w.STATE/'news-sync-tmp'
with w.locked(root):
    w.inactive(w.NEWS_UNITS+w.CAMPUS_UNITS+w.SYNC_UNITS)
    w.remote('w.inactive(w.NEWS_UNITS+w.CAMPUS_UNITS)')
    for name in w.DATABASES:
        folder = w.AGG if name == 'pilot.sqlite' else w.NEWS
        w.push_db(folder/name, w.source_db(name), root)
PY
```

3. 复核两端 ledger 和 index 域内摘要。若新增计费调用，需由 Ava 对 news/campus 的 turns、executions、requests、冲突和 outbox 做增量合并及去重核账后再启动 227。此工具不修改共享模型账本。仍有差异时保持停写，避免重复调用。归档 229 的启用标记，保留持久挂载和运行数据。
4. 在 227 将 News inbox 移出采集路径，Wiki 桥无需改回。若存在 `$save`，用它保留归档。重启原写入者，复核状态、API 和定时器。

```bash
export XDG_RUNTIME_DIR=/run/user/1000
inbox=$HOME/.local/share/unirank-status/news-229.json
if test -f "$inbox"; then mv "$inbox" "$save/news-229.json"; fi
systemctl --user enable --now unirank-news-collector.service unirank-news-translator.service
systemctl --user enable --now unirank-news-aggregate.timer unirank-campus-discovery.timer
systemctl --user start unirank-news-aggregate.service
systemctl --user is-active unirank-news-collector.service unirank-news-translator.service unirank-news-aggregate.service unirank-news-aggregate-status.timer unirank-campus-stream.timer unirank-collect.timer
```

如需还原接收代码，最后按备份逐文件恢复。无需撤销 229 预同步。拆除挂载时仅处理本次的五个目标和对应 fstab 行，避免覆盖后续挂载变更。
