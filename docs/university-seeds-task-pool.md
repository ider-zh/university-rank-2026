# Wikipedia 与 Research 共用大学种子池

## 成员、派单和进度

`read_bundle()` 固定一次调用的 release 和北京时间生效期。仅含种子的包有
`scope=university_seeds`。文件顺序决定 Research 顺序，Wikipedia 继续按
`jobs.seq` 排优先级。安装 SQL 由 `backend/ranking/rosters/bind.py` 的 `DDL`
统一执行，下面列出等价定义。SQLite 中保存的 SQL 文本参与校验，请通过安装函数建库。

```sql
CREATE TABLE unirank_seed_pool(
  qid TEXT PRIMARY KEY NOT NULL, pool TEXT NOT NULL, seq INTEGER NOT NULL);
CREATE VIEW university_universe AS SELECT qid, pool, site, seq FROM jobs;
CREATE VIEW university_seeds AS
  SELECT p.qid, p.pool, j.site, p.seq FROM unirank_seed_pool p
  JOIN jobs j ON j.qid=p.qid WHERE j.site=1;
CREATE TRIGGER roster_permit_claim
  BEFORE UPDATE OF state,qid ON jobs
  WHEN new.state='running' AND (old.state<>'running' OR new.qid<>old.qid)
    AND NOT EXISTS(SELECT 1 FROM university_seeds WHERE qid=new.qid AND site=1)
  BEGIN SELECT RAISE(ABORT,'not an active Wikipedia seed'); END;
```

- 池表保存当期文件的 QID、分池和从 1 开始的文件序号。队列全体 QID 对照
  `university_universe`，池表和视图各自对照当期 `count` 与 `qidDigest`。
  缺少任务或 `site=0` 会使安装回滚。已知旧版三个对象可原地升级，未知或残缺定义会报错。
- `life133_plan`、`life133_meta` 及触发器继续管理冻结生命周期。
  被 `life133_block` 拦截的成员仍计入名单。派单和认领都检查成员、生命周期、
  `queued` 和 `next`。心跳积压包含池内未被拦截的延迟重试。池外排队项保留原状。
  `life133_ready` 和 `lifecycle.audit` 仍核对全队列。
- 无效输入转为 `held/seed_pool_scope_hold`，认领被约束拒绝转为
  `held/seed_pool_claim_hold`。检查输入或触发器后再决定如何处理。
  `requeue_pool(c)` 默认零写入。仅在单独的写事务内显式传入
  `include_failed=True, retryable_reasons={"经核实可重试的实际原因"}` 才会重新排入
  池内未被拦截、原因完全匹配的 `failed` 项。已验证的调用和尝试次数保留。
- 旧完整共享包仍用 `bind.bind`、`check_views` 及旧视图，校验输入、冻结计划和
  非 Wikipedia 成员。种子包没有那组 pins，独立校验成员。两种模式使用各自的队列副本。

## 从 227 的快照迁入 229

以下命令供单独授权的迁移窗口使用。先停写，等在途调用结算，记录旧服务使用的根路径。
示例以同一用户 `ider`、相同的 home 绝对路径为前提。一次只允许一个队列持有者继续运行。

### 1. 在源端制作一致快照

将 `SNAP` 指向新建的空目录，放在旧服务目录之外。使用已核实的旧服务环境变量。
先列出 artifact、history 的路径前缀，逐一收齐引用的历史目录及相邻缓存、模型账本。
如历史根包含当前队列，复制历史子目录时跳过当前队列。

```bash
set -eu
umask 077
src=${UNIRANK_GLOBAL_WIKI_ROOT:?}
: "${SNAP:?}"
mkdir "$SNAP/wiki-global"
sqlite3 -readonly "$src/queue.db" ".backup '$SNAP/wiki-global/queue.db'"
rsync -a --exclude='/queue.db*' --exclude='/worker.lock' "$src/" "$SNAP/wiki-global/"
sqlite3 -readonly "$SNAP/wiki-global/queue.db" <<'SQL'
PRAGMA integrity_check;
SELECT state,reason,count(*) FROM jobs GROUP BY state,reason ORDER BY 1,2;
SELECT count(*),count(artifact) FROM jobs;
SELECT artifact FROM jobs WHERE artifact IS NOT NULL UNION SELECT path FROM history;
SQL
```

保留 `source.json`、`accepted`、`life133/`、`work/<qid>/binding.json`、
`cache/` 和指纹目录。把每个额外引用的旧目录按其在 `~/.local/share/unirank/`
下的相对路径放入 `$SNAP/history/`，例如
`rsync -a "$old_dir/" "$SNAP/history/$relative/"`。停写后另存已有 Research
批次的完整目录。通过批准的离线搬运流程把快照送到 229，保留只读备份用于回退。

### 2. 在目标端建立独立工作副本

从仓库根运行。示例目标为新目录，`SNAP` 改为目标端快照路径。
`UNIRANK_ROSTER_ROOT/current` 应指向已核验的 `releases/<manifest 的 SHA-256>`。

```bash
set -eu
umask 077
export UNIRANK_GLOBAL_WIKI_ROOT=/data/unirank/state/wiki-global
export RESEARCH_QUEUE="$UNIRANK_GLOBAL_WIKI_ROOT/queue.db"
export UNIRANK_ROSTER_ROOT=/data/unirank/rosters
py=/home/ider/workspace/UniDataPipeline/.venv/bin/python
mkdir "$UNIRANK_GLOBAL_WIKI_ROOT"
rsync -a "${SNAP:?}/wiki-global/" "$UNIRANK_GLOBAL_WIKI_ROOT/"
sqlite3 -readonly "$RESEARCH_QUEUE" 'PRAGMA integrity_check;'
```

按源端清单逐个恢复历史树，再为旧绝对前缀建立兼容链接。下例的 `relative`
替换为清单中一个完整、互不嵌套的相对目录。旧队列前缀指向新工作副本。
`ln -sT` 遇到已有目标即停止，先核对路径归属。其他前缀同理。

```bash
legacy="$HOME/.local/share/unirank"
target="/data/unirank/state/history/${relative:?}"
mkdir -p "$(dirname "$target")" "$(dirname "$legacy/$relative")"
mkdir "$target"
rsync -a "$SNAP/history/$relative/" "$target/"
ln -sT "$target" "$legacy/$relative"
mkdir -p "$(dirname "$legacy/${old_wiki_relative:?}")"
ln -sT "$UNIRANK_GLOBAL_WIKI_ROOT" "$legacy/$old_wiki_relative"
```

该快照有 15,378 条 `jobs.artifact` 绝对路径。按源端实际计数逐一验证可读性，
保留原字符串、`history.path` 和 `calls(qid,fp,kind)`。只在工作副本上安装池，
避免重新执行 `seed.py`。

### 3. 安装、对账和切期

```bash
"$py" - <<'PY'
import os, sqlite3
from pathlib import Path
from backend.pipelines.wiki.global_rank import lifecycle
from backend.ranking.rosters import bind, roster_client as rc

root = Path(os.environ["UNIRANK_GLOBAL_WIKI_ROOT"])
bundle = rc.read_bundle()
print(bundle[0].name, bundle[2]["file"], bundle[2]["qidDigest"])
db = sqlite3.connect((root / "queue.db").as_uri() + "?mode=rw", uri=True)
def totals():
    return db.execute("SELECT state,reason,count(*) FROM jobs GROUP BY 1,2 ORDER BY 1,2").fetchall()
with db:
    db.execute("BEGIN IMMEDIATE")
    lifecycle.scope(db)
    lifecycle.audit(db, (root / "life133/accepted.sha256").read_text().strip())
    before = totals()
    artifacts = [Path(p) for p, in db.execute("SELECT artifact FROM jobs WHERE artifact IS NOT NULL")]
    assert len(artifacts) == 15378 and all(p.is_absolute() and p.is_dir() for p in artifacts)
    assert all(Path(p).exists() for p, in db.execute("SELECT path FROM history WHERE path IS NOT NULL"))
    bind.install_pool_schema(db, bundle)
    assert before == totals()
    print(before, bind.pool_progress(db, bundle))
db.close()
PY
```

此处 15,378 是本次快照的路径计数，其他快照按源端记录调整。分别核对全库
`value/empty` 与源端统计，以及池内 `by_state_reason`、`completed`（value + empty）、
`queued` 和池外 `outside_queued`。路径数和完成数分别对账。
核验通过后才恢复已授权的服务。失败时回滚事务，保留原快照，查明差异后再切换。

每次切换 release 或进入新的北京时间生效期，在派单前执行以下同步。同步由操作方触发，
worker 读取已提交的 SQLite 视图。运行中的学校可完成，本次同步只替换成员表。

```bash
"$py" - <<'PY'
import os, sqlite3
from pathlib import Path
from backend.ranking.rosters import bind, roster_client as rc

bundle = rc.read_bundle()
db = sqlite3.connect(Path(os.environ["RESEARCH_QUEUE"]).as_uri() + "?mode=rw", uri=True)
with db:
    db.execute("BEGIN IMMEDIATE")
    bind.sync_pool(db, bundle)
    print(bind.pool_progress(db, bundle))
db.close()
PY
```

2026-12-30 和 2026-12-31 两期各 26,285 所，成员摘要为
`fb0aa1fd5f5dc6e7f000925078714648b1140090e954ef81cc5e70ab7304ed14`。
2027-03-01 期有 26,284 所。离线演练可用 `rc.read_bundle(day="2027-03-01")`
固定日期并将同一个 bundle 传给同步和对账函数。

## Research 批次

已有批次继续在原批次目录使用 `pin(root)`，完整保留 `selection.json`、
`model-ledger/`、`web/`、`web-ledger/`、`jobs/`、封存包及回执。
默认前 20 所沿用 `unirank-research-input/2` 原字段和摘要。带校验的
`pin(root, verify=True)` 会按已固定的参数重算。release、文件、内容或顺序有变化时，
用原批次对应的名单和队列快照复核旧任务，新名单另开目录。跨期即使成员相同，
文件名变化也可能改变选择摘要。

`pool_chunks(bundle, size=20)` 按文件顺序返回零基 `(offset, count)`。
45 所对应 `(0,20), (20,20), (40,5)`。从已核验的 Research 成果汇总已完成 QID，
交给 `remaining_pool_chunks`。遇到已完成的学校就断开区间，偏移始终对应原文件，
每段的 count 可直接作为 size。Wikipedia 的完成状态独立统计。

```bash
"$py" - <<'PY'
from pathlib import Path
from backend.agents.research.ranking.selection import remaining_pool_chunks
from backend.ranking.rosters.roster_client import read_bundle

done = set(Path("completed-qids.txt").read_text().split())
for offset, count in remaining_pool_chunks(read_bundle(), done):
    print(offset, count)
PY

# 示例取剩余清单中的一段。每段使用独立的新目录。
batch=/data/unirank/state/research/20261231-20-20
mkdir -m 700 "$batch"
"$py" -m backend.agents.research.ranking prepare --root "$batch" --offset 20 --size 20
"$py" -m backend.agents.research.ranking prefix --root "$batch"
```

`RESEARCH_QUEUE` 指向已同步的本地队列。批次根及其祖先都使用真实路径，
满足 `folder.resolve() == folder.absolute()`，不能沿用 Wikipedia 的兼容软链接路径。
`prepare` 首次固定参数，后续命令从 pin 读取。非默认批次把 `offset/size` 纳入摘要，
`position` 保持批内 1 到实际长度，便于推理和结算按列表下标取学校。
`prefix` 默认检查整个实际批次。补充来源、封存、推理和结算仍要求经审核的
`sources.json` 与该批次的选择摘要、QID 顺序匹配。仓库内原批次的来源清单只适用于对应批次。
