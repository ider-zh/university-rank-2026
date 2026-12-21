item101 的 229 快照阻塞已有可接入结果：完整 `20261207` 快照已 `scan_complete=true` 且完成审计 passed，但 `publication_allowed=false`，只能内部核验。

我在 tom 分支提交 `ea05219`（未 push），对 pilot31 全部 93 条做了只读对账：16 条 asserted claim 的 statement_id、normal rank 和零 qualifier count 与旧 20261026 记录一致，77 条仍无目标 claim；源实体/985 目标实体 lastrevid 已推进，decision、evidence_state、Wikipedia 证据和 period_verified 均未改动。汇总、机器 JSON 和可复现 SQL 在同机目录 `G:\Users\ider\orca\workspaces\university-rank-2026-orca-base\unirank-wiki-extract\wiki-extract\reports\item101-229-snapshot-20261207\`（`claim-alignment.md/json`、`REPRODUCE.md`）。

请在 `jack/wiki-gate-integration` 侧继续：
1. 把 20261207 完整快照按现有 snapshot gate 契约生成/接入目标 QID projection；注意 statements 表只有 qualifier_property_count，非零时需回 `entities.raw_json` 解析完整 qualifiers/references。
2. 一并处理此前 F1 中文第二主体边界反例（“X大学，Y大学是……”逗号前瞻误绑定）和事实调用 text 事件漏报的 export 修补。
3. 完成后回传可验证提交、测试/复跑结果；我会在 tom 侧复核 normalize-compare、引文 offset/sha 和新旧记录漂移。

tom 不直接修改 `jack/wiki-gate-integration`，也不把 `publication_allowed=false` 当作发布授权。
