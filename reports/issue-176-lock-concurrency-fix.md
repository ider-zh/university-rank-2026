# Issue 176：扫描/消费缓存锁竞争与并发写修复

日期：2026-12-23
分支：`fix/176-cache-lock-concurrency`
基线：`24970c2 Backfill only missing profile fields on unchanged Wikipedia revisions`
验收基线提交：`1887a90 test(wiki): add 176 lock recovery acceptance baseline`

## 1. 本次结论

本次补丁把“整个学校发现过程共用一把 `cache.lock`”改为“同一 Wikidata/Wikipedia/model key 的短临界区锁 + 索引专用锁”。不同学校的网络探测、模型调用和产物处理不再被同一把全局缓存锁串行阻塞；同一 key 的并发 miss 会 single-flight，缓存文件和 `_index.json` 使用唯一临时文件、fsync 与 `os.replace` 原子提交。

消费端只对显式分类为 `CacheContention` 的缓存锁/索引竞争调用新的延后接口；未知 `LockError`、`MissingPage`、`AdapterError`、profile validation 等仍走原有业务重试/死信路径，避免误吞业务异常。

未重启、重扫、重投 227 线上服务，未修改线上队列或公开榜单，未调用真实模型。

## 2. 227 只读核对

只读访问 `ider@192.168.1.227` 确认：

- systemd 用户服务 `unirank-wiki-extract.service` 当时为 `active`，主 PID `1191850`。
- `current` 是符号链接，目标为：
  `/home/ider/.local/share/unirank/wiki-extract/thousand-a0e30d/v24970c2`
- ExecStart 使用 `consume --batch ../live --adapter http --facts-extractor opencode --profile-extractor opencode --status --limit 1 --idle-seconds 3`。
- 以 SQLite `mode=ro` 读取 `live/state/queue/queue.db` 的聚合计数（未写库、未重投）：
  - `done=807`
  - `pending=106`
  - `leased=1`
  - `dead=56`
- dead 分类：
  - `LockError=25`
  - `profile_validation=28`
  - `json_decode=1`
  - `AdapterError=2`
- 25 条历史锁错误文本中的 PID 分布仍为：
  - PID `457877`：12 条
  - PID `1196570`：13 条

只读查询期间 dead 总数较此前验收副本的 52 条增加到 56 条，新增主要是非锁 profile/adapter 失败；这说明锁修复不能替代 profile validation 业务修复，也不能仅凭历史 dead 文本判定当前仍有两个抢锁进程。

## 3. 代码变更

### 3.1 锁粒度

新增：

- `src/cache_locks.py`：`CacheKeyLocks`，按 namespace + 逻辑 key 的 SHA-256 生成跨进程锁文件；等待超时抛出 `CacheContention`。
- `src/atomicio.py`：唯一临时文件名、flush/fsync、`os.replace`、目录 fsync；Windows 替换冲突做有限重试。

修改：

- `src/locks.py`：新增 `CacheContention(LockError)`，携带 `scope` 与可选 `retry_after`。
- `src/adapters.py`：
  - Wikidata 按 QID single-flight，并原子落盘。
  - Wikipedia 按 `(language,title)` single-flight `peek + body fetch + page write`。
  - `_index.json` 的 read-modify-write 使用独立 `wikipedia-index` 跨进程锁。
  - 页面和索引均使用原子写；损坏的最终 JSON 按缓存 miss 重新获取，而不是与临时文件混用。
- `src/model.py`：相同 `kind + model + prompt` key 的模型选择缓存 single-flight，避免 scan/consumer 或重试并发调用同一模型并共写同一缓存文件；结果原子提交。
- `src/production.py`：
  - `discover()` 不再获取批级 `cache.lock`，网络等待不持有全局缓存锁。
  - `cache.lock` 仅保留给显式 `--seed-cache` 的本地文件复制临界区。
  - scan 对 `CacheContention` 单独记录 `cache_busy`，不把该校当作坏学校，也不改变已有队列状态。
  - `run_school()` 增加 `run_id`、`attempts`、`phase`、`phase_at`、`deferred_at`、`defer_scope` 等运行采样字段；缓存竞争不发 terminal task event。
  - `_process_pass()` 仅捕获 `CacheContention` 并调用队列延后接口；结果包含 `deferred=cache_contention`、phase、run id、attempt/defer 计数和耗时。

### 3.2 Leo 队列延后契约

`DurableQueue` 新增 additive schema 字段：

```text
messages.defer_count INTEGER NOT NULL DEFAULT 0
```

新增接口：

```python
queue.defer_cache_contention(
    qid,
    error,
    *,
    retry_after=None,
    owner=None,
    category="cache_lock",
) -> str
```

兼容短别名：

```python
queue.defer(qid, reason, retry_after=None, owner=None, *, category="cache_lock")
```

语义：

- 仅允许当前有效 lease owner 延后；旧 owner 的延迟写会被 fencing 拒绝。
- 状态从 `leased` 回到 `pending`，清空 `lease_owner`，设置行级 `lease_expires_at`。
- **不增加 `attempts`，不增加 `max_attempts`，不进入 dead letter。**
- `defer_count += 1`，`last_error` 加 `CACHE_BUSY[scope]` 前缀。
- 默认退避为 5s 起步、指数增长、上限 300s；只延迟当前 QID，不设置全局 HTTP throttle，避免一个热点 key 阻塞其他学校。
- `queue.health()` 增加累计 `cache_defers`。

如果 Leo 侧独立调度器已有自己的 defer API，可将上述方法适配为同一语义；关键约束是：只有可确认的 `CacheContention`/缓存索引竞争可走“不计业务 attempts 的延后”，其他异常不得复用该接口。

### 3.3 Jack 采样字段

当前可直接采样的位置：

1. `queue.db.messages`
   - `status`、`lease_owner`、`lease_expires_at`、`updated_at`
   - `attempts`、`defer_count`、`last_error`
2. `schools/<qid>/<fingerprint>/run-meta.json`
   - `run_id`
   - `attempts`
   - `status=running|complete|failed|deferred_cache`
   - `phase=discover|pipeline|profile|tags|complete|<last failed phase>`
   - `started_at`、`phase_at`、`ended_at`、`deferred_at`
   - `revisions`、`fingerprint`、版本信息、validation/profile/tags 计数
3. `last-pass.json`
   - 顶层 `run_id`、`checked_at`
   - 每校 `duration_ms`
   - 缓存延后项：`deferred`、`queue_status`、`phase`、`attempts`、`defer_count`、`retry_after`

进程级 `run_id` 格式为：

```text
<logical-owner>:<pid>:<uuid8>
```

当前 `lease_owner` 仍保留逻辑 owner（线上默认 `production-227`），进程/PID 维度可由 `run_id` 与锁文件 JSON 共同区分。若 Jack 状态页要求队列行直接暴露独立 `run_id`/`phase` 列，需要再做一次 additive queue schema/projection；本次未擅自扩张线上表结构。

## 4. 测试

工作目录：`wiki-extract`

### 4.1 全量回归

命令：

```powershell
python -X utf8 -B -m unittest discover -s tests -p "test_*.py"
```

结果：

```text
Ran 166 tests in 55.112s
OK (skipped=10, expected failures=1)
```

唯一 expected failure 是此前已记录的状态页“最近失败尝试与有效产物分离”契约缺口，不属于本次锁修复引入。

### 4.2 新增/更新的 176 用例

`tests/test_176_lock_acceptance.py` 现覆盖：

- 缓存竞争延后不增加 attempts、不 dead-letter。
- defer 行级退避到期前不可领取，到期后可由新 owner 领取且 attempts 仍为 0。
- 过期 lease 的旧 owner 不能 defer 新租约。
- `_process_pass()` 对 `CacheContention` 调用延后路径并返回 run/defer 采样。
- 未分类普通 `LockError` 仍走业务 nack/最大 attempts 路径，防止误吞。
- 8 个不同标题并发写时 `_index.json` 不丢键。
- 同标题并发 miss 只触发一次内层抓取。
- 相同 model prompt key 只触发一次 `local_call` 并只写一个缓存文件。
- 并发原子写使用独立临时文件，无 `.tmp` 残留。
- key lock 超时分类为 `CacheContention`。

`tests/test_launch_blockers.py` 中旧的“discovery 必须持有全局 cache.lock”断言已更新为新契约：持有 seed `cache.lock` 不阻塞普通 discovery。

## 5. 回退方案

本次未部署、未重启 227。代码回退只需放弃/ revert `fix/176-cache-lock-concurrency` 上的提交；线上 `current` 仍指向 `v24970c2`，未被修改。

队列迁移仅新增带默认值的 `defer_count` 列；旧版本代码按显式列读写，不依赖该新列，因此代码回退后该列可保留，不需要 downgrade SQLite schema。

## 6. 剩余风险与建议

1. **租约过期后的旧 worker 产物写 fencing 未完全解决。**  
   队列 ack/nack/defer 已防止旧 owner 改队列状态，但旧进程在租约过期后仍可能继续写自己的学校目录。需要后续引入 attempt generation/fencing token 或产物目录租约校验。

2. **28 条 profile validation dead 与锁无关。**  
   本次没有重投 dead；需要按 profile 字段校验错误单独处理。

3. **锁等待参数仍需线上负载校准。**  
   当前 key/index 等待上限沿用 300s，defer 初始 5s、上限 300s。该值由离线并发测试和保守兼容值得出，未做真实千校并发压测。

4. **历史 PID 归因不能替代当前运行态归因。**  
   锁文件 JSON 含 owner、PID、host、started-at/token；但历史 dead 文本只能说明当时异常，不能证明当前 scan/consumer 重叠频率。上线后应结合 `defer_count`、`last_error`、`run_id` 和 systemd 启动时间观察。

5. **Jack 采样契约尚待确认。**  
   当前字段已落到 run-meta、last-pass 和 queue；若 Jack 需要统一事件流或独立进度表，应在本分支字段基础上再对齐 schema，避免状态页直接解析多代目录。

6. **Leo 独立队列系统的适配层待确认。**  
   本仓库 SQLite queue 已提供 defer 原语；若 Leo 负责的是另一套调度/重试服务，需要把 `CACHE_BUSY` 分类、退避和不计 attempts 语义映射到其接口。

## 7. 追加修复：过期/同名重领凭据与尝试产物隔离（2026-12-23）

复现反馈指出：仅比较 `lease_owner` 时，租约过期、`recover_expired()` 后同名 owner 重新领取，旧消息仍可能用相同 owner 文本完成 ack/nack/defer；旧 worker 也可能继续覆盖稳定学校目录。本次在原分支追加修复。

### 7.1 每次领取的唯一凭据与原子条件

`messages` 表追加 additive 字段：

```text
lease_token TEXT
lease_generation INTEGER NOT NULL DEFAULT 0
```

- 每次 `claim()` 生成新的随机 `lease_token`，并递增 `lease_generation`。
- `recover_expired()` 与 claim 内过期恢复都会清空 token、递增 generation。
- `ack()`、`nack()`、`defer_cache_contention()` 的事务条件同时包含：
  - `qid`
  - `status=leased`
  - `lease_expires_at >= 当前时间`
  - 可选 `lease_owner`
  - 可选 `lease_token`
- `nack()`/`defer_cache_contention()` 使用 `BEGIN IMMEDIATE` 后在同一事务内读取 attempts/defer_count 并执行条件更新，避免先查后写竞态。
- 旧 token、过期 token、已被新 generation 替换的 token 均不能改变队列状态；当前 token 的正常提交不受影响。
- 未传 token 的 owner-only 调用保留给旧测试/旧调用方兼容路径；生产 `production.py` 的 claim、ack、nack、cache defer 和 promotion fence 全部使用本次领取返回的 token。

新增：

```python
queue.lease_active(qid, owner=None, lease_token=None) -> bool
queue.protect_artifact_promotion(
    qid, owner=None, lease_token=None, grace_seconds=30
) -> int | None
```

`protect_artifact_promotion()` 只在本地目录提升前把仍有效的租约延长一个短宽限期（默认 30 秒），返回当前 generation；失效凭据返回 `None`。它不延长网络抓取或模型调用阶段。

### 7.2 学校产物按尝试目录隔离并提升

一次领取的运行产物不再直接写入稳定目录：

```text
schools/<qid>/.attempts/<fingerprint>.g<generation>.<token8>/
```

- pipeline、checkpoint、records、profile、tags、run-meta 和错误文件均先落在该尝试目录。
- 稳定目录仍是：

```text
schools/<qid>/<fingerprint>/
```

- 成功且队列租约通过 promotion fence 后，才通过同文件系统 rename 提升到稳定目录。
- 已存在的稳定目录会先移动到：

```text
schools/<qid>/.retired/<fingerprint>.<timestamp>.g<old-generation>/
```

- 提升锁为 `state/locks/promote-<qid+fingerprint hash>.lock`；提升前比较稳定 `run-meta.json.lease_generation`，更旧 generation 不得覆盖更新的已提升产物。
- 租约失效时不提升、不 ack；尝试目录保留用于审计，`run-meta.json` 写入 `promotion_state=rejected_lease`。
- 失败尝试同样保留在 `.attempts/`，不会覆盖上一份稳定成功产物。
- `_school_status()` 同时统计稳定 run-meta 与 `.attempts/*/run-meta.json`；merge 仍只读取已提升的稳定完整目录，不合并未确认尝试。
- `run-meta.json` 新增 `attempt_id`、`attempt_dir`、`lease_generation`、`promotion_state`、`promotion_generation`、`lease_fenced_at` 等字段。
- `last-pass.json` 对 fencing 拒绝记录 `deferred="lease_fenced"`、`queue_status`、`lease_generation` 和原因。

### 7.3 追加测试

`tests/test_176_lock_acceptance.py` 新增：

- 过期后、recover 前，旧 token 的 ack/nack/defer 均失败且不增加 attempts/defer_count。
- `recover_expired()` 后同名 `production-227` 重新领取会获得不同 token 和更大 generation；旧 token 三路径仍失败，新 token 可正常 ack。
- `protect_artifact_promotion()` 拒绝旧 token、允许当前 generation。
- 尝试目录与稳定 fingerprint 目录隔离。
- 当前 generation 可原子提升；更旧 generation 不能覆盖较新的稳定产物，且旧尝试目录保留。
- 完整 `run_school()` 在 promotion fence 失败时不提升、不 ack、不发成功 task 事件，产物和最终 meta 留在 `.attempts/`。

`tests/test_queue.py` 的 dead-letter 用例改为在每次退避到期后重新 claim，符合“nack 释放租约后不能对 pending 行重复提交”的新状态机。

最终全量命令：

```powershell
python -X utf8 -B -m unittest discover -s tests -p "test_*.py"
```

结果：

```text
Ran 171 tests in 59.132s
OK (skipped=10, expected failures=1)
```

### 7.4 仍保留的边界

- 文件系统提升与 SQLite ack 不是跨系统分布式事务；当前用“短 promotion 宽限 + generation 比较 + 旧目录备份”缩小窗口。若提升后、ack 前进程崩溃，稳定目录可能已是完整产物而队列仍需重跑；下一次有效领取会通过稳定 complete meta 复用并 ack。
- 未传 `lease_token` 的兼容 API 仍只做 owner/有效期校验；所有当前生产路径均传 token，Leo 若直接调用队列 API 也应使用 claim 返回的 token。
- 本次仍未部署 227、未重启、未重投 dead、未重扫或调用真实模型。
