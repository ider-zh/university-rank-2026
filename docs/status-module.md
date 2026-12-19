# UniRank 指标 v1 · 开发模板

本地复用 backend/status/metrics.py，Python 3.10+ 标准库。模块注册表为 backend/status/modules.json。Wikipedia 使用 wiki，tom 的数据任务使用 pipeline，Win Assistant 使用 gaokao。其他模块在表中声明独立英文代号、实际目录 path、mode 为 events，并在页面加入经审核的展示名。已有采集使用 snapshot。每个新模块放在 backend 或 scripts 的独立一级目录，注册时将示例目录换成实际路径。既有模块内部新增独立常驻任务也需单独注册。

```python
from backend.status.metrics import event
import json, os, subprocess, time

def emit(item):
    subprocess.run(["ssh", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes",
                    os.environ["STATUS_SSH"], "python3 ~/project/unirank-status/metrics.py"],
                   input=json.dumps(item), text=True, timeout=8, check=True)

def report(module, run_id, completed_s, success, pending, running):
    now = int(time.time())
    emit(event(module, "heartbeat", now, at=now, active=running, backlog=pending))
    emit(event(module, "task", run_id, at=completed_s, ok=success))
```

STATUS_SSH 使用已有受信采集机 SSH 别名。只为已授权作业配置，优先使用受限命令。采集机本地也可直接将一个 JSON 对象送入上述 Python 命令的标准输入。无公网写入口。异步隔离上报，失败在监控侧重试同一事件，复用原时间和 ID。退出码 0 含已收录的重复事件。心跳独立每 30 秒一次，120 秒过期。上报前先与维护者核对注册表和接收端版本。

每条最多 1024 字节，字段严格按 schemas/status-v1.json。at 为发生时的 Unix 整秒，北京时间切日。id 是适配器计算的 SHA-256 小写摘要。按模块、类型、摘要首次入账，重放不累计。禁止传文本详情、模型输入输出、身份信息、外部标识原文或连接参数。

- heartbeat 使用采样秒为稳定 ID，active 为执行中任务数，backlog 为待执行任务数。
- task 每个逻辑任务最终结果一次，稳定 ID 为批次和任务的组合，ok 为布尔值。成功率分母为当日已完成任务。
- `event(module, "usage", call_id, at=finished_s, tokens=n)` 仅上报计量明确的调用，合计输入与输出。模块独立展示，网关汇总只使用网关记录。
- `event(module, "output", change_id, at=written_s, action="added")` 每次新增或修改一条记录上报一笔，修改用 updated。稳定 ID 为业务主键和变更版本的组合。

批量写入推荐按北京时间自然日、不可变导入批次、稳定分区、action 聚合。示例 `event(module, "output", f"{day}:{batch}:{partition}:{action}", at=commit_s, action=action, count=affected)`。count 为该分区实际变更去重行数，范围 1 至 1000000，省略为 1。无变更跳过。跨日拆分，多个分区互斥。重试沿用原分区，逐条和聚合二选一。无用量来源省略 usage。建议每模块串行每秒最多一次，失败指数退避，优先心跳。由调用方以 STATUS_ENABLED=1 显式开启，未配置时跳过，隔离业务失败。接收端使用 SSH 已有权限，无独立速率保证。两端校时，拒绝未来时间。

## 上线检查

所有检出均检查 wiki、pipeline、gaokao 的 events 注册、路径唯一性及现有 backend、scripts 子目录的漏接情况。仅当 backend/news、scripts/news、scripts/campus 同时存在时，另检查顶层目录和全部 snapshot 路径。顶层 data/ 为本地输出目录，跳过扫描和注册。

wiki-extract/ 与 scripts/wiki 使用同一 wiki 注册和业务 ID。上报后将同一份 JSON 再交给 `python3 ~/project/unirank-status/metrics.py --verify`，只读比对已提交对象，核对通过输出 verified。首次写入返回 accepted，重复返回 duplicate。使用隔离 HOME 做模拟测试，线上只发送真实事件。

1. 确认注册、展示名、实际目录、权限与时钟。运行 node --test tests/status*.test.mjs 和 python -m unittest discover -s tests -p "status*_test.py"。
2. 在隔离库重放同一任务、跨日事件、过期心跳和非法字段，确认拒绝未知字段、无重复、无敏感信息。
3. 备份现有配置，先部署接收端与注册表，再启用作业。对账当日、累计、最后成功与失败计数。未接入和过期状态须可辨。
4. 复查页面与 API 访问控制、只读、禁索引、无入链、刷新及原站回归。保存版本、前一部署和回滚步骤。
