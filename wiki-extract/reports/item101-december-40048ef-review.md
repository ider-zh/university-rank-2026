# Item101 `40048ef` 12 月投影与 F1/text 回执复核

日期：2026-12-21  
复核对象：`jack/wiki-gate-integration` 本地提交 `40048ef5d643b592ed8a6738471c511ade7aac00`  
复核方式：只读审查、离线测试、临时目录重放、229 清单哈希核验；未修改 Wikipedia 工作树，未 push，未调用模型或 live Wikipedia/Wikidata API。

## 结论

`40048ef` 的 item101 pilot31 增量在 tom 侧离线复核通过：

- 31 校 93 条记录仍为 **16 supported / 77 unknown**；证据状态为 **15 dual_source、1 single_source、77 unknown**。
- 与 `reports/pilot-31-review` 相比，`decision`、`evidence_state`、`period`、`wikipedia_evidence` 零变化；Wikidata 的 `asserted`、`claims`、`property/object`、`snapshot_verified` 语义字段零漂移。
- 16 条目标 claim ID、rank、空限定符判定保持稳定；源实体与目标实体 `lastrevid` 随 20261207 快照推进，属于快照版本变化。
- `python -B -m pilot.december` 重放到临时目录后，4 个机器产物与提交字节一致：`tag-records.jsonl`、`tag-report.json`、`tag-query.json`、`text-receipts.json`。
- 本工作树 `python -B -m unittest discover -s tests`：**49 passed，10 skipped**（跳过项为既有可选/网络相关测试）。Wikipedia 回报的 `3402663` 外部契约临时环境 48 项与 1 个私有 outbox skip 未在本轮另行抽取复跑。

## 20261207 快照与 raw_json

固定投影：`pilot/snapshot-20261207.json`

- `snapshot_id=20261207`，`scan_complete=true`，`publication_allowed=false`。
- 规范化 JSON SHA256 与 `src/live_tags.py:DECEMBER_PROJECTION` 一致：
  `5f6528b8e8afe080bb7e4377412a2a119af5ec98ec0f50cb86d450b6b6de51b2`。
- 229 源文件哈希与 `live/export_snapshot.py` 固定值一致：
  - `manifest.json`: `3931926d7c6d5a6dd863c6dd8bd7a83b111ca065986b1485c79a3cc7ebae6af1`
  - `completion-audit-20261219T005623.186544224Z/report.json`: `dcae8e0a4288b3eb36cf2b8fcdc0d548e28fef8044ebf71e5c8f4bdb94622747`
- 投影含 34 个实体、16 条目标 P463/P1416 claim；16 条 claim 的 `qualifiers` 均为空。
- references 按实体/claim 保存；仅 `Q178972$931B5759-1659-44B6-BA03-1A674637969F` 有 1 条非空参考（P143/P4656，指向英文维基修订 `851697206`），其余目标 claim 参考数组为空。参考资料未被误写成限定符或成员关系证据。

## F1 与 text 事件回执

F1 修复移除了中文句首校名后的逗号宽前瞻，并新增中英文逗号第二主体反例：

- `中国科学技术大学，北京大学是原211工程重点建设大学。` 不再判为第一主体 positive。
- `中国科学技术大学是原211工程重点建设大学。` 仍为 positive。
- pilot31 重放无判定/引文漂移，说明当前封存语料不依赖被移除的逗号插入写法。

text provenance 明确区分三类来源：

- `cli_text_checked`：CLI 文本事件与 session export 均可见且一致。
- `text_event_recorded_export_verified`：存在 text 事件并由导出校验。
- `session_export_recovered`：CLI 事件缺失，仅由已验证 session export 恢复，不伪造 CLI event。

42 个唯一 call 的统计为：

- facts 31：19 `cli_text_checked`、2 `text_event_recorded_export_verified`、10 `session_export_recovered`。
- tags 11：4 `cli_text_checked`、3 `text_event_recorded_export_verified`、4 `session_export_recovered`。
- 合计 14 个 call 未看到 CLI text chunk；`pilot.audit.text_receipt` 与 `tests/test_december.py` 会阻止把 export-only 恢复标记成 CLI 文本事件。

## 非阻塞限制

1. F1 当前是精度优先的严格边界：直接移除逗号前瞻后，“校名，简称/插入语，是……”这类合法插入句在没有额外子句边界解析前可能不被句首规则接受；当前 93 条封存语料无回归，未来如需支持应另做插入语/第二主体边界区分并补正反例。
2. `period_verified` 仍全部为 false；20261207 投影未把字典年份冒充 P580/P582 限定符。
3. `publication_allowed=false` 未改变；该快照与报告只能内部核验，不是公开发布授权。
4. 历史 session export 恢复不等同于原始 CLI text 事件；报告已保留来源差异。
5. 分支未 push，榜单、正式库、站点与发布指针未改动。

## 补充全量引文与正规化比对

按 Wikipedia 后续 handoff 再做两项核验，证据见 `reports/item101-december-40048ef-review/`：

- normalize-compare：5 条 live 样例 matched=5，differences/conflicts/only_in_a 均为 0；`only_in_b=88` 是 pilot31 覆盖增量。
- 227 封存缓存全量核验：59 条引文（positive 21、mention 32、ambiguous 6；19 个唯一修订）全部在记录 offset 精确命中，body SHA-256 全部一致，失败 0。
- 93 条 decision/evidence_state/period/Wikipedia evidence 与 Wikidata claim 语义字段零漂移；revision 随 20261207 快照推进。

## 建议

tom 侧接受 `40048ef` 作为 item101 内部联调/审计增量。是否推送、开 PR、继续扩大语料或补时期结构化证据，需负责人另行授权；在授权前保持本地与内部证据状态。
