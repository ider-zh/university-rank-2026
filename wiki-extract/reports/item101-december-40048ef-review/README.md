# `40048ef` 补充离线复核证据

日期：2026-12-21  
对象：`wiki-gate-integration` 提交 `40048ef5d643b592ed8a6738471c511ade7aac00`

本轮按 Wikipedia handoff `msg_8947b28b9e85` 补做 normalize-compare、全量引文 offset/body hash 与判定/statement 漂移核验。全程只读离线，未抓取网页、未调用模型、未修改 Wikipedia 独占工作树。

## 结果

### 1. normalize-compare

输入：

- A：tom 分支 `out/tags/live-cases.jsonl`（5 条最小 live 样例）
- B：`reports/pilot-31-december/tag-records.jsonl`（93 条 pilot31）

结果见 `normalize-compare.json`：

- `matched=5`
- `differences=0`
- `conflicts=0`
- `only_in_a=0`
- `only_in_b=88`：pilot31 相对 5 条样例的覆盖增量，不是冲突。

### 2. 全量引文 offset 与正文哈希

使用 `scripts/verify_december_quotes.py` 在 227 封存 Wikipedia 缓存上核验。缓存根目录：

`/home/ider/.local/share/unirank/wiki-extract/pilot-v1/run/cache/wikipedia`

结果见 `quote-verification.json`：

- 缓存条目：41
- 被引修订：19 个唯一 `(language, revision_id)`
- 引文证据：59 条
- `exact_quote_at_offset=true`：59/59
- `body_sha256_match=true`：59/59
- 失败/缺失：0

按句级状态：positive 21、mention 32、ambiguous 6。  
按语言：en 28、zh 31。

同一引文可能被 985 与 211 两条标签记录复用，因此证据条数大于唯一修订数。

### 3. 判定、时期与 statement 漂移

对比 `reports/pilot-31-review/tag-report.json` 与 `reports/pilot-31-december/tag-report.json`，机器结果见 `record-drift.json`：

- 93 条记录：supported 16、unknown 77；dual_source 15、single_source 1、unknown 77。
- `decision`、`evidence_state`、`period`、`wikipedia_evidence` 字段变化：0。
- Wikidata `asserted`、`claims`、`property/object`、`snapshot_verified` 语义变化：0。
- 93 条记录的源实体或目标实体 `lastrevid`/快照版本随 `20261207` 投影更新；claim ID/rank/限定符等语义未漂移。
- `period_verified=false` 与 `publication_allowed=false` 保持不变。

### 4. text receipts

`text-receipts.json` 汇总：

- facts 31：`cli_text_checked=19`、`text_event_recorded_export_verified=2`、`session_export_recovered=10`。
- tags 11：`cli_text_checked=4`、`text_event_recorded_export_verified=3`、`session_export_recovered=4`。
- `cli_text_seen=false` 的 export-only 调用共 14 条；未被标记为原生 CLI text 事件。

## 复现

在 tom 工作树：

```powershell
python -B -m src.cli normalize-compare `
  --a out/tags/live-cases.jsonl `
  --b <wiki-gate-integration>\wiki-extract\reports\pilot-31-december\tag-records.jsonl
```

将 December JSONL 与 `scripts/verify_december_quotes.py` 复制到可访问 227 缓存的临时目录后：

```bash
python3 verify_december_quotes.py \
  --records tag-records.jsonl \
  --cache /home/ider/.local/share/unirank/wiki-extract/pilot-v1/run/cache/wikipedia \
  --out quote-verification.json
```

说明：首次远端命令误用 PowerShell 展开 `$HOME`，实际传入了不存在的 Windows 拼接路径，输出 `cache_entries=0`、59 条 cache miss；该失败结果已用上述绝对路径重跑覆盖，未改动任何输入记录或缓存。最终成功结果以本目录 `quote-verification.json` 为准。
