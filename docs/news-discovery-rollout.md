# 新闻发现私有名单与 227 切换

## 发布链路

在生产目录发布任务中持久设置 `NEWS_SYNC_227=1`。每次执行 `python scripts/export_catalog.py` 时，229 的同一轮评分冲突剔除、院校准入和质量检查先生成全部合格院校，再按现有规则生成公开榜单。新闻名单单独放在临时 ZIP 的 `private/news.json`，通过校验后写入本机忽略目录 `backend/news/data/roster.json`，生产任务经 SSH 同步到 227 的同名目录。未设置开关时只安装本地文件。同步失败时发布命令返回非零，227 继续使用上期。修复连接后用 `python scripts/news/publish_roster.py --sync-227` 补发当前目录版本。

首次准备或复算用 `python scripts/news/publish_roster.py --directory <私有临时目录>`。它在 229 只读重用同一筛选过程，与本地 manifest、quality 审计和 ranking 校验版本、政策、快照、合格 QID 集合、数量及公开顺序。本期 catalog-20260913T072051Z 共 9696 校，按字符串升序、LF 分隔且末尾无换行的 QID SHA256 为 `c76f881c07bfdfc964e8cc259fa9a420753a6866e7220d30feecf866995f1777`。该数值仅用于本期验收。

接收端核对校验和、版本和唯一性，独占锁内通过同目录临时文件、fsync 和原子替换写入，保留 `roster.previous.json`。同版同内容可重复发送，拒绝同版冲突或回退。容器通过共同目录挂载读取 `NEWS_ROSTER=/data/roster.json`。热更新失败保留内存名单，冷启动尝试上一版，两者均无效时停止启动。无此变量的开发环境使用公开榜单作为解析测试夹具。

发现按 QID 读取当前版本或最近历史版本的记录，保留有效域名下的来源、退避、证据和历史新闻。离榜后停止新派发，已有租约可收尾。常规采集遍历当前名单中的预置来源、已激活来源及历史有已批准新闻的学校。其余学校由发现流程验证来源后纳入采集。预置来源不限制发现范围。

## 切换前

1. 在独立工作区运行 `node --test tests/news*.test.mjs scripts/news/*.test.mjs`、`python -m unittest discover -s tests -p 'news_roster_test.py'`。先用私有临时目录生成本期名单，核对摘要。
2. 在 227 的 `~/project/unirank-news` 复核当前部署文件与上次核对时的 Git 基线。2026-12-22 核对的运行文件按 LF 归一后与 9a50e00 一致。新版本应包含 0855037 的标题重试修复。若运行代码另有变化，先合并差异。仅从审定提交导出 `backend/news/*.mjs`、`backend/news/compose.yaml`、`scripts/news/*.mjs` 及 `scripts/news/publish_roster.py`，置于独立预发布目录。保留现有 .env、compose.override.yaml、模块、凭据和挂载。
3. 确认没有其他新闻写入者。在 227 运行下列备份。先停止后台写入，API 仍可读。共享模型租约由各进程自行管理。

```sh
set -eu
cd ~/project/unirank-news
umask 077
backup=$(mktemp -d "$HOME/unirank-news-backup.XXXXXXXX")
echo "$backup"
(cd backend/news && docker compose --profile collect --profile translate stop translator collector)
tar -cf "$backup/source.tar" backend/news/*.mjs backend/news/compose.yaml scripts/news
python3 - "$backup" <<'PY'
from pathlib import Path
import shutil, sqlite3, sys
backup = Path(sys.argv[1])
data = Path("backend/news/data")
for name in ("news.sqlite", "discovery.sqlite"):
    with sqlite3.connect(f"file:{data/name}?mode=ro", uri=True) as src, sqlite3.connect(backup/name) as dst:
        src.backup(dst)
        assert dst.execute("PRAGMA quick_check").fetchone() == ("ok",)
for name in ("roster.json", "roster.previous.json"):
    if (data/name).exists():
        shutil.copy2(data/name,backup/name)
PY
```

## 切换和复核

将预发布目录内的审定文件逐一原子替换到原路径，先在发布机执行 `python scripts/news/publish_roster.py --sync-227`。在 227 的 `~/project/unirank-news/backend/news` 运行以下命令。translator 对部分脚本使用单文件挂载，需重建容器。

```sh
docker compose --profile collect --profile translate config --quiet
docker compose --profile collect --profile translate up -d --force-recreate --no-deps api collector translator
docker compose ps
docker compose exec -T collector node backend/news/status.mjs
curl -fsS http://127.0.0.1:18787/api/v1/schools/Q604629/news
curl -fsS http://127.0.0.1:18787/api/v1/schools/Q13371/news
```

确认总数与本期一致，前千以外的 Q604629 返回 200，已有新闻和重试记录保留。确认三容器均挂载同一 `/data`，仅 translator 挂载 New API 配置，provider 主机为 192.168.1.220。核对新事件、队列、状态页和共享并发。禁止导出配置全文、提示、原始证据或租约。

## 只读联调契约

工作流 ID 为 `discovery`，所有表位于 `discovery.sqlite`。在同一只读事务采样，时间为 Unix 毫秒。QID 仅用于内部关联 `discovery_roster(qid,en,zh)`，前台只使用校名及必要的业务字段。

- `discovery_events(id,qid,startedAt,finishedAt,status,phase,leaseUntil,calls,inputTokens,outputTokens)` 每次领取写一行。最近三项取 finishedAt 非空，按 finishedAt DESC、id DESC 排序。当前取 running 且 leaseUntil 大于采样时间。到期未完成记为 interrupted。其他结果为 active、quarantined、deferred。calls 记录启动的模型调用，等待模型租约不计入。token 取实际 step_finish 的 input 和 output，缺失保留 NULL。旧记录没有事件，不推算历史用量。
- `discovery_queue(position,qid)` 按 position 升序读取最多 3 项。调度器按当前真实优先级和每十次的一次重试机会生成。新租约、到期和名单更新可调整顺序。
- `discovery_coverage(id=1,release,updatedAt,total,attempted,active,ready,deferred,running)` 均按当前名单的唯一 QID 统计。total 为名单总数，attempted 为已有发现完成记录，active 为动态有效来源与预置来源并集，ready 为当前可派发，deferred 为需要发现且仍在退避，running 为未过期租约。各维度有交集，不能相加。已发布新闻校数另见 status.mjs 的 all.published。

## 回退

停止 collector 和 translator，在部署根目录解开 `tar -xf "$backup/source.tar"`，恢复原 Compose、脚本及备份中已有的名单文件。首次切换前若无名单，旧 Compose 不读取新增文件。按上面的命令重建三个服务，保持原 .env 和隧道覆盖文件。普通回退保留新增表、全部新增新闻和退避记录。仅在库损坏且确认恢复点后停止所有新闻进程，将现库连同 WAL、SHM 独立封存，再由在线备份恢复两库并检查权限和完整性。不要覆盖共享 inference.sqlite。
