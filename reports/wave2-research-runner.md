# 229 Research 批次推理实测

2026-12-31 北京时间，分支 `ava/unirank-wave2-research`，基线 `5ac406749473f93a030684a1a1ec58f2f3764d3e`。仅在 229 隔离目录实测，未安装、启用或启动生产单元。03:55 检查到用户目录已有 03:05 的同名单元，service 和 timer 均为 inactive，timer 为 disabled。生产工具目录尚无新 runner，正式状态根尚未创建。

## 实测结论

03:44:24 至 03:53:34，网关 `http://192.168.1.220:13499/v1`，模型 `qwen4-35b-a3b`，并发 1。两校均取得 `simulated=false` 的 completed 回执。错误 0 校，跳过 0 校，4 次调用全部结算。批内耗时 548.673 秒，进程总耗时 550.726 秒。

| QID | 原件 / 片段 | 模型调用 | 输入 tokens | 输出 tokens | 合计 | 返回候选行 | 校耗时（秒） |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Q1074084 | 5 / 12 | 2 | 8,801 | 3,760 | 12,561 | 9 | 311.069 |
| Q1074097 | 5 / 16 | 2 | 10,591 | 2,650 | 13,241 | 13 | 237.299 |

- 从新池选取相邻两所带中文官网且无历史回执的学校，使用零基 offset 832、size 2。首批允许小于 20 校。正式模板保留 offset 0。
- 批目录为 `/data/unirank/state/research-smoke-wave2/chunks/chunk-000832-000002`。selectionSha256 为 `9295def88c08e93c383f1b5da2e0511535ff6a4bcab7f3fda61a1263b5933c64`。
- 每校 `jobs/<QID>/attempts/0001/` 有两组 post、headers、usage、response，一次 tool，以及 manifest、packet、receipt。逐校经 `inference.stored` 校验 `runs/<QID>.json`，经 `inference.settlement` 校验 `metered/<QID>.json` 和模型账本。各校 quota 为 471038、496538，`inference.reserve` 复算为 967576。
- `/data/unirank/code/wave2-research/runtime-test/index/model-index.sqlite` 通过 SQLite 在线 backup 生成，复制配对 identity，核对 index_identity，quick_check 为 ok。按这 4 个请求摘要只读查询，副本有 4 条完整明细，线上共享索引命中 0 条。保留副本用于核验，不回灌线上。
- 实测过程中补齐了心跳、异常记录和待结算续跑逻辑。最终版在原批次下复核两个终态，均为 reused，连续结算前缀为 2，pending 为 false。所有 attempt 文件摘要未变。重跑 dry-run 选中 offset 834，未再发送模型请求。
- 产物保留在批目录，候选行尚未执行发布审核或 export。未改 PG、S3、API 或线上服务配置。

## 路径和接口

229 的 `wiki-global-229/backend/agents/research/ranking` 只有 selection.py 与 __main__.py。使用 `/data/unirank/code/integration-src` 提供完整 backend，wiki release 在 PYTHONPATH 中排第二。生产解释器为 `/home/ider/.local/share/unirank/agent-250/venv/bin/python`，Python 3.14.2，agent.environment 和技能摘要校验通过。Pydantic AI 通过 HTTP 直连，模型调用无需 opencode 进程。该版本 gateway 读取 URL、HOST、KEY 三项环境变量。runner 校验私有配置的属主、权限、模型、provider 和固定内网地址，在进程内设置这三项和 RESEARCH_GATEWAY_CONFIG。异常摘要只保留类别或受限状态码。

1. 全量只读预检队列，以 QID 排除历史终态，按原文件连续区间切分。独占池锁内使用 `selection.pin(verify=True)`。批次内部再持有 stage.lock，单账本串行执行。
2. 旧 `sources.LOOKUPS` 仅绑定首 20 校，其 selectionSha256 以 `4689b8a6` 开头。新批使用真实 pin 中的校名、语言、主体范围，交给 `sources.validate_sources` 校验后固定为批内 `source-plan.json`。补充 URL 列表为空。未改写 sources.json 或替换模块全局量。
3. 按校依次执行 website_plan 初取、link_plan 跟进、extra_steps 别名补检，均走 `acquire.acquire`。两校各取得 8 条成功网页回执，未触发解析恢复。用 `evidence.plans`、`evidence.packet`、`freeze.bound` 逐项复核路线、原文摘要和片段。无可读片段由 Research 自身产生 skipped 回执。
4. 运行前验证 agent.skill 和 agent.environment，固定 checks/runtime.json。高层 seal、probe、infer、settle 和 settled_prefix 都直接或间接绑定旧 LOOKUPS。新批使用接受显式参数的 `inference.specification` 和 `inference.execute(..., live=True)`。由原生执行器完成 reserve、claim、dispatch、工具调用与回执投影。使用 [New API 令牌日志接口](https://github.com/QuantumNous/new-api/blob/main/router/api-router.go) 按请求摘要匹配同一模型、非流式消费记录，校验 checked_meter 后调用 commit_meter。只落盘匹配记录的脱敏字段。
5. 摘要中的 settled_prefix 由 runner 按原顺序累计通过 spec、stored、非模拟终态、settlement 及跨校账单去重校验的连续学校数。原生旧批 prefix/export 命令仍限定旧计划。终态 error、skipped 和 completed 均不重投。待核账时保留 pending，后续触发优先核账，账单超出网关近期记录窗口或 execution_unknown 需人工核对。普通单校异常记录在 runner.json 与 incident-log，继续后校。
6. 复用已注册的 research 模块及 Store 心跳、任务和模型用量 outbox。隔离测试设置 STATUS_ENABLED=0。线上状态接收和展示未在本次演练中切换。

## 历史去重和在役服务

历史目录位于 `/data/unirank/state/research/ranking-v2/`，扫描 runs 并通过 stored 读取终态。旧版没有 simulated 字段的真实回执保留，另对全部带请求的历史回执核对本地 metered 摘要和 checked_meter。读取过程未在旧目录创建锁，也未按新期次校验旧 selection。

| 目录 | completed | error | skipped | 排除数 |
| --- | --- | --- | --- | --- |
| first20-20261228 | 10 | 4 | 6 | 20 |
| pai-live-86e92ea-20261228 | 13 | 1 | 6 | 20 |

并集 20，新池 26,285，交集 18，按这两份历史还剩 26,267 校。只读报告为 `/data/unirank/exchange/reports/research-historical-completed.json`，权限 0400。正式模板只引用上述历史目录。隔离冒烟的两校若需排除，可在割接时将已核验并保留的冒烟批目录追加至 --completed-history。

| 北京时间 | ranking-full / wiki-extract | 全量 value / empty / failed | refresh done / dead |
| --- | --- | --- | --- |
| 03:44:24 | active / active | 10392 / 4859 / 302 | 861 / 109 |
| 03:47:02 | active / active | 10392 / 4859 / 302 | 861 / 109 |
| 03:51:39 | active / active | 10392 / 4859 / 304 | 861 / 109 |
| 03:53:34 | active / active | 10392 / 4859 / 304 | 861 / 109 |

两服务均持续 active，value 持平。冒烟期间全量队列 failed 增加 2。03:16 起已反复出现 AdapterError，日志栈指向 get_wikidata → _get，release 的 adapters.py 第 253 行对应站点链接接口 HTTP 错误。Ava 已确认 220 WikiGate 拒绝 229 源 IP，已通过 18899 隧道处理，与 Research 冒烟无关。03:57:07 复查两服务仍 active，value 10392、failed 305，另见 4 条 awaiting_settlement。Wiki 产出恢复由 Ava 继续验证。

两校共 16 条网页回执均成功，保留本次直连配置。03:57:07 确认 Ava 提供的 unirank-wiki-proxy-tunnel.service 为 active。若后续官网出现连接超时，remote_web 会为子进程重建环境，可用 RESEARCH_PROXY_PROFILE 指定属主私有的 0600 配置，WIKI_HTTPS_PROXY 指向带认证的 127.0.0.1:17890，RESEARCH_PROXY_HOST 设为 127.0.0.1，NO_PROXY 保留内网段。只对采集器允许的连接错误回退。网关推理和对账 HTTP 客户端均禁用环境代理。本次未测试代理回退。

## 验收与 Ava 安装清单

- 在 229 隔离目录用 UniDataPipeline venv 执行 `python -m pytest -q tests/research_live_runner_test.py tests/migration_tools_test.py tests/research_selection_test.py`，44 项通过，其中新 runner 11 项。生产 venv 从 integration-src 工作目录执行 unittest discover，测试目录指向隔离 tests，`harness*_test.py` 26 项、`research_[aprsw]*_test.py` 72 项通过，后者包含上述 selection 用例。
- 本地 `npm run contracts:check` 核对 5 份契约，安装根依赖后 `node --test tests/status-contract.test.mjs tests/status-campus-contract.test.mjs` 8 项通过，`python -m unittest discover -s tests -p "status*_test.py"` 77 项通过。未跑全仓前端构建或浏览器测试。
- 实测命令在 `/data/unirank/code/wave2-research` 使用下列环境。仅记录已执行的冒烟，同一状态根再次 apply 会选下一批。

```bash
export PYTHONPATH=/data/unirank/code/wave2-research:/data/unirank/code/integration-src:/data/unirank/runtime/agent-250/releases/wiki-global-229
export RESEARCH_MOLI=/data/unirank/code/wave2-research/moli STATUS_ENABLED=0
/home/ider/.local/share/unirank/agent-250/venv/bin/python -B -m infra.unirank_migration.research_live_runner --apply \
  --bundle /data/unirank/releases/university-seeds --queue-db /data/unirank/state/wiki-global/queue.db \
  --state-root /data/unirank/state/research-smoke-wave2 --model-runtime /data/unirank/code/wave2-research/runtime-test \
  --completed-history /data/unirank/state/research/ranking-v2/{first20-20261228,pai-live-86e92ea-20261228} \
  --chunk-size 2 --max-chunks 1 --concurrency 1 --offset 832
```

1. 核查 Wiki 读取失败和积压，确认状态接收链路及 Research outbox 投递安排。核对生产解释器、integration-src、网关文件 0600、共享索引及 identity。229 原先缺 moli。已在隔离目录验证来自 227 的 moli 1.1.36，SHA-256 为 `3152adab859a810e8d3bef20656ad5f3f350794ad14bac3c03ecbc8cfbb0b4a2`。由 Ava 审核后安装到 `/home/ider/.local/bin/moli`。
2. 仅增量放入 runner 到 `/data/unirank/tools/infra/unirank_migration/`，保留已有 common.py 和 research_pool_runner.py。正式状态根为 `/data/unirank/state/research-pool`，使用共享 runtime。先按 service 的环境和参数替换为 --dry-run。隔离预演 offset 0、size 20 的摘要为 `c4cef9e1f6f1056bfd3fb915f41b4a4ea8ee11732cfd7d48e84d0269680fea48`。
3. 当前模板已通过 `systemd-analyze --user verify`。由 Ava 备份已有配置，将两个 unit 安装到 `~/.config/systemd/user/`，执行 `systemctl --user daemon-reload`，审核后 `systemctl --user enable --now unirank-research-pool.timer`。开机十分钟后首次触发，此后每批结束等五分钟。服务超时两小时。
4. 首批检查 journal、runner.json、metered、共享索引及 Wiki 队列。如需暂停，执行 `systemctl --user disable --now unirank-research-pool.timer`，让在途批次完成，保留批目录和账本供对账。
