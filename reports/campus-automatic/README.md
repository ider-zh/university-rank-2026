# 校园照片自动发现验证 · 2026-12-21

正式 worker 在隔离目录完成十校回放，每校限 10 张时保存 100 张，命中人工集 **69 张**。放宽到每校 250 张后共保存 **149 张**，命中 100 张。真实请求单独验证了京都大学，原图哈希已在人工集内。本次新增 **0 张**，未写生产库、部署、推送、发布或更改访问权限。

[逐校统计](schools.csv) · [逐图对照](comparison.csv) · [复验脚本](compare.py) · [运行与回滚](../../docs/campus-discovery.md)

## 逐校比对

人工集每校 10 张。按同校同 WebP SHA-256 命中后再核对 Commons 页码、来源、JPEG SHA-256 及原作 SHA-1。“集外”是与人工选片不同的自动入选，“漏”指人工集内未入选。若将 100 张当成封闭答案，这两列分别对应误收和漏收。末列表示限额结果后另开运行号，命中此前尚未保存的旧缓存。再次耗尽后各校均为 0。

|学校|原线上|限额产量|命中|集外|漏|扩展产量|命中|集外|漏|续取旧缓存|
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|哥大|1|10|6|4|4|14|10|4|0|4|
|京都|0|10|7|3|3|13|10|3|0|3|
|乌得勒支|0|10|6|4|4|17|10|7|0|7|
|牛津|1|10|8|2|2|13|10|3|0|3|
|多伦多|1|10|6|4|4|15|10|5|0|5|
|清华|1|10|7|3|3|14|10|4|0|4|
|悉尼|0|10|8|2|2|17|10|7|0|7|
|苏黎世联邦理工|1|10|8|2|2|16|10|6|0|6|
|新加坡国立|1|10|6|4|4|17|10|7|0|7|
|哥廷根|0|10|7|3|3|13|10|3|0|3|
|合计|6|100|69|31|31|149|100|49|0|49|

- 首次三校试跑见 pilot.json，各保存 10 张，各命中 6 张。修复前的十校扩展试跑见 matrix.json，129 张中命中 86 张，漏 14 张。另有 2 张触发原人工明确排除原因，分别为京都楼号冲突、哥廷根市景。悉尼一张解码尺寸不足被错误统计为处理失败。
- 修复后，按实得分类与模型地标交叉匹配，增加校园季节、园区及建筑分类的有限展开。允许相同文件在英语百科缩略图缺失时匹配真实 Commons 响应。拒收标注矛盾的楼号和主体为城市的远景，把尺寸不足计为筛除。中间版本 full.json 的 151 张中另筛下哥廷根及新加坡各一张远景。
- 最终 49 张集外照片均属原先因每校限额放下的备选，命中原人工明确排除项 0 张。已看过扩展集外联系表，含建筑局部、室内装饰、施工入口及标牌。校区归属及使用价值仍需人工确认。保留记录的 campus 为空，Qwen 只评画面，校属由来源元数据约束。没有将 49 张当成已通过独立审核的正例。
- 原始 166 张 JPEG 经此前采样，且本次使用同一组学校分析问题并修正规则。100/100 仅表明这些样本可被重新发现。限额时按遍历顺序截取，31 张漏选在后续运行均被找回。无法从这些结果推断新学校的准确率或线上每校产量。

## 实验边界与运行号

由排名数据内的校名生成提示，读取原始 OpenCode 输出，再依据规划发出查询。回放层严格匹配 HTTP URL 与响应哈希，视觉层按裁正缩放后 JPEG 的 SHA-256 匹配 Qwen 原始结果。原始来源、许可署名、尺寸、感知距离与评分筛选均经正式 worker。采用 [上一轮](../campus-discovery-ten/README.md) 的冻结基准，输出在各次独立工作目录的 accepted、raw、webp 和 runs 中。没有向 worker 提供复核清单、人工白名单或选片脚本。人工 CSV 仅供运行后比对。初始三校使用模块入口，十校使用 Python 审计钩子调用同一 main，遇网络连接、DNS、子进程或数据库模块导入即退出。每轮回放 HTTP 实发与推理实调均为 0。

|运行号或报告|退出码|本次保存|说明|
|---|---:|---:|---|
|limited|0|100|每校 10 张。7 次原搜索繁忙、5 条查询无缓存，360 次图片或推理输入缺口|
|resume|0|0|原运行号 limited 加 --resume，沿用 100 个检查点照片记录|
|limited-repeat|1|49|新运行号跳过前 100 张，49 张全为不同文件|
|exhausted|1|0|同目录再次新开运行号，拦截 157 项|
|expanded|1|149|空目录每校上限 250，记录 603 次输入缺口，处理异常 0|
|expanded-repeat|1|0|同目录新开运行号，拦截 149 张已保存及 8 项既有重复|

扩展阶段和未满额重跑均有 24 次历史 cirrussearch-too-busy-error 和 15 条缺失元数据查询。每校都至少一个源未完成，故保留失败学校状态供重试。取得部分产出时整轮 partial，全部未取得时 failed。计数包含不同来源地址的尝试，不能按缺口数推算漏图。每校的次数见 schools.csv，原始原因在每个报告的 detail.errors。

## 227 定时故障和可行入口

1. 227 在用 4bbadf4 的 main 无条件返回 0。12 月 21 日 05:57 的旧日志有 31 校和总运行的失败、超时记录，用户服务仍为成功。227-preflight.txt 和 227-systemd-egress.txt 保留 unit、DNS、路由和同一用户级 systemd 下的对照。无 PrivateNetwork 隔离，未见代理环境项。两个 Wikimedia 域名解析到同一地址。UniRank 对照返回 200，Commons 的 curl 在 8 秒超时前没有完成 TCP 建连。可定位为该运行环境至 Wikimedia 的出站链路问题，尚无网关或运营商侧证据确定阻断位置。
2. 在 227 临时目录通过 systemd-run --user --wait --pipe --collect 运行新版 core 定时入口，单路、独立 staging、未加载生产环境文件。service.json 记录两端点各两次 ReadTimeout、退避和按域 300 秒暂停。44.813 秒后 systemd 返回 1/FAILURE，31 校全部 pending，未触发逐校模型。临时目录已清理，原 unit 和定时器未变。
3. 本机采用现有网络环境，SSH 仅用于已授权的 227 推理。227-live-slots.txt 记录有效租约为零。空缓存京都 smoke 见 live.json 和 live/，实际 HTTP 共 4 次，包含 siteinfo、搜索、媒体 robots 的 301 和 JPEG。没有 429。部分远端响应的 Date 早于调用时刻，存在上游缓存。OpenCode 1.19.6 规划 83.493 秒，Qwen direct 识图 10.538 秒，全部 104.219 秒。所存 Faculty of Letters East Building 与人工第 61 张相同。最终版本在 livecheck 中使用这次独立的 HTTP 和模型记录回放，输出哈希一致。只有京都进行了真实采集验证。
4. 现阶段可在该本机以单路隔离定时入口采集，继续使用 227 的共享推理租约。复用固定可写目录以保留暂停记录和去重索引。后续真实采集前将本次及既有指纹合并进基准。远端直连恢复后先复测两端点及媒体下载。按域遵守 Retry-After，禁止切换代理来规避暂停。未使用 220 外采代理。未验证生产 PostgreSQL 写入，未安排新调度。

本机真实试验命令如下，仅用于说明真实采集路径。live 为当时的空目录。重放请用下一节隔离命令。

```powershell
python -X utf8 -m backend.campus.worker --staging-dir archives/automatic/live --trigger timer --remote-227 --baseline archives/ten/baseline.json --qids Q336264 --per-qid-limit 1 --run-id live-kyoto --report archives/automatic/live.json
```

## 证据与复验

原包 archives/campus-discovery-ten.zip 和本轮 archives/campus-automatic.zip 解压到 archives，保留 ten 和 automatic 两个目录。后者 SHA-256 为 `5d46b57a8d49eb102ddb32ac6cc3a905652cf2597f316d8ec243c0990430111e`，含 1,050 项文件校验单、最终两组实图、模型和 HTTP 回放日志、各轮 JSON、扩展集外联系表 expanded-extras.jpg 及真实请求证据。初始与中间版本仅打包报告。比较脚本校验两组文件、逐图来源、模型结果、去重集合和服务失败证据，重新生成两份 CSV。Windows 下实测项目 Python 环境。复跑用空输出目录，不覆盖证据。

```powershell
python -X utf8 archives/ten/verify.py
python -X utf8 reports/campus-automatic/compare.py
$q = 'Q49088,Q336264,Q221653,Q34433,Q180865,Q16955,Q487556,Q11942,Q738236,Q152838'
$entry = 'reports/campus-automatic/offline.py'
$common = @('--replay-cache','archives/ten','--baseline','archives/ten/baseline.json','--qids',$q)
python -X utf8 $entry @common --staging-dir archives/check-cap --per-qid-limit 10 --run-id limited
python -X utf8 $entry @common --staging-dir archives/check-cap --run-id limited --resume
python -X utf8 $entry @common --staging-dir archives/check-cap --per-qid-limit 10 --run-id limited-repeat
python -X utf8 $entry @common --staging-dir archives/check-cap --per-qid-limit 10 --run-id exhausted
python -X utf8 $entry @common --staging-dir archives/check-wide --per-qid-limit 250 --run-id expanded
python -X utf8 $entry @common --staging-dir archives/check-wide --per-qid-limit 250 --run-id expanded-repeat
```

回归结果为 Python 18 项通过，排除旧人工清单回放测试 1 项，Node 23 项通过，Ruff 检查通过。原包 1,262 项仍通过完整性校验。
