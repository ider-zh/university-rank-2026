# 分省院校线与专业线索引

只读消费 `gaokao-cn-20261219` 已验收的 2026 分区，产出 SQLite 索引、查询接口与静态快照。不采集、不改批次、不发布。

## 步骤

```powershell
$ROOT = $env:GAOKAO_ROOT
$DB   = ".cache\province-lines.sqlite3"

# 1. 建索引（约 3 分钟，565,845 行）
python backend/pipelines/admissions/province-lines/ingest.py --root $ROOT --db $DB --report .cache\province-lines-report.json

# 2. 独立对账（总量、31 省、抽样回读）
python backend/pipelines/admissions/province-lines/reconcile.py --db $DB --root $ROOT --out .cache\reconcile-2026.json

# 3. 起接口
python backend/pipelines/admissions/province-lines/serve.py --db $DB --port 8795

# 4. 静态导出给 Jack（dist/ 已 gitignore）
python backend/pipelines/admissions/province-lines/export.py --db $DB --out dist\province-lines

# 5. 状态事件（默认干跑，只有 STATUS_ENABLED=1 且 STATUS_CMD 才发送）
python backend/pipelines/admissions/province-lines/status.py --db $DB --ok --out .cache\status-2026.jsonl
```

契约测试：`python -m unittest tests.province-lines.test_ingest`

## 规则

- 只读 `accepted-2026.paths`，逐文件核对 `accepted-2026.sha256`。
- `unstable` 分区只读 `repair/rows.jsonl`，要求 `repair.json` 为 `complete` 且 `unique == original_num_found`；否则跳过并计数。
- 三种粒度分开：`school` / `group` / `major`；专业线缺失时不用院校线或组线填充。
- 缺值保持 `null` 与来源状态，不补零；校区只认来源独立字段。
- 趋势只用真实存在的年份，断年列在 `gaps`，不插值。
- QID 映射缺失时 `qid=null`，`/v1/unmapped` 全量列出；拿到映射用 `--qid-map` 重跑即可。

接口字段与示例见 [docs/province-lines-api.md](../../docs/province-lines-api.md)，数据结论见 [reports/province-lines-2026.md](../../reports/province-lines-2026.md)。

## 边界

不推送、不改线上、不改 `accepted-2026.*`、不写批次目录、不发布。发布由 Jack 执行。
