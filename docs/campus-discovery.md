# 校园照片采集运行与回滚

**227 当前调度**以三校盲测与 227 采集调度验收（隔离资料 `reports/campus-blind/README.md`）为准。12 月 21 日 13:57 起，同一用户级定时器通过专用覆盖配置执行离线 cycle。仅 Commons 图片工作流读取已授权的代理配置。下文的原版部署方案和此前网络观测保留作历史记录，勿用原数据库 unit 覆盖现行离线入口。

十校验收记录（隔离资料 `reports/campus-discovery-ten/README.md`）记录 2026-12-21 的实测范围。入口仍为 backend.pipelines.campus.worker，依赖 backend/pipelines/campus/requirements.txt、Python 3.11+ 和现有 backend/pipelines/campus/collection/vision.py。代码与服务文件均以 227 运行基准 4bbadf4 为起点。

## 本机采集与离线复验

使用独立可写目录。--dry-run 或 --staging-dir 均不会加载数据库模块、读取 .env 或写入相册库。采集模式仍访问外部站点和模型。--remote-227 仅从本机通过 SSH 向 227 发送公开校名或 JPEG 预览，不带密钥。227 本机运行时省略该选项。例子只取一校一张。

```powershell
python -m backend.pipelines.campus.worker --staging-dir archives/new-run --remote-227 --qids Q336264 --baseline archives/ten/baseline.json --per-qid-limit 1 --run-id sample
python -m backend.pipelines.campus.worker --staging-dir archives/new-run --remote-227 --baseline archives/ten/baseline.json --run-id sample --resume
```

已交付的十校证据包可独立离线运行。解压到一个空目录并以 ten 为根。下面第一条核对全部 SHA-256，第二条验证全部可重建，第三条用新运行号查重。新运行号只能使用一次。若要从零重建，在新目录只复制 baseline.json、reviewed.json、requests.jsonl、capture、http、vision，再运行第三条命令并换用另一个运行号重复查重。原始包应保留不变。

```powershell
python -X utf8 archives/ten/verify.py
python -m backend.pipelines.campus.audit archives/ten ten-first ten-repeat --font C:/Windows/Fonts/arial.ttf
python -m backend.pipelines.campus.worker --staging-dir archives/ten --review-file archives/ten/reviewed.json --baseline archives/ten/baseline.json --per-qid-limit 10 --run-id independent
```

--review-file 模式只读本地证据，不调用 HTTP、SSH、模型和数据库。复跑按页码、规范化来源和原作哈希拦截，已接纳记录会检查实际 WebP 内容。计划和预览分别按提示、输入字节索引。--resume 读取原队列及单校检查点，仅处理未完成或失败学校。相同工作目录一次运行一个 worker。采集站点依据 [Wikimedia Robot policy](https://wikitech.wikimedia.org/wiki/Robot_policy) 的 Action API 和媒体接口规则，使用低频 JSON 批量元数据和标准图地址，禁止 archive 路径。外采上限 2，当前 worker 主循环串行。两次网络异常后熔断 300 秒，429 或 5xx 按域暂停至少 900 秒并取更长的 Retry-After，保存 pause-域名.json，当前进程不再访问该域。缓存可继续使用。

## 正式 worker 自动发现回放

十校自动验证（隔离资料 `reports/campus-automatic/README.md`）给出了逐校命中、漏选、参考集外照片、实际网络测试与失败退出证据。用独立输出目录运行。固定输入来自普通采集留下的 requests.jsonl、http、errors（如有）、plans 和 vision。按 URL、响应 SHA-256、规划提示及预览字节匹配。缺失请求只记录缺口，禁止联网、调用模型和读写相册库。输入包的完整性应先用其校验脚本验证。

```powershell
python -X utf8 -m backend.pipelines.campus.worker --replay-cache archives/ten --baseline archives/ten/baseline.json --staging-dir archives/automatic-check --qids Q49088,Q336264,Q221653 --per-qid-limit 10 --run-id pilot
```

回放的 selected 表示该运行累计保存数量，staged_this_invocation 表示本次写入的文件组数，new_photos 恒为零。同一运行号加 --resume 会复用已完成的学校。更换运行号会排除已保存的照片，再尝试其它记录。未满配额且遇到源错误的学校会保留失败状态以便续跑。已取得部分结果时整轮为 partial，整轮无产出且所有学校失败时为 failed，两者均退出 1。

## 部署准备

1. 先在隔离环境安装本分支 backend/pipelines/campus 和 backend/api/campus、排名数据、Python 依赖。沿用 227 上现有 OpenCode 1.19.6、禁止工具的校园配置和共享推理租约池。不要运行 configure.py 的安装入口，不改现有权限、凭据、数据库角色或服务。离线部署包中 baseline.json 是实测日期的指纹索引。新一轮应将新增来源和已选文件指纹一并加入基准，按当时线上相册覆盖更新 current 记录。基线数组的每条记录包含 hash、dhash，可附 source、pageid、sha1、qid 和 set。服务文件将基准固定在工作目录的 archives/discovery/baseline.json，缺失会报错。
2. 227 本轮出站测试超时。先用隔离入口检查目的域、站点规则和媒体下载，在合规的可用网络上运行。只有可用出站条件落实后才安排 227 定时运行。当前可用路线为本机采集加 227 推理，没有配置 220 外采代理。不要以不同代理、备用域或不同尺寸重试被限流的资源。
3. 定时配置 infra/campus/unirank-campus-discovery.service 每轮最多 31 校，先查两个元数据端点可达性。按未访问、最早尝试日期、相册张数、尝试时间轮转，旧 core 入口也使用该队列。两个端点都失败时不消耗逐校推理，记录 pending 和失败状态。退出 1 表示失败或部分失败，0 表示正常完成或正常查无结果。按 archives/discovery/timer.json、runs/<run_id>/report.json 和 requests.jsonl 查错。不要删除暂停标记。恢复时显式带 --resume --run-id 和相同基准。
4. 未指定隔离选项时沿用 campus.collection_runs、run_items、candidates、photos、sources 结构。候选照片的 publish_status 为 candidate，现有导出器不读取此状态。旧相册状态不变，冲突哈希不转移学校。上线前应在独立测试库用已有迁移验证读写、单校事务和恢复，再由运维按批准的发布窗口切换代码与 unit。没有新增迁移。本次没有执行此步骤。

## 回滚

切换前保留原运行目录、unit 与本轮工作目录快照。需要回滚时由部署方暂停新调度，等待当前校事务结束，恢复 4bbadf4 代码和原 unit，重载用户级 systemd 并核对下次触发时间。旧版会全超时仍返回 0 且 dry-run 会写库，网络未恢复时保持调度暂停。保留新运行号、候选状态、工作目录和日志供核对。没有清表、覆盖旧文件或改发布版本的步骤。

## 回归检查

```powershell
python -m pytest -q tests/test_campus_discovery.py tests/status_campus_test.py
node --test tests/campus-db-manifest.test.mjs tests/campus-interface.test.mjs tests/campus-album.test.mjs
```
