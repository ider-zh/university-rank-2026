# 229 迁移工具与 Ava 操作顺序

在 229 的工具根目录运行 Python 3.13，使用 `python -B -m infra.unirank_migration.<模块>`。默认仅检查或打印 JSON。构建、固定 Research 批次和状态发布分别需要 `--apply`。割接与回滚同时需要 `--apply --yes-i-am-ava`。离线验收使用临时 HOME、TMPDIR、UNIRANK_DATA_ROOT、UNIRANK_ROSTER_ROOT 和 `STATUS_ENABLED=0`。unit 文件仅供审核，所有 timer 初装保持 disabled。

## 1　审查并构建两份副本

先准备两份独立且只读的 staging 输入，保持源 release 的目录名。以下示例中 `STAGE`、`GIT_DIR_POOL` 分别指向输入父目录和含 A 提交与祖先的 Git 目录。运行命令前检查路径。两个 release 的完整差异以预同步副本为准。

```bash
set -eu
umask 077
export STATUS_ENABLED=0
H=$HOME/.local/share/unirank/agent-250
W=$HOME/.local/share/unirank/wiki-extract
SEED=/data/unirank/releases/university-seeds
Q=$W/rank-full-20261207-r1/queue.db
A=151f22a6a4b6f69fe93481aa3bfb6a41fc508b56
B=infra.unirank_migration.build_releases
python -B -m "$B" --diff-check "$STAGE/4dd01ad8" "$STAGE/18511171" --report "$STAGE/domain-diff.json" --apply
python -B -m "$B" --source "$STAGE/4dd01ad8" --output "$H/releases" --release-id wiki-global-229 --pool-git-dir "$GIT_DIR_POOL" --pool-ref "$A"
python -B -m "$B" --source "$STAGE/18511171" --output "$H/releases" --release-id wiki-refresh-229 --pool-git-dir "$GIT_DIR_POOL" --pool-ref "$A"
```

核对报告中的 rosters、global_rank 差异和预览 overlay 的交集。默认按基线 `74c1c3e7220f241c1c0d6884b36e2f72f3aacca8` 至 A 的 Git 差异，从固定 commit 仅提取 backend 与 tests 的精确文件，遇到删除或链接停止。相交文件按整文件替换处理，有域特有逻辑时先逐文件合并审核。可重复指定 `--overlay backend/...` 限定完整清单。离线目录用 `--pool-src DIR --pool-commit 40位哈希 --overlay ...`，commit 由归档提供方确认。审完给两条构建命令追加 `--apply`，输出路径须为新目录。副本保留软链接，覆盖路径与 service.py 禁止间接写入。migration-release.json 的 contentSha256 为按相对路径排序的目录、文件 SHA256、链接目标 JSON 摘要，排除清单自身。

两份 service.py 只在 configure 清理前保存种子变量、清理后恢复，缺省为 `/data/unirank/releases/university-seeds`。共享 `UNIRANK_ROSTER_ROOT` 仍指向 `~/.local/share/unirank/rosters`，refresh 继续使用共享包。须有 A 的 read_seed_bundle、initialize_pool 和 remaining_pool_chunks。分别在两份输出目录用具备测试依赖的隔离 Python 跑：

```bash
python -m pytest -q tests/seed_pool_test.py tests/seed_pool_worker_test.py tests/research_selection_test.py tests/shared_rosters_test.py
```

## 2　路径、账本与状态入口

工具根为 `/data/unirank/tools`，其下包含 `infra/unirank_migration` 包（从仓库 `infra/unirank_migration` 原样复制）。229 的 `/data/unirank` 使用 /mnt/nvme2 卷，物理目录及挂载点均须预建。各 bind 用同一目录 inode 校验。首次准备时 cutover-plan 允许空挂载点，实际 mount 需要相应的 sudo -n 权限。重启前先核实挂载持久化。保留源端绝对路径，按预同步清单另行挂载队列引用的历史目录。

| /data/unirank/state 下目录 | /home/ider/.local/share 下 bind 目标 |
|---|---|
| wiki-global | unirank/wiki-extract/rank-full-20261207-r1 |
| wiki-refresh | unirank/wiki-extract/thousand-a0e30d |
| runtime | unirank/agent-250/runtime |
| rosters | unirank/rosters |
| status | unirank-status |

配置文件 `~/.config/opencode/opencode.jsonc` 使用 ider 所有的 0600 实文件。保留原 venv 的 `$H/venv/bin/python` 入口。runtime/identity、index/model-index.sqlite 和 harness/{wiki-global,wiki-refresh,news,campus}/turns.sqlite 必须来自同一停写窗口，禁止 bootstrap。预同步须包含非数据库文件、历史 artifact、共享 rosters、独立种子、refresh baseline/live 及 229 的 events.db 初始副本。先核对目标可覆盖并留存预同步备份。冻结其他 index 写入者、扫描计划、自动重启与回灌期间的异机调度，直至确认账本单写。news、campus 等共用索引的作业如仍需在 227 写入，必须先解决共享记账与回退方案。

### 状态桥

227 的 unirank-collect.service 实际执行 `/usr/bin/python3 /home/ider/project/unirank-status/collect.py`。collect.module 从 events.db 聚合北京时间当日任务、用量、产出和最近心跳，workflows 单独读取队列。检查的两个 infra/harness/cutover.py 相同，未发现改写 collect.py 或 41486 常量。限制位于 serve.ranked。种子分支仅接收 (39117,37509,1608) 或 (39118,37510,1608)，全局分支接收 41486。桥从 jobs 全表实算全局口径，保留实际失败、积压、小时用量。wiki 心跳的积压使用 worker 上报值。新种子池的独立进度见 pool.json 和 verify-after-cutover。refresh 按共享包批准交集读取 live/state/queue/queue.db、baseline/tag-records.jsonl、live/scan.json。

采用单一发布者，避免两个 timer 互相覆盖。经另行部署授权后，227 将同包放在 `~/project/unirank-migration/infra/unirank_migration`，仅采集服务使用模板 `unirank-collect.service.d/95-bridge.conf`。保留原 unit 的环境、路径和采集周期。229 使用其余模板，先确认 wiki-global 副本包含 backend.status.collect、workflows、research_monitor，必要时将桥的 PYTHONPATH 指向经核对的完整 A 归档。229 每 15 秒以只读连接采样，通过严格主机校验的 SSH 将 wiki、ranking、refresh 送至 227 的 --receive，校验后原子更新私有 wiki-229.json。227 --collector 调用原 collect.snapshot 和 save_snapshot，在同文件系统暂存，自检后最后替换 public/snapshot.json。动态标签以哈希配对，失败还原旧标签，固定 workflow-labels.json 沿用原件。容器一直读原挂载点。缺少 inbox 时走原采集，推送中断时保留采样时间，由 serve 判过期。回滚归档 inbox。保留只读、无入链、noindex 和 no-store。

```bash
python -B -m infra.unirank_migration.status_bridge --source-public "$STAGE/public"
python -B -m infra.unirank_migration.status_bridge --queue-db "$Q" --refresh "$W/thousand-a0e30d"
```

先用快照副本校验、再用本地队列预览。检查 227 采集器正常、229 独立采样成功和 SSH 入口就绪后再标记 bridgeReady。割接仅启动桥，长期 enable 由 Ava 决定。上线前按 docs/status-module.md 由集成负责人完成监控登记和漏接检查。当前仓库顶层目录契约会报 `Register tools`，注册表与既有测试在本分支范围之外。迁移工具复用原 wiki 事件和原采集器，禁止重复入账。

## 3　割接与回退

预同步报告使用下列 JSON 字段。id 每次唯一。minFreeBytes 根据最终快照、预同步备份和回灌空间填写。三个布尔值分别由 Ava 在预同步核对、其他记账者停写、状态接入核实后设置。social 默认 keep227，与 none 均保持现状。只有确认双机报告且明确保留 229 时，才填入已核实的同名 timer 清单并设置 socialApproved，传 `--social-action keep229`。可选 `--campus` 会停禁 227 的 discovery、stream timer 并停止对应服务，迁移数据与 229 启用另行审核。模板的北京 04:00 仅为待审时间，代理是 192.168.1.220。先核对 campus release、campus.enabled、campus.json 和代理。

```json
{"id":"window-001","ready":false,"sharedWritersFrozen":false,"bridgeReady":false,"minFreeBytes":10737418240,"socialApproved":false,"socialTimers":[]}
```

```bash
R=infra.unirank_migration.runbook
P=/data/unirank/config/presync.json
python -B -m "$R" precheck-229 --presync "$P"
python -B -m "$R" cutover-plan --presync "$P"
python -B -m "$R" rollback --presync "$P"
```

1. 核对 JSON 步骤、实时只读计数、SSH 和 TCP 227:5432、220:8899、220:13499。确认两份 unit 及 95-harness.conf 均已由授权人员准备，229 相关服务及 timer 全部 inactive。预检独立命令要求挂载已到位。
2. 仅在批准窗口由 Ava 给 cutover-plan 追加 `--apply --yes-i-am-ava`。先停 227，逐项核对 inactive、MainPID=0 和 worker/consumer/scan/cache 锁。Python SQLite backup API 与 .backup 等价，最终快照保存在 227 的 `~/.local/share/unirank-migration/<id>/final` 和 229 的 `/data/unirank/migration/<id>/final`。rsync 校验增量，核对 SHA256、quick_check 和 identity。安装 install_pool_schema，内部调用 sync_pool，再执行 pool_progress。保留 source.json、pool.json 和 installed.json。
3. 两个域链接各指向对应 release，agent-250/current 和 thousand-a0e30d/current 同指 wiki-refresh-229。先 verify 和复查源端指纹。为防重启抢跑，在启动 229 前禁用 227 原 worker，原文件与数据至少保留 48 小时。默认检查两域 `infra.harness.service check` 和一校可派输入。额外的 `--run-model-canary` 会在双确认执行时走一次真实 worker canary，可能产生费用，仅限单独批准。正常启动两域同样属于生产操作。通过启动检查才启动桥。
4. 执行 `python -B -m "$R" verify-after-cutover --presync "$P"`。核对 jobs=41486、inputs 不变、value 和 empty 分别不减、host.verify、历史路径、池表和视图成员。2026-12-30/31 对应 26285 和 `fb0aa1fd5f5dc6e7f000925078714648b1140090e954ef81cc5e70ab7304ed14`。2027-03-01 对应 26284 和 `95dfd9e416b5c5c7bd1149343298be42e601de23e839b701f87483076254f56f`。新期先按 A 的流程停派并同步，未知文件摘要需重新审核。
5. 失败即停，核实两机后使用输出的 rollback 命令，沿用同一报告和 campus 开关。229 先停 timer 与服务，核实 inactive、MainPID 和锁。未通过派单门或数据库与 WAL 指纹未变化时直接恢复 227。已有变化则先对 229 做一致备份，在回传副本恢复旧 DDL，另存 227 当前备份，回传资产与数据库，校验后再启 227。任一端仍活跃、227 发生独立写入、部分回灌或校验失败时保持停机并用留存快照离线对账。禁止绕过窗口标识或反复覆盖回灌目录。另行核对 campus 和 social 的单点计划。

## 4　Research

```bash
python -B -m infra.unirank_migration.research_pool_runner \
  --pool-ref-src "$H/releases/wiki-global-229" --model-runtime "$H/runtime" \
  --bundle "$SEED" --queue-db "$Q" --state-root /data/unirank/state/research \
  --completed-from /data/unirank/history/first20-20261228 --chunk-size 20 --max-chunks 1
```

先预览。加入 `--apply --max-chunks 1` 时每次最多固定一个新 selection.json，CLI 没有自动推理入口。全量预检 inputs 与 university_seeds，按文件顺序遇到已处理 QID 断开。批次真实路径使用 `chunks/chunk-<offset>-<size>`。锁住同一 state-root；已有 pin 经 validate 复核，保留原字节并跳过。换期另开 state-root，提供旧批次根。--completed-from 可重复，按 stored、selected、spec 摘要和 settlement 核对真实终态，已结算的 error 和 skipped 也防止自动重试。模拟、未知或缺失结算须先核账。历史回放需要与旧包匹配的 sources.json 和账本环境。网页回执在批内 web/<QID>，原件在 jobs/<QID>/web-ledger/raw，旧版 web-ledger/research.db 存在时复用批内旧目录。模型任务使用 model-ledger/research.db。

经预算和每批来源审核后，真实入口为 `python -m backend.agents.research.ranking ACTION [QID] --root BATCH`。设置 RESEARCH_QUEUE、UNIRANK_SEED_BUNDLE、原配套 UNIRANK_MODEL_INDEX 和 UNIRANK_MODEL_INDEX_ID。prepare 首次可传 --offset、--size，已有 pin 直接校验。initial → follow → supplement（固定 source-plan.json）→ 按需 recover → seal。sources.json 的 selectionSha256 与 entities 顺序必须对应本批。逐校 probe → infer QID --live → 有请求时 settle QID --receipts 后接经核实的脱敏凭据行 → prefix 检查已结算前缀。异常先对账，replay 仅回放。export 还需要 baseline.json，按需读取 corrections.json，产物在 exports/<摘要>。

engines.json 配置搜索引擎。推理由 inference 的 endpoint("RESEARCH") 和 agent.run 进入共享网关。A 仓库版本使用 RESEARCH_GATEWAY_URL、RESEARCH_GATEWAY_HOST、RESEARCH_GATEWAY_KEY；227 harness 源码限定 `http://192.168.1.220:13499/v1`，另支持独占 RESEARCH_GATEWAY_CONFIG 指向本人所有的 0600 NewAPI 配置。凭据由授权人员通过私有环境提供，避免混用或打印。8899 是 Wiki 服务口。历史批次实际注入方式未经确认。现有 sources.json 只覆盖对应旧批次，扩大推理前逐批准备审核产物。Research timer 保持 dry-run。

