# Issue 176 千校增量独立回归与验收 — 基线证据

- 基线提交：`24970c2 Backfill only missing profile fields on unchanged Wikipedia revisions`
- 独立分支：`ava/wiki-176-lock-acceptance`
- 独立工作树：`G:\Users\ider\orca\workspaces\university-rank-2026-orca-base\wiki-176-lock-acceptance`
- 测试文件：`wiki-extract/tests/test_176_lock_acceptance.py`
- 复跑脚本：`wiki-extract/scripts/verify_176_offline.sh`
- 约束执行：未修改生产实现；未 push/部署；未重启、重扫、重投死信或修改公开榜单；未调用真实模型；227 队列仅复制到 `/tmp` 分析并已清理临时副本。

## 1. 结论

在 `24970c2` 上新增 12 个离线用例：**11 个通过，1 个按预期失败（记录尚未实现的状态页对账契约）**。相关锁、队列、consumer、状态事件回归共 **68 个通过，其中 1 个预期失败**。

同一独立测试文件还被复制到 227 的 `/tmp`，以只读方式加载 `current -> v24970c2` 源码运行；结果同样为 12 个用例、`OK (expected failures=1)`。运行后删除了 `/tmp` 临时目录。

227 线上队列的隔离副本显示 **52 个 dead，其中 25 个是 `LockError`，并集中在两个锁持有者 PID/时间段**：

- PID `457877`：12 条，UTC `2026-12-21T21:58:10Z` 至 `2026-12-23T00:10:18Z`。
- PID `1196570`：13 条，UTC `2026-12-23T00:33:27Z` 至 `2026-12-23T03:58:18Z`。
- 其余 dead：profile validation 25、JSONDecodeError 1、AdapterError 1。

这与测试中的基线反例一致：**consumer/cache 锁竞争异常沿通用异常路径 `nack()`，消耗业务尝试次数，达到 `max_attempts=3` 后成为 dead。** 该证据只说明队列记录了锁竞争终态；不能仅凭错误文本判定锁竞争来自重复 consumer、人工一次性命令、scan/defer 重叠还是重启窗口，需要补丁侧结合 systemd 单元和命令审计进一步归因。

## 2. 覆盖矩阵

| 验收方向 | 用例 | 基线结果 |
|---|---|---|
| 退避任务不阻塞后续到期学校，无队头饥饿 | `test_backoff_does_not_starve_later_due_schools` | 通过 |
| 租约过期后旧 owner 的延迟 `ack/nack` 被 fencing | `test_expired_lease_is_fenced_against_late_owner_ack_and_nack` | 通过 |
| 消费中发现新修订时可按实际修订 ack，并更新 digest/last_revisions | `test_revision_found_during_discovery_can_complete_without_stale_rescan` | 通过 |
| DONE 后重复扫描不重复执行 | `test_repeated_scan_after_done_does_not_reexecute` | 通过 |
| 非锁 `MissingPage` 仍按业务失败重试并进入 dead | `test_non_lock_missing_page_failure_still_uses_business_retry_dead_letter` | 通过 |
| HTTP 429 / Retry-After 设置全局 throttle，且任务保持可重试 | `test_rate_limited_sets_retry_after_throttle_and_keeps_retryable` | 通过 |
| 锁等待异常当前会消耗 attempt，小预算下直接 dead | `test_lock_timeout_currently_consumes_business_attempts_and_can_dead_letter` | **基线反例，通过固化当前风险行为** |
| 8 个等待线程在慢持有者释放后全部进入临界区且无重叠 | `test_waiters_all_enter_critical_section_without_overlap_or_starvation` | 通过 |
| 慢 pipeline/model 阶段不长期持有共享 `cache.lock` | `test_slow_model_phase_does_not_retain_shared_cache_lock` | 通过 |
| 8 个并发连接争抢同一 pending 行时只有一个 claim 成功 | `test_only_one_worker_claims_one_pending_row` | 通过 |
| 同一 QID 新旧 run-meta 并存时，原始状态计数与 dead 队列不一致 | `test_raw_school_status_counts_historical_runs_and_hides_current_dead_attempt` | **基线反例，通过固化当前计数** |
| 状态页应区分“最近一次尝试”和“最近有效产物” | `test_status_page_should_expose_latest_attempt_separately_from_valid_artifact` | **expectedFailure：契约尚未实现** |

## 3. 已确认的实现契约

### 锁

- `BatchLock` 依赖 OS 文件锁：POSIX `flock(LOCK_EX|LOCK_NB)`，Windows `msvcrt.locking`。
- 锁由打开的 fd 持有；进程崩溃/退出后内核释放，不存在依赖 `stale_after` 的抢锁超时。
- 获取锁失败的一方不会关闭或删除持有者 fd；相同 owner 标识也不能重入或抢锁。
- `consumer.lock` 保护常驻消费主循环；`scan.lock` 保护扫描；`cache.lock` 只应保护共享缓存探测/短临界区。

### 队列、租约与重试

- `claim()` 使用 `BEGIN IMMEDIATE`，先恢复过期 leased，再按 `first_seen ASC` 取最早到期 pending。
- pending 退避时间写入 `lease_expires_at`；429 的 `Retry-After` 还会写全局 `throttle_until`。
- `ack/nack` 的 owner 条件可阻止旧 worker 修改新租约；旧 owner 的延迟 nack 不增加 attempts。
- live lease 未过期时，扫描不会覆盖正在处理的 payload；消费时发现的新修订可在成功 ack 时落为新的 `last_revisions/digest`。
- dead 行不会被相同 digest 的扫描复活；修订或抽取版本变化才允许重新入队。

### 状态页

- `_health()` 实时读取队列计数，并通过 `_school_status()` 聚合所有 `schools/*/*/run-meta.json`。
- `_latest_school_dirs()` 只选择校验成功的 complete 目录供 merge；它不是“最近一次尝试”投影。
- 因此，旧 complete 产物与新 failed/dead 尝试并存时，merge 可引用旧有效产物，而状态页原始计数同时显示 complete/failed，队列则显示 dead；三者回答的是不同问题，但当前缺少显式字段和对账说明。

## 4. 建议补丁复验重点（本提交不改实现）

1. **锁竞争与业务失败分账**：`LockError` 应进入独立的锁等待/抢占路径和指标，避免直接消耗页面解析、模型调用等业务 attempt；若设置上限，应明确“锁等待终态”与“业务 dead”不同错误码，避免 25 条线上锁死信与 profile validation dead 混在同一 dead 口径。
2. **两期/多进程锁归因**：记录 consumer lock 获取失败时的持有者 PID、启动时间、命令行、当前 owner 和等待耗时；区分常驻 consumer、一次性 `consume`、defer scan 与人工命令。
3. **租约生命周期**：当前没有租约代际 token 或续租心跳。同机 `consumer.lock` 可阻止第二个常驻 consumer，但租约超过 600 秒、人工绕开锁、多机共享目录或崩溃后旧进程未完全退出时仍需补丁侧给出明确 fencing/续租策略。
4. **修订漂移**：补一个“发现后、正文获取前修订变化”的确定性 adapter fake，断言不写缓存、不使用旧 pin、nack 后按新修订重试；本批已覆盖 ack 时携带更新修订，但未模拟正文获取瞬间变化。
5. **状态页对账**：增加 `latest_school_attempts` 与 `latest_valid_school_runs`（字段名可由实现统一），并让 dead/pending/done 与最近 run-meta、最近有效产物的差异可被脚本检测。
6. **中断恢复与重复推理**：补丁若引入续租、抢占或新的 attempt id，应增加 kill -9、SQLite 租约过期、旧 worker 延迟 ack/nack、缓存命中不重复付费调用的集成测试；本批仅验证队列 owner fencing、缓存临界区和既有 fixture 路径，不断言真实 OpenCode 调用幂等。

## 5. 复跑方式

本地工作树：

```powershell
cd G:\Users\ider\orca\workspaces\university-rank-2026-orca-base\wiki-176-lock-acceptance\wiki-extract
python -X utf8 -B -m unittest tests.test_176_lock_acceptance -v
```

相关回归：

```powershell
python -X utf8 -B -m unittest `
  tests.test_176_lock_acceptance `
  tests.test_queue_backoff `
  tests.test_launch_blockers `
  tests.test_round4_fixes `
  tests.test_consumer `
  tests.test_status_events `
  tests.test_status_localprod
```

227 只读源码临时目录方式（不写入 current/live）：

```bash
# 将单个测试文件放到 /tmp/issue176-acceptance/，然后：
cd ~/.local/share/unirank/wiki-extract/thousand-a0e30d/current
PYTHONPATH=. python3 -X utf8 -B /tmp/issue176-acceptance/test_176_lock_acceptance.py -v
```

## 6. 回退

本任务只新增测试、脚本和报告，不修改 `src/`。回退方式：

```bash
git revert <176-acceptance-commit>
# 或删除独立分支/工作树：
# git worktree remove ../wiki-176-lock-acceptance
# git branch -D ava/wiki-176-lock-acceptance
```

未 push、未部署，因此无生产回滚动作；227 `/tmp/issue176-acceptance` 临时副本已删除。

## 7. 原始输出

- `reports/issue-176-acceptance.txt`：12 个用例本地详细输出。
- `reports/issue-176-related.txt`：68 个相关回归输出。
- `reports/issue-176-linux.txt`：227 `v24970c2` 只读源码 + `/tmp` 测试输出。
- `reports/issue-176-prod-readonly-snapshot.txt`：227 队列隔离副本统计与时间范围。
