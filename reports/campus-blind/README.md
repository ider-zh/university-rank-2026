# 三校盲测与 227 采集调度验收

2026-12-21，上海时间。三校盲测新取得 30 份 JPEG，自动保存 24 张，**人工核实净增 13 张**，另 8 张保留备选。代理隔离试验 1 张与周期首批中的 3 张另列。全部是离线文件，公开相册新增 0。

[逐校统计](schools.csv) · [原始自动结果](automatic.csv) · [人工复核](review.csv) · [排序对照](order.csv) · [线上 1000 校及批次](coverage.csv) · [服务配置](../../deploy/campus/staging/50-offline-cycle.conf) · [回滚](../../deploy/campus/staging/rollback.sh)

## 三校实采

|学校|原相册|实取|自动保存|备选|剔除含自动筛除|核实净增|原版重跑重复写入|
|---|---:|---:|---:|---:|---:|---:|---:|
|四川大学 Q2281517|0|10|7|0|5|5|0|
|慕尼黑工业大学 Q157808|0|10|7|4|3|3|0|
|隆德大学 Q218506|0|10|10|4|1|5|0|
|合计|0|30|24|8|9|13|0|

- 实测前重新获取线上媒体清单及三校相册，三校均无主图，三个相册地址均返回 HTML 回退页。原 955 份指纹加入十校全部 166 份下载图及已转换的 149 份 WebP，共 1270 份独立哈希。核对来源标识、原作 SHA-1、下载图及 WebP SHA-256、感知距离，30 份 JPEG 来源和页码互异，均与旧数据及同批其他来源距离大于 6。
- 首次盲测版本 ed6ca56，空目录，单路，由正式 worker 从排名校名生成规划，三次真实 227 OpenCode 调用、30 次本地 Qwen 识图。实采 51 次 HTTP，50 次 200 和一次媒体 robots 跳转，未见 429。每校最多尝试 10 个媒体 URL。慕尼黑和隆德的 Commons 搜索各有一次 HTTP 200 内的搜索繁忙错误，分类和学校条目仍有结果。慕尼黑未满额且有源错误，整轮 partial，退出 1。未用预选文件、选片脚本或针对三校的特殊规则。
- 人工复核依据实图、来源页元数据、署名及许可链接。川大去除误入的两个地铁设施，保留江安、华西、望江的校园场景。慕尼黑将同一建筑的相邻机位和车库留作备选，保留 Weihenstephan 的两栋不同建筑及 Garching 的 CALA。隆德去除活动合影，将相邻近景、有人物的课堂、标牌前景及归属证据不足的水塔留作备选。未知校区在 review.csv 留空。上述结论只用于本次分离复核，未回填 worker 输入。
- 用冻结版本和本轮原始 HTTP、模型记录复现全部 24 张，图片哈希一致。独立运行号将其全部拦截，0 张重复写入。重跑因未下载的其他候选和历史源错误仍有缺口。缓存回放计新增 0，未继续请求本次三校。

## 场景优先级

首次运行前已加入可选的 --scene-order，按学校和地标匹配、建筑与场景、细节降权、标题系列去重排序。--media-limit 独立限制每校每个运行号的不同媒体地址预算，含重启。初版提高了部分错误候选的名次。原始三校各自前十的对照如下，arrival 为未调整的元数据遍历，blind 为实际请求，revised 为修复后离线排序。只有 blind 列实际下载了这十张。

|指标|遍历前十|首次排序实采|修订后元数据前十|
|---|---:|---:|---:|
|川大地铁设施|1|5|0|
|慕尼黑两组连续编号图|5|8|2|
|隆德与实采前十重合|1|10|10|

修订版 2eea37c 排除以校园命名的交通设施、校名扩展到其他学科院校的歧义项，补充分组编号及车库、施工等降权。以原缓存继续筛选得到 5、7、10 张，共 22 张，仍有 51 个图像或模型输入缺口。未将未下载的替补图计入产量。这项比较可说明优先次序变化，无法据此声称提高了真实净增。局部设施或典礼仍可能进入自动结果，所以只保存候选。

## 227 隔离验证

1. 在 227 原工作树之外的 `~/.local/share/unirank-campus/discovery-20261221-blind` 放置独立 release。现有 4bbadf4 工作树及模型脚本保持原样。先检查共享槽位，试验前有效租约为零。仅对 Commons、upload 与 thumb 的固定 HTTPS 目标启用 --commons-220。运行时读取既有授权代理文件的专用字段，HTTP 会话关闭系统代理继承，不为英语百科、数据库或本地推理配置外采代理。未拷贝代理文件或把凭据写入 unit、报告或数据库。
2. 按零相册优先选弗吉尼亚大学 Q213439。独立临时用户服务模拟无代理配置，退出 1，保留 pending。恢复正常运行环境后同一 gate 运行号 --resume 成功，退出 0，用时 33.811 秒。实际 4 次 HTTP 取得 siteinfo、Commons 搜索、robots 及 upload JPEG。审计钩子记录两次外部套接字连接均为指定代理，两次模型启动均无代理环境变量。真实规划和识图均成功，保存一张树下长椅，校属有来源支持，按次要场景留作备选。
3. 将试验图加入反查基准，单独离线复跑，来源重复 1、保存 0。因其他查询没采过，报告为 failed，9 条元数据缺口、1 次未缓存图片尝试。此项仅验证排重。三校原始 30 张、转换 24 张和代理试验的原图及 WebP 均已加入周期基准，最终 1326 份哈希。
4. 再取线上中文首页、实际引用的 catalog-20260913T072051Z 排名和图片授权页。当前排名恰有 1000 个唯一 eligible QID，与本地排名集合差 0。按授权页相册文件路径逐校计数，813 校有图，831 个图片链接全部命中既有哈希，187 校无图。未将历史候选计入。三校另做了相册请求验证，其余学校的对账采用线上授权页快照。排名 SHA-256 为 `e9b08dc349c29214bc8a49a3c120a2d84e1e62f3a875fa2ff11bdc56892e9405`。
5. 在独立临时状态上模拟完整轮转，首轮 33 批，末批 8 所，1000 个唯一 QID，零遗漏，顺利进入第二轮。逐批验证重启时的队列不变。轮转按线上相册数升序，同档优先本地样本少的学校。每轮均包括全部 1000 所，后续发布新名单时应重新冻结排名、授权页计数及基准后更新快照。当前机制固定在已核对的名单上，遇排名或基准哈希变化即停止。

## 实际启动与运行

原用户级定时器继续每日 04:17 加最多 5 分钟随机延时触发同一服务，每批 31 校。正常情况下 33 次运行完成一轮，故障续跑可能延长。每校最多 3 张，最多尝试 5 个媒体 URL，单路。按域执行退避，429 或 5xx 至少暂停 900 秒并遵守更长的 Retry-After。暂停文件在同一个 stage 持久化。活动批次进程中断或报告有 pending 时沿用同一运行号，单校已处理但结果失败的记录在下一轮复试。

原服务处于 inactive 时才切换，原文件和定时器已备份并逐字节确认不变。仅增加同一用户服务的 50-offline-cycle.conf，清空原数据库环境文件，入口强制 --staging-dir。未启动第二套定时器。实测第二个锁请求退出 1。原校园 API 服务仍为 active。未修改访问权限、公开排名、上传或发布配置，也没有写入生产相册库。

首批 `cycle-1-20261221T055752841816Z` 于 13:57:52 启动，主进程 131652。14:00:37 的独立快照有 3 张莫纳什大学候选，分别为 Parkville 药学楼、Caulfield H 楼和生物医学教学楼，原图及 WebP 均已校验。14:01:04 核查服务仍在执行，1 校完成，无暂停，下一次触发预计 12 月 22 日 04:19:35。**首批未完成，1000 校是覆盖名单，非已采集完成数。** 首批照片不计入三校净增。

14:03:38 再核对时，首批 31 校中 3 校已落单校检查点，共 6 张哈希已核对的离线候选。莫纳什大学、贝勒医学院各 3 张，Q7418428 搜索繁忙、0 张并记为失败。此时尚无域名暂停。[运行状态](cycle-latest.txt)和[逐校进度](school-progress.txt)是压缩包快照后的追加记录。

远端根目录下 stage/cycle.json 为轮转游标，stage/runs 下为单校检查点及批次报告，stage/latest.json 在本批结束时生成，stage/accepted 为审核候选，stage/raw 和 stage/webp 为图像。可按下列命令只读查看。

```sh
systemctl --user show unirank-campus-discovery.service -p ActiveState -p SubState -p MainPID -p ExecMainStatus
systemctl --user list-timers unirank-campus-discovery.timer
cd ~/.local/share/unirank-campus/discovery-20261221-blind/stage
find accepted -type f -name '*.json' | wc -l
```

需回滚时，在空闲窗口核对原版会恢复数据库工作模式，先确认后续调度安排。以原用户执行仓库 deploy/campus/staging/rollback.sh。脚本核对空闲状态、原文件及唯一覆盖文件的校验值，将本次覆盖文件移入 rollback，重载用户服务定义，保留全部离线成果。仅验证了脚本语法和备份一致性，未执行回滚。

## 证据与复验

本机 `archives/campus-blind.zip` 含 299 项校验记录，SHA-256 为 `054e1865511d19d4038b2fa610a01eabb5f45291159caa9d6f7ab7c9eecd5026`。解压到 archives 后查看 blind/audit 下逐校十图联系表及 -reviewed.jpg，proxy.jpg 为代理试验和首批快照。real/http、plans、vision、runs 为原始证据，automatic.csv 的 bodyKey 和 metadataKey 对应 HTTP 文件，vision 指向模型记录。remote/validation 记录服务失败、恢复、排重和轮转，first-batch 为启动后截取的实图。Python 21 项、Node 23 项回归通过，排除旧人工选片模式测试 1 项，Ruff 通过。

```powershell
python -X utf8 archives/blind/check.py
python -m zipfile -e archives/blind/input.zip archives/check-original
$base = (Resolve-Path archives/blind).Path
Push-Location archives/check-original
$opts = @('--replay-cache',"$base/real",'--baseline',"$base/baseline.json",'--staging-dir',"$base/independent",'--scene-order','--per-qid-limit','10','--media-limit','10','--qids','Q2281517,Q157808,Q218506')
python -X utf8 -m backend.campus.worker @opts --run-id verify
python -X utf8 -m backend.campus.worker @opts --run-id verify-repeat
Pop-Location
```

复验使用新建目录和新运行号。历史源错误会导致非零退出码。复验只读原缓存，没有新增采集。
