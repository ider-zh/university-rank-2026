# UniRank Research Agent P0

预算研究支持[公开摘要和二手汇总表候选](research-scu-public.md)，按原始口径分别保留。校方原件只用于确认官方证据等级。OpenCode 运行时验收和单个公开数值是否可交付分别判断。

[Research 网络技能、站点矩阵与 227 验收](research-web.md)覆盖独立 web 子命令和预算适配器共用的读取路径。网络技能可离开模型单独使用。

2026-12-25 续接结果见 [OpenCode 单校验收](research-model-gate.md)。正式模型验收超时，25 校双年度未启动。下文回环测试仅覆盖协议。

模型调用超时、调用中断或旧版 runtime-unavailable 进入[待对账状态](research-reconciliation.md)。只读检查使用 `python -m backend.research --root .cache/ur/real pending`。待对账记录不按普通失败复用，不因租约过期自动重试，不得通过更换批次或工作根重投。

本地 Python 批处理，代码位于 [backend/research](../backend/research)。[227 实测与预算证据](research-moli-227.md)记录来源链、边界和结果。入口仅写指定本机工作目录及隔离临时目录，无生产库、发布、网页回写或重跑现有采集的命令。

## 本机运行

在仓库根目录使用独立 Python 3.10+ 环境，实测 Windows、Python 3.14、Node 24。脚本不加载 .env。按 [.env.example](../backend/research/.env.example) 在进程外注入所需变量。以下为 PowerShell。

```powershell
python -m pip install -r backend/research/requirements.txt
$env:PYTHONUTF8='1'
$env:RESEARCH_SSH='192.168.1.227'
python -m backend.research budget --live
python -m backend.research budget --live
Get-Content .cache/research/schools/Q263932/candidates.json -Encoding utf8
Get-Content .cache/research/schools/Q3338511/candidates.json -Encoding utf8
$sha=(Get-Content backend/research/zcmu.json -Raw -Encoding utf8 | ConvertFrom-Json).sha256
python -m backend.research budget --pdf ".cache/research/raw/$sha"
python -m backend.research receive data/gaokao-cn/versions/v1-2026-batch1/admission_lines.jsonl --admissions --qid Q263932
python -m backend.research project
```

可将校方下载原件直接传给 --pdf，离线无需 SSH。--root 和 --catalog 放在子命令前，默认根 .cache/research，默认目录表为 data/gaokao-cn/inventory-229/gaokao_links_refactored_2025.csv，列 qid、title。此表覆盖本例 2450 个 QID，不代表全部在榜高校。使用新目录表时另建工作根。首样本的 [固定计划](../backend/research/zcmu.json) 由操作者审阅，包含校方同域目录、公告、附件 URL 和预先实测的原件 SHA-256。每次在线执行都验证目录和附件的链接文字、目标地址与字节摘要。摘要变动保留新原件并标记 document-changed，由人复核新版本后更新计划。新学校需配置可信计划和支持的版式。固定计划中的新闻和公告入口由人工选定。中文搜索摘要满足明确校名、年度、预算字段和金额单位时，search_candidates 单列未核原文候选。

### 任务和持久目录

- SQLite research.db 保存任务规格、尝试次数、结果、事实历史、公共收件和指标发件箱。一次性进程串行，每校、计划、批次、模式、角色等确定逻辑任务，导入另含文件摘要和过滤条件。--batch 默认为 v1。终态重放只重建投影，不再请求远端或重复记账。若需复验终态错误，显式指定新批次。仅限本模块本地任务。
- 事务内领取 600 秒租约，活动租约返回 busy。模型派发前崩溃可接管过期任务，旧令牌不能提交。模型派发后缺少结果则转人工对账。事实、收件、终态和相应变更事件原子入库，原件可能先入 raw。未实现工具调用级断点和长期续租。
- raw/<SHA-256> 跨校去重存 PDF 字节、新闻定位段。schools/<QID>/candidates.json 为全部版本，memory.json 为按年最近 8 项官方核验值及引用。project 可从库重建有候选的目录和 review.json。候选只追加，来源、指标、统计对象、年份、QID 确定版本序列。ID 由来源和完整事实生成，完全相同的记录幂等。网页指令、全文、URL、模型回答与导入自由文本均不进入记忆。再次运行带模型的不同批次会读取该校记忆。
- 角色权限见 [roles.json](../backend/research/roles.json)。budget 经注册表调用搜索、动态浏览、下载、提取和可选复核。public、donations 可收件，后者限制为捐赠收入。官方同年同校正文和双表一致才生成 budget_total。新闻 budget_income 保留原单位与精度。捐赠 not_observed 代表未观察到，缺项不赋零。低优先级来源失败进 issues，保留已核验结果。仅新闻或明确搜索摘要可用时 state=candidate，budget_total=not_observed 且记录校方抓取问题。仅有不完整搜索线索则为 lead，全部执行失败时为 error，退出 1。PDF 文本缺失、版式不支持和表格冲突均属待处理的提取错误。

### 公共收件

`python -m backend.research receive input.jsonl` 接受每行一个内部 v1 输入对象。字段严格限定如下，可用 [实测输出](../reports/research-227-20261225/candidates.json) 选取这八项再输入。系统生成的 source、state、schema、id、created、version 不能由提交者指定。

| 字段 | 要求 |
|---|---|
| qid、name | 已知 QID 可给空校名，缺 QID 用 null 并给目录中的准确校名。两者并存须一致 |
| metric、scope | budget_total、budget_income、donation_income、admission_cutoff 之一和明确统计对象。投档线适配器依次保留省份、校区、批次、科类、选科要求、专业组、招生类型、线类型 |
| year、value、unit | 统计年份整数、非负十进制字符串和原单位。现阶段货币为人民币元、万元、亿元，分数用分 |
| evidence | url 为公开 HTTPS，sha256 为证据摘要，pages 为物理页码数组，HTML 用空数组，locator 为可查位置 |

导入只接收候选，未自动重新下载外部证据。--admissions 从既有 JSONL 筛精确 QID、数值明确且无冲突的投档线。--qid 可限制范围。格式错误整批回滚，冲突、未知和歧义项单独进入 review.json。审核人员可执行 `python -m backend.research resolve ITEM_ID QID` 从同名候选中选一，未知或冲突需人工订正后重新提交，旧记录保留。--role donations 支持捐赠收件，自动发现捐赠未实现。

## 资源、权限和部署顺序

| 资源 | P0 配置 |
|---|---|
| 运行目录 | 独立低权限账号，工作根本地可写、仅操作者可读，源代码、目录表和计划只读。限制到 1 个工作进程，预留独立临时目录。PDF ≤16 MiB、≤100 页，部署前应另加 OS 级 CPU、内存和文件系统限制 |
| moli | 复用已授权 SSH 和 known_hosts，远端需 timeout、python3、curl 和 ~/.local/bin/moli。浏览传输 10 秒，PDF 传输 42 秒，连接 4 秒，SSH 125 秒。预算限定指定计划和固定引擎，web 角色可读取经审阅的公开 HTTPS 地址，模型无抓取权限。代理解析、跳转和子资源仍需出口策略。详见[网络边界](research-web.md) |
| OpenCode | 默认关闭，budget 增加 --opencode 才运行。使用可信本地 v1 可执行文件绝对路径、provider/model、只读提供方配置文件绝对路径，配置只含已授权提供方。单次 90 秒，独立 HOME、--pure、全工具 deny、禁分享。仅接收结构化校验值与页码及有限记忆，返回 accept 或 review。复核意见写任务结果，不改变候选或触发发布。未知事件和运行错误进入 issues |
| 监控 | 已按 [status 模板](status-module.md) 注册 research，复用 metrics.event、validate，采样开始、每 30 秒及结束，按秒去重。记录积压、执行数、终态、增改和明确用量。默认仅本地 outbox。独立 flush 命令只在 STATUS_ENABLED=1 且已设置 STATUS_SSH 后发送，优先心跳、每秒一条、退避重试原事件。测试工作根禁止用于线上发送 |

如后续获准上线，先核对接收端、适配器版本和时钟，备份现有注册表、接收端与静态资源，部署接收端及三语只读状态页，再部署独立工作根和受限发送账号。用单独调度串行执行 flush，核对首条真实事件及 --verify、北京时间跨日、过期心跳、当日与累计，检查禁索引、无入链、无身份信息。故障时停用本模块调度和发送，保留本地库与原件，恢复先前注册表及资源版本。本次未部署、发送生产指标或变更线上服务。

## 验收

```powershell
$env:RESEARCH_TEST_PDF=".cache/research/raw/$sha"
# 已设置 RESEARCH_OPENCODE 指向本机 OpenCode 1.19.6 时启用回环测试
$env:RESEARCH_SMOKE='1'
python -m unittest discover -s tests -p 'research*_test.py' -v
python -m unittest discover -s tests -p 'status*_test.py'
node --test tests/status*.test.mjs
python backend/status/check_dist.py public
python backend/status/check_page.py --fixture --chrome
```

Node 测试依赖仓库 npm 依赖。页面检查使用 Python Playwright 与本机 Chrome。未配置实物 PDF 或本机 CLI 时对应测试跳过。2026-12-25 本机启用两项实测，研究 10 项、状态 Python 68 项和 Node 7 项均通过。5147 个 public 文件通过隔离检查。三语状态卡片在 1440、390、320 px 下通过本地夹具、刷新与断网检查。测试未触发生产业务。

## 后续路线和未实现项

1. **25 校双年度**。确定 25 校覆盖清单、2025 与 2026 年 50 个校年任务，先人工建金标准。分别评估官方 PDF 找回、正文和表格一致率、证据定位、新闻候选、缺项和执行异常。补充资料发现和通用版式插件、扫描件 OCR、跨年口径识别、捐赠收入与基金余额分类。保留每次更正的证据链。
2. **跨国**。引入权威全球 QID 别名和校区映射，增加多语名称、财政年度区间、币种、数量级、合并范围和审计口径。按国家抽样复核，原币和换算分列。尚未支持国际统一比较。
3. **千校**。从 50 校年复核结果确定吞吐和资源预算。按学校及域名分片，限速、租约续期、调用级缓存、退避和死信、增量索引替代全量目录重建，模拟掉线与重放，验证跨进程去重。当前为单机短任务，无分布式调度。
4. **Research 和 status**。基础事件与三语状态卡已在分支接入，待真实授权环境核对采集器、受限发送、状态汇总及回滚。另建内部证据审阅、冲突处理与候选批准流程，完成真实模型质量评测、授权检查、正式 Research 接口及三语发布门禁后再考虑进生产。无线上 Research 页面、生产导入或自动发布。
