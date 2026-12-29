# 新闻发现私有名单与 227 切换

以下为旧版部署记录。当前目录和服务边界见 [新闻 API](news-api.md)，旧版命令仅供比对。

## 发布链路

仓库中 `npm run data:catalog` 生成筛选后的本地目录，`npm run data:simplify` 也能生成一个新版本。227 的 `~/project/unirank-releases/f9a5e25/release.json` 有 Pages 直接发布记录，项目还连接 Git。未找到覆盖两条路径的统一生产发布脚本或定时任务。229 的旧项目生成 rank_list 或 rank 分片，不使用本站目录格式。

生产同步以 https://www.unirank.net/zh/ 实际出现的唯一 ranking.json 路径为准。一次安装后，220 用户定时器每五分钟检查一次。若 227 已有同版有效名单，直接结束。新版本先核对线上 manifest、ranking 的字节数、SHA256 和版本，再使用线上 sourceSnapshot 在 229 只读运行同一套筛选函数，核对政策、各项筛选计数、合格集合以及公开榜单顺序。再次确认首页版本后才经 SSH 同步。筛选脚本或规则升级时一起更新 220 的脚本。线上只公开前千，全部 QID 由 229 的对应快照复算，要求历史快照不可变。生产首页结构变化、快照缺失、校验异常或版本倒退均停止同步并保留上期。

220 的 `~/.local/state/unirank-news-roster/roster.json` 保存已经校验的传输内容。传输失败后下次检查重发原文件，回执丢失时先读取 227 当前版本，避免重复覆盖。可在 220 用 `systemctl --user start unirank-news-roster.service` 立即补发。默认执行 `python -B scripts/news/sync_live.py` 只读复核，跳过 227 和本地缓存。常规导出、预览和测试都不触发远程写入，旧的 NEWS_SYNC_227 环境变量已移除。

首次准备或复算用 `python scripts/news/publish_roster.py --directory <私有临时目录>`。它在 229 只读重用同一筛选过程，与本地 manifest、quality 审计和 ranking 校验版本、政策、快照、合格 QID 集合、数量及公开顺序。本期 catalog-20260913T072051Z 共 9696 校，按字符串升序、LF 分隔且末尾无换行的 QID SHA256 为 `c76f881c07bfdfc964e8cc259fa9a420753a6866e7220d30feecf866995f1777`。该数值仅用于本期验收。

接收端核对校验和、版本和唯一性，独占锁内通过同目录临时文件、fsync 和原子替换写入，保留 `roster.previous.json`。同版同内容可重复发送，拒绝同版冲突或回退。容器通过共同目录挂载读取 `NEWS_ROSTER=/data/roster.json`。热更新失败保留内存名单，冷启动尝试上一版，两者均无效时停止启动。无此变量的开发环境使用公开榜单作为解析测试夹具。

发现按 QID 读取当前版本或最近历史版本的记录，保留有效域名下的来源、退避、证据和历史新闻。离榜后停止新派发，已有租约可收尾。常规采集遍历当前名单中的预置来源、已激活来源及历史有已批准新闻的学校。其余学校由发现流程验证来源后纳入采集。预置来源不限制发现范围。

## 部署前准备

以下命令供获准切换后使用。先运行 `python -B -m unittest discover -s tests -p 'news_*test.py'` 和 `node --test tests/news*.test.mjs scripts/news/*.test.mjs`。本次 227 基线为 9a50e00，候选须含 0855037 的标题重试修复。后续部署使用当时实际运行的提交作为基线。打包只读取 Git 提交中的允许文件，不带数据库、配置、密钥、测试夹具或公开榜单。下例要求目标暂存目录尚不存在，重复部署请换一个新的目录名。

```sh
python deploy/news/bundle.py 9a50e00 HEAD backend/news/data/release-bundle
ssh 192.168.1.227 'mkdir -m 700 ~/unirank-news-stage'
ssh 192.168.1.220 'mkdir -m 700 ~/unirank-news-stage'
scp backend/news/data/release-bundle/227.tar 192.168.1.227:unirank-news-stage/
scp backend/news/data/release-bundle/220.tar 192.168.1.220:unirank-news-stage/
```

先在 220 进行只读复核。再次部署时先停止旧 timer，等待已启动的同步任务结束。确认该用户在登出后仍可运行定时器，且能以 BatchMode 方式 SSH 到 229 和 227。

```sh
set -eu
cd ~/unirank-news-stage
tar xf 220.tar
python3 -B scripts/news/sync_live.py
loginctl show-user "$USER" -p Linger
```

## 227 排空、备份和代码切换

旧版没有停止领单的控制接口。只读预检等待连续 20 秒发现和新闻模型租约均为零、没有采集工作线程和 CLI 子进程、刷新及详情和翻译记录稳定。忽略空闲调度心跳引起的 WAL 变化。窗口只是采样，观察结束与停止之间仍有竞态，停止后必须复查。15 分钟没有窗口就退出，延后切换。若复查发现残留租约，保留原代码和数据库，待租约自然到期后重新检查。不要清空共享 slots。以下在 227 运行，保留 .env、compose.override.yaml、凭据及模块目录。

```sh
set -eu
umask 077
stage="$HOME/unirank-news-stage"
tar xf "$stage/227.tar" -C "$stage"
cd ~/project/unirank-news
tool="$stage/deploy/news"
(cd backend/news && docker compose -f "$stage/backend/news/compose.yaml" -f compose.override.yaml --project-directory "$PWD" --profile collect --profile translate config --quiet)
python3 -B "$tool/preflight.py" --baseline "$tool/baseline.json" --wait
(cd backend/news && docker compose --profile collect --profile translate stop translator collector)
python3 -B "$tool/preflight.py" --stopped
backup=$(mktemp -d "$HOME/unirank-news-backup.XXXXXXXX")
echo "$backup"
tar -cf "$backup/source.tar" backend/news/*.mjs backend/news/compose.yaml scripts/news
python3 -B "$tool/snapshot.py" backend/news/data "$backup/db"
test -f "$backup/db/verified"
for f in "$stage"/backend/news/*.mjs "$stage"/backend/news/compose.yaml "$stage"/scripts/news/*; do
    dst=${f#"$stage/"}
    install -m 600 "$f" "$dst.next"
    mv -f "$dst.next" "$dst"
done
```

## 220 首发和后续自动同步

在 220 运行。初次同步成功后再重建 227 服务。此处使用独立目录，保留 220 现有状态采样器。后续升级先保留上一版 watcher 目录。

```sh
set -eu
umask 077
cd ~/unirank-news-stage
root="$HOME/project/unirank-news-roster"
mkdir -p "$root" "$HOME/.config/systemd/user"
tar xf 220.tar -C "$root"
install -m 600 deploy/news/unirank-news-roster.* "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user start unirank-news-roster.service
journalctl --user -u unirank-news-roster.service -n 8 --no-pager
systemctl --user enable --now unirank-news-roster.timer
systemctl --user list-timers unirank-news-roster.timer
```

在 227 核验。translator 对部分脚本使用单文件挂载，必须重建。Q604629 是本期公开范围外的院校，换期时选择新名单中的对应样例。

```sh
set -eu
cd ~/project/unirank-news
python3 -B scripts/news/publish_roster.py --current
cd backend/news
docker compose --profile collect --profile translate config --quiet
docker compose --profile collect --profile translate up -d --force-recreate --no-deps api collector translator
docker compose ps
docker compose exec -T collector node backend/news/status.mjs
curl -fsS http://127.0.0.1:18787/api/v1/schools/Q604629/news
curl -fsS http://127.0.0.1:18787/api/v1/schools/Q13371/news
```

确认计数、公开范围外院校返回 200、历史新闻和退避记录保留。复查三个容器共同挂载 /data，只有 translator 挂载 New API 配置，provider 主机为 192.168.1.220。核对新事件、队列、状态页和共享并发。

## 只读联调契约

工作流 ID 为 `discovery`，所有表位于 `discovery.sqlite`。在同一只读事务采样，时间为 Unix 毫秒。QID 仅用于内部关联 `discovery_roster(qid,en,zh)`，前台只使用校名及必要的业务字段。

- `discovery_events(id,qid,startedAt,finishedAt,status,phase,leaseUntil,calls,inputTokens,outputTokens)` 每次领取写一行。最近三项取 finishedAt 非空，按 finishedAt DESC、id DESC 排序。当前取 running 且 leaseUntil 大于采样时间。到期未完成记为 interrupted。其他结果为 active、quarantined、deferred。calls 记录启动的模型调用，等待模型租约不计入。token 取实际 step_finish 的 input 和 output，缺失保留 NULL。旧记录没有事件，不推算历史用量。
- `discovery_queue(position,qid)` 按 position 升序读取最多 3 项。调度器按当前真实优先级和每十次的一次重试机会生成。新租约、到期和名单更新可调整顺序。
- `discovery_coverage(id=1,release,updatedAt,total,attempted,active,ready,deferred,running)` 均按当前名单的唯一 QID 统计。total 为名单总数，attempted 为已有发现完成记录，active 为动态有效来源与预置来源并集，ready 为当前可派发，deferred 为需要发现且仍在退避，running 为未过期租约。各维度有交集，不能相加。已发布新闻校数另见 status.mjs 的 all.published。

## 回退

在 220 停止并禁用 `unirank-news-roster.timer`，确认 service 已结束。227 排空并停止两个写入服务后，在部署根目录解开 `tar -xf "$backup/source.tar"`，恢复原 Compose 和脚本。如备份已有名单，先将其复制为同目录临时文件，再原子改名恢复。首次切换前若无名单，旧 Compose 不读取新增文件。重建三个服务，保留新增表、期间写入的新闻、翻译和退避。API 和隧道设置不变。

只有确认库损坏并接受恢复点以后的数据损失时才恢复数据库。先停全部三个新闻容器和其他新闻写入者，确认 `$backup/db/verified` 存在，运行 `python3 -B "$tool/snapshot.py" "$backup/db" "$backup/restore"` 在新目录重建并检查两库。将当前 news.sqlite 和 discovery.sqlite 连同各自的 -wal、-shm 原样移到独立封存目录，再从已验证的 restore 目录分别复制这两个主文件到原位置，核对 UID/GID 和 quick_check 后重建。不要替换整个 /data 或操作共享 inference.sqlite。

## 2026-12-22 隔离验收与只读预检

- 220 的 Python 3.14 从正式首页读到 catalog-20260913T072051Z，公开 ranking.json 共 959177 字节，SHA256 与 manifest 一致。220 经现有 SSH 从 229 复算 9696 校，完整私有文件 SHA256 为 `453eb9c69ecddd19736dc34098b26d194e52a469acb1bbde4331848cf27260f4`，与本地独立文件相同。220 到 227 的 BatchMode 路径检查通过，220 的用户会话 Linger 已启用。227 无法直接 SSH 到 229。
- 227 的 17 个运行文件与 9a50e00 按 LF 归一后相同。候选 Compose 合并现有隧道配置通过 config --quiet。三个容器均挂载同一可写数据目录，仅 translator 挂载只读模型凭据。三个数据库的只读 quick_check 均为 ok。预检先识别到一条采集 WorkerThread，即使模型和发现租约均为零仍不会通过。该批结束后通过 20 秒静默检查。正式切换前必须重新检查。
- 57 项 Node 新闻测试、8 项 Python 名单同步与备份测试、9 项准入测试通过。模拟首发中断、回执丢失、缓存损坏、增退校、乱序回推、跨版混读、首页变化、篡改和本地误配环境变量。临时 WAL 数据库备份再恢复后保留原新闻和退避，排除备份后的写入，未拷贝共享租约库。
- 本次仅在内存中执行只读预检和本地隔离演练。未安装定时器、停服务、上传部署包或写入生产数据库。正式同步仍需按上面的顺序完成一次受控部署。
