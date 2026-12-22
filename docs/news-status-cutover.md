# 新闻发现状态页联调与切换

## 现网基线

2026-12-22 11:55 至 12:02 北京时间只读核验。227 的 `~/project/unirank-status/` 下 collect.py、workflows.py、serve.py 和正式站点的 /system/status、panel.js、panel.css 统一换行后都与 570800a 一致。工作区开始于 807d47e。远端 Git 主分支当时指向 9a50e00。三者需要分别核对，直接从任一旧版重建都可能覆盖其他改动。

227 的旧库只有 discovery 表，静态校名文件有 1000 校。候选采样器以只读模式在内存运行时，事务已开启，query_only 为 1。旧库输出与线上 API 抽样一致，共 9696 校，已入队 1000 校，已巡检 973 校，退避 913 校，旧版到期估计 60，独立用量为空。旧版到期估计不用于新调度队列。

## 本地复核

```sh
python -B tests/test_workflow_monitor.py
python -B tests/status_campus_test.py
node --test tests/status-campus-contract.test.mjs
python -B tests/discovery_status_integration.py
```

最后一项需本地 Playwright Chromium 和新闻侧准备的 `backend/news/data/isolated/discovery.sqlite` 演练库。脚本使用演练快照时间，打开只读事务，仅将结果写入临时目录，并在回环地址启动临时 GET 服务。浏览器离线，页面资源和响应均在本地拦截。不要将演练文件复制到正式快照目录。

- 12 项工作流、5 项校园状态和 4 项注册契约测试通过。覆盖事务中并发换队列、同毫秒按事件 ID 排序、采样与请求间租约过期、完整零值、部分与全部缺失用量、损坏校名文件和异常字符过滤。
- 仅隔离库的演练结果为 9696 校、976 已巡检、93 已有新闻源、8692 可派发、916 退避。3 条模拟终态各记录 1 次调用，每次 52 个输入与 10 个输出 Token。直接 SQL 与 HTTP 投影均为 3 次、186 Token。1 条运行中记录不计入终态用量。
- 最近 3 项、当前 1 项、排队 3 项均有校名。HTTP 正文不含 QID、租约、私有摘要或原始证据。GET 和 HEAD 成功，POST 返回 405，直接访问校名文件返回 404。
- 离线 Chromium 在 1366 和 390 像素宽度验证中、英、日三语，校名和统计与响应相符，页面无横向溢出。另覆盖 c4b0849 风格的可选计数缺失、旧响应缺少整行 discovery 的回退。

## 经批准后的切换顺序

1. 重新核对线上六个文件和容器挂载。保留当前 Pages 生产部署 ID，备份 227 的三个 Python 文件、run-api.sh、modules.json 和 `~/.local/share/unirank-status/public/` 下快照及校名文件。保持原权限。不得把私有目录加入静态站点。
2. 在最新已审定站点上仅合并状态页变更。先发布兼容旧 API 的页面与带新缓存版本的 panel.js，保留其余站点内容。检查旧 API 响应下三语选择、六行工作流和详情。
3. 227 的采样器为用户级 unirank-collect.timer 启动的单次服务。暂停定时器并等现有采样结束，原子替换 workflows.py、collect.py 和 serve.py。API 使用只读单文件挂载，原子替换后必须重建容器才能读取新文件。沿用现有 run-api.sh 和原隧道网络，只重建 unirank-status-v1。不要把新闻库、完整名单或凭据挂到 API 容器。
4. 恢复采样定时器，让其读取真实运行库。先检查旧库兼容性。新闻侧完成[独立切换](news-discovery-rollout.md)后，等调度器生成首个完整 coverage 快照，再复核两轮真实采样。逐项对照同一时段的任务顺序、租约、校名、calls、meteredCalls 和已知用量。不要以演练数值验收生产。检查线上 GET、HEAD、拒绝写请求及三语页面。
5. 页面问题可独立回退到留存的 Pages 部署。采样或网关问题先暂停定时器并等当前采样结束，恢复对应版本的三个 Python 文件、受信校名和快照，再按现有启动脚本重建状态容器，恢复定时器并检查实际新快照。回退到旧表采样器时仅能得到旧版估计。无需更改新闻数据库或共享推理租约。

本轮只读对照了现网和旧库。未部署、推送、重启服务或发送模拟事件。
