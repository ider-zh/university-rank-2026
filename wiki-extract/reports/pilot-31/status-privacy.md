# 事项 108 · wiki 状态事件离线脱敏验收

2026-12-18 在本地以联调版本 `9c748a8` 分别对 Jack `3402663`、`f9a5e25` 执行专项测试，两次均通过 10 项，未跳过。两版的事件契约相同，后者改用字节方式读取模块注册表。只读本地留存，未连接生产，未重跑院校。合成样例仅进入本地临时 HOME 或模拟传输函数。

## 白名单与结果

共有字段严格限定为 `v=1`、`module=wiki`、`kind`、`id`、`at`。时间为正 Unix 整秒，未来值拒绝。其余字段按下表限定。

| kind | 专有字段 | 稳定 ID 的输入 | 留存数 | 历史回执 |
|---|---|---|---:|---|
| heartbeat | active、backlog，整数 0 至 10⁹ | 采样秒 | 6 | 1 核验，5 过期跳过 |
| task | ok，布尔值 | 批次、主体键与任务类型 | 62 | 61 新收、1 重复，均核验 |
| usage | tokens，整数 0 至 10⁹ | 调用摘要 | 34 | 34 核验，合计 82,684 tokens |
| output | action 限 added 或 updated，count 可省略，默认 1，整数 1 至 1,000,000 | 北京日期、不可变批次、互斥分区和动作 | 2 | 2 核验，新增内部候选 105 条 |

- 104 条原始队列记录均通过 Schema、严格白名单、规范序列化、稳定 ID 重算及唯一性检查。6 条采样文件记录与队列一致，未重复计数。最长单条 155 字节。逐条按发送字节摘要关联本地回执，合计 98 条 accepted、1 条 duplicate 均有历史 verified，另 5 条 expired。此次未向接收端发起核验请求。
- ID 使用 Jack `event` 对稳定输入的 UTF-8 字节做 SHA-256，输出 64 位小写十六进制。相同逻辑事件重试沿用原时间及内容。摘要可关联，低熵输入可枚举，不能据此承诺匿名。队列未出现原始主体键、会话、身份、正文、提示和响应、错误详情或连接凭据字段。单条 JSON 上限 1024 字节。
- 自动上报只覆盖显式启用的授权批次。`STATUS_ENABLED=1` 使 `pilot.batch` 在抓取后启动每 30 秒采样，验收通过才封存事件。授权客户端还须配置受信 `STATUS_SSH` 并单独运行 `pilot.report`。它优先处理有效心跳，达到 120 秒跳过，任务每校事实与标签各一次，仅计有输入输出计量的新调用，按日分区统计新增和更新的候选，未计发布。每秒最多一次写入，失败退避，独立于业务进程。未装常驻服务，普通 CLI、离线回放和本次专项验收不会自动启动发送器。

## 专项测试与复现

原有 [test_pilot.StatusTests](../../tests/test_pilot.py) 中，`test_wire` 覆盖四类基础结构、原始标识及附加详情拒绝、未来时间与大小检查。`test_isolation`、`test_transport_enables_only_verified_receipts`、`test_day_split_retry_and_real_counts`、`test_successor_batch_changes` 分别检查隔离接收与去重、模拟断连及回执、跨日计量与重试、增量基线。

新增 [test_status_privacy](../../tests/test_status_privacy.py) 覆盖以下场景。

- `test_exact_fields_digest_and_retries` 核对四类精确字段、单条及聚合产出、摘要与重试字节一致性。
- `test_reject_sensitive_fields_and_values` 对四类及单条产出注入 14 种额外敏感字段，再将许可字段替换为敏感字符串，检查缺字段、跨模块及非法 ID。全部拒绝。
- `test_sender_byte_boundary` 模拟序列化填充，`test_receiver_byte_boundary` 以隔离 HOME 实测接收端。四类均接受 1024 字节，拒绝 1025 字节。
- `test_retained_pilot_privacy` 只读私有队列、同目录心跳文件和授权客户端既有回执，按批次材料重算四类 ID 并比对聚合结果。只输出汇总。缺少私有资料时省略 WIKI_AUDIT_OUTBOX，留存项会跳过。

在仓库根目录用 PowerShell 运行。WIKI_AUDIT_OUTBOX 应指向本机已授权保留的 status-outbox.jsonl。命令只导出本地 Git 契约，需 Python 3.10+ 和 jsonschema。

```powershell
$env:STATUS_ENABLED='0'
Remove-Item Env:STATUS_SSH -ErrorAction SilentlyContinue
$env:WIKI_AUDIT_OUTBOX=Read-Host '本机封存队列文件路径'
$dir=Join-Path $env:TEMP ('wiki-108-'+[guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $dir | Out-Null
Set-Location wiki-extract
foreach ($rev in @('3402663','f9a5e25')) {
  $dest=Join-Path $dir $rev
  New-Item -ItemType Directory -Path $dest | Out-Null
  git -C .. archive $rev -o "$dest/status.tar" backend/status/metrics.py backend/status/modules.json schemas/status-v1.json
  tar -xf "$dest/status.tar" -C $dest
  $env:PYTHONPATH="$dest;tests"
  Write-Output $rev
  python -X utf8 -B -m unittest -v test_pilot.StatusTests test_status_privacy
  if ($LASTEXITCODE -ne 0) {exit 1}
}
```
