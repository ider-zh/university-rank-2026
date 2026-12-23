# live-227 参考夹具（只读，来自联调分支提交）

本目录是 `jack/wiki-gate-integration` 分支本地提交
`018269352cbc9ce4c0ff6521094d061fcc4ef8cd` 中
`wiki-extract/reports/live-227/` 的逐字节只读副本，仅用于本分支补齐记录、
实现接口兼容正规化器与五例预期测试。

- 来源提交：`018269352cbc9ce4c0ff6521094d061fcc4ef8cd`（作者 jack，2026-12-18 19:55:06 +0800）
- 复制方式：`git show 0182693:wiki-extract/reports/live-227/<file>`，未修改联调分支。
- 文件：`proof.json`（498 行）、`tag-records.jsonl`（15 行，联调旧词表 outcome/evidence_status + period 对象）、
  `tests.log`（联调 26 项测试日志）、`upstream-README.md`（联调验收说明，改名以免与本分支 README 混淆）。

完整性：`tag-records.jsonl` 的 SHA-256 与 `proof.json` 的 `tag_records_sha256` 一致
（`1aeba932d959db8b5f6694a80c7892ee2c367e8c839be63aa168a0ac2653785f`）。

本目录数据来源为其 227 联调提交，`publication_allowed=false`，仅供内部核验，不进入发布。
