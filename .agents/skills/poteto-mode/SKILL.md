---
name: poteto-mode
description: 在 UniRank 仓库用 Codex 或 Orca 修复缺陷、开发功能、重构或迁移代码时，确定最小改动并用基线对照和真实入口验收。
---

# UniRank 工程流程

先读适用的 `AGENTS.md`，用一句话说明用户要保留或改变的行为及最小改动。用 `git status --short --branch` 与 `git rev-parse HEAD` 记录起点。只调查时，沿调用链给出文件和证据，保持只读。

## 确定改法

- 缺陷先用具体输入复现，沿数据流找到首个错误结果。先让回归用例在基线失败，再修根因。两次尝试在同处失败时，直接验证共同假设。
- 新功能先列输入、输出、约束和失败状态。跨模块先核对生产者与消费者，在边界校验外部数据，用业务类型表达内部状态。可逆分歧用同一小样本试验，记录影响接口、数据或回滚的取舍。
- 重构或迁移先冻结现有行为和测试清单。按能独立验收的步骤推进，先删冗余，迁完调用方再删旧入口。逐步对照同一输入的结果，最后跑全链路。重复出错的约束写入自动检查。

只改分配的工作树和目录。并行任务分开分支、端口、缓存和测试库。用合成数据、模拟网关和临时输出，隔离测试设 `STATUS_ENABLED=0`。保护其他人的改动与在役服务。禁止读取或输出秘密。未获明确授权，不分派、付费调用、外发、推送、开 PR、合并、部署、切换生产或删除数据。

## 按实际目录验收

先在包含 `package.json` 的目录用 `npm run` 核对脚本，确认样本、锁文件和运行环境。按影响范围选择检查，记录用例数。缺依赖、缺材料或零用例须单列。

稀疏分支可从同仓已固定的提交提取最小依赖到隔离目录做定向验收，记录来源和范围。整合后在根目录和 `backend/`、`frontend/` 分别执行 `npm ci`，在独立 Python 环境执行 `python -m pip install -r requirements-dev.txt`，准备隔离数据后从根执行 `npm test`。逐项列出跳过、已知缺口及补验命令。

- 在仓库根运行 `npm run check`、`npm test`、`npm run build`。离线数据验收独立执行 `npm run data:validate -- <隔离数据目录>`，检查缺校友图、摘要变化、撤回和发布阻断。
- 前端先在根执行 `npm run contracts:check`。在大小写敏感的空目录只放 `frontend/` 的内容，依次运行 `npm ci`、`npm run check`、`npm test`、`npm run build`、`npm run test:browser`、`npm run preview`。浏览器测试用 `CHROME_BIN` 指定 Chromium。验证 `CF_PAGES=1` 下无需业务数据、资源锁、测试开关或构建期 API，产物不含本地资料，隔离 API 的版本切换和撤回生效。开发代理另用 `npm run dev` 验证。
- 后端先查 `git ls-files '*test.mjs' '*_test.py' '*/test_*.py'`。PowerShell 读取文本用 `-Encoding UTF8`，运行 Python 前设 `$env:PYTHONUTF8='1'`。涉及 Agent 执行器时在独立虚拟环境按 `backend/harness/requirements.txt` 安装锁定依赖，运行 `python -m unittest discover -s tests -p "harness*_test.py"`。前端独立验收只用 Node 环境。
- 名单测试用临时 `UNIRANK_ROSTER_ROOT`，核对 `current` 指向的 `releases/<清单摘要>` 和成员摘要，再运行 `python -m unittest discover -s tests -p "shared_rosters_test.py"`。业务输入与输出留在隔离的 `UNIRANK_DATA_ROOT`。
- 状态契约在根安装 Node 依赖后运行 `node --test tests/status-contract.test.mjs tests/status-campus-contract.test.mjs` 和 `python -m unittest discover -s tests -p "status*_test.py"`。新增服务或批处理按 `docs/status-module.md` 核注册、漏接、跨日和重放。检查状态页只读、无入链、禁止索引和缓存。

从真实入口读取结果。页面检查中英日交互、动态内容和回退，接口检查正常响应与错误，作业检查产物及重跑效果。用基线和改后结果区分已有问题与回归。

## 交付

查看 `git diff`、`git diff --cached`、起点至当前提交的差异和未跟踪文件。去掉无关改动、多余注释、掩盖错误的兜底和类型绕过。运行 `git diff --check` 及 `git diff --cached --check`。只提交可公开的任务文件，证据和内部记录留在仓库外。报告改动、实际命令、结果、关键选择和未验项。

流程依据为 `plugins@515153c48278e228906827ef27ff4b20584603b8` 中的 `pstack/skills/poteto-mode` 与 `cursor-team-kit/skills/deslop`，按本仓工作方式改写。
