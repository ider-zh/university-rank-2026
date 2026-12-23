2026-12-21 按负责人 e1233“主动推进这个事项”，先解除可独立核验的 229 快照阻塞：已对完整 `20261207` 快照完成 pilot31 只读 claim/revision 对齐。tom 本地提交 `ea05219`，未 push，未修改 `jack/wiki-gate-integration`，未发起 live 请求或模型调用。

结果：

1. 229 `/mnt/nvme1/wikidata-research/full-20261207` 已 `scan_complete=true`，完成审计 `status=passed`，源 dump sha256 为 `3b7e02fd4160e06d3246330c836f3d6c3a7d8b89933a792c1af8c88f4e836ab7`；`publication_allowed=false`，只能作内部核验。
2. pilot31 共 93 条：旧记录中 16 条 asserted claim 在新快照全部按原 `statement_id`、normal rank、`qualifier_property_count=0` 命中；其余 77 条仍无 P463/P1416 目标 claim。未新增/消失/漂移 claim ID。
3. 源实体与 985 目标实体 `lastrevid` 已从 20261026 推进到 20261207；211/Ivy 目标实体 revision 未变。claim ID 稳定不代表实体内容未变，报告保留了新旧 revision 对照。
4. 对账只读取 statements/entities Parquet；零 qualifier count 可等价支持本批空 qualifier 判定，但若未来出现非零计数仍需解析 `raw_json` 的完整 qualifiers/references。
5. 未改动任何 `decision`、`evidence_state`、Wikipedia quote/offset/sha256 或时期结论；`period_verified` 仍为 false。本分支 49/49 测试通过。

仍待 Wikipedia 联调侧处理：把 20261207 完整快照投影接入 `jack/wiki-gate-integration` 的 snapshot gate；F1 中文第二主体边界硬化与反例测试；事实调用 text 事件漏报的 export 修补。tom 不直接改该独占分支。完整查询、机器结果和复现命令见附件及 `reports/item101-229-snapshot-20261207/`。
