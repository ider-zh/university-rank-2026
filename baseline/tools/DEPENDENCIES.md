# 校验工具依赖清单

`verify_baseline.py` 与测试**完全离线**，不发起任何网络请求，不读取本工作区以外的文件。

## 运行时依赖

- Python 3.8+（实测 3.14.2）。仅使用标准库：`json`、`hashlib`、`csv`、`argparse`、`collections`、`pathlib`、`math`、`sys`。
- 无第三方包，`requirements.txt` 为空（stdlib only）。
- 输入：本地冻结 JSON（`baseline/frozen/`），通过命令行参数可替换为其他本地快照路径。

## 测试依赖

- Python 标准库 `unittest`，夹具为本地 JSON（`baseline/tests/fixtures/`）。
- 不依赖 Node/npm、不依赖仓库既有的 `npm test`（后者属于站点工程，与本离线校验无关）。

## 复现要点

- 冻结输入的 SHA256 记录在 `baseline/FROZEN.md`；工具运行时会重新计算并写入 `baseline/reports/baseline_diff.json` 的 `freeze.files[*].sha256`。
- 相同输入与脚本产生相同输出（不写入墙钟时间，保证可重复）。
