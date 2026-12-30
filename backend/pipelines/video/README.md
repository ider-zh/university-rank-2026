# 学校视频日批

## 联网目标配置

离线重组无须目标文件。实际联网只允许 POSIX 执行器使用固定的 /etc/unirank/video-targets.toml，由部署方按职责从受控资产清单预置。文件和各级目录归 root 所有，组和其他用户均不可写，禁止符号链接，建议文件权限 0640、服务组只读。文件上限 4096 字节。禁止将文件、网络目标值或认证材料提交到仓库、交接目录、命令行和日志。原有凭据入口保持不变。

- host 为本业务获准的单一私有 IPv4，严格按原目标配置。模型执行器另设 gateway_url，与 HARNESS_GATEWAY_URL 完全一致，HARNESS_GATEWAY_HOST 必须与 host 一致，沿用网关的协议、端口和版本路径。禁止用户信息、查询及片段。
- 允许直连失败后回退时，部署方明确设 youtube_route 为 fallback、proxy_port 为原代理的整数端口，同时设 VIDEO_220_PROXY=1。RESEARCH_PROXY_HOST 必须等于 host，RESEARCH_PROXY_PROFILE 沿用已有安全注入。请求前先核验代理配置和实际解析目标，通过后才执行原来的直连优先、仅连接失败回退一次逻辑。此模式不适用于必须全程走代理的环境。单次试点禁用回退模式。
- 仅项目已批准直连时，同时设 youtube_route 为 direct 和 VIDEO_220_PROXY=0。缺失或不匹配时暂停请求。禁止通过移除代理配置来启用直连。仅执行模型任务时省略视频路由字段，仅执行视频读取时省略模型字段。

先停联网派发，按角色预置并核对文件权限和运行配置，再切换代码并运行离线测试。凭据、授权、当日额度与故障恢复门槛分别核实后才可恢复对应任务。失败时保持停用，恢复前一份受信配置与相容代码，保留原账本和撤回记录，重新离线验收。恢复目标配置不会解除额度及凭据暂停。

由 229 现有作业在账号快照冻结后每天调用一次。使用 Python 3.13 和 backend/harness/requirements.txt。UNIRANK_DATA_ROOT 下 school-video 必须是该项目固定的独占持久目录，同一项目所有视频实例共用此目录，禁止按批次重建或多机并跑。首次接入将 video 一项合入接收端模块表，沿已有 STATUS_ENABLED 和 STATUS_OUTBOX 投递。隔离验收设 STATUS_ENABLED=0。

```sh
python -B -m backend.pipelines.video --accounts "$batch/accounts/accounts.jsonl" \
  --schools "$batch/accounts/ranked.jsonl" --articles "$private/article-evidence.jsonl"
```

单独验证校方推荐时用 --selection "$private/series-article/mapping.json" 替换 --articles 参数，并使用另一个隔离数据根。正式合并时在同一次调用并列传入两个参数。推荐项按照学校原文的顺序排列，selected_count 表示选集数量，episode_count 为空，分集链接只对应映射表中已核对的作品。撤下映射、校方文章或账号到期后，重新运行并撤回详情与列表中的同一条记录。更新日期前，复查校方原文和频道绑定。

冻结批次用 python -m backend.pipelines.video.release 离线复验。传入 --accounts 账号目录、--digest 预先冻结的账号摘要、--articles 与 --selection 两份核实映射、--observed 观察时刻、--output 未使用的目录。可选 --usage 接收该 PT 日的脱敏试点账单。summary.json 逐项记录摘要。按完整账号名单列出全站核准校数、待审和冲突，按视频范围另列 sources.json。导入时只消费公开投影，映射和账单留在内部。

检测到 API_KEY_INVALID 或 API_KEY_EXPIRED 后账本跨日暂停。项目方修复原授权入口并确认恢复后，须在项目配额文件提供晚于故障、且不在未来的 credential_restored_at 时间。仍适用当日停用和单请求去重，禁止删除故障记录或切换项目。正式恢复前核对历史试点账本和项目共享余额。不可用期间省略 --grant、--discover 与 --live，校方文章可独立运行。

退出 0 为完成，1 为降级或失败，检查状态后用原目录续跑。独占锁随进程释放。账本逐次提交，保留当日成功页供续跑。超时、限流、未知结果及拒绝暂停，按原项目对账处理，不重投。按 PT 日期更换配额分区，日批清掉上日响应。旧有效条目可沿用至 expires_at，失效和撤回优先。每天必须检查日批和过期回收，作业长期停用时同步清除过期缓存、快照、候选和交换副本。只在进程结束后消费完整的 school-video/video，禁止合并半批或将 changes.jsonl、withheld.jsonl、账本交给公开服务。发布沿 API 组签核和增量交换流程，到期二次过滤。回滚先停止本作业派发，恢复前一有效快照和代码，保留配额与模型账本及最新撤回清单。

- 仅账号组已核准且未过期的唯一主号进入采集。--articles 读取经审核的校方原文映射，要求官网、频道、作品、文章路径、日期及复核摘要同时匹配。原文入口按文章日期展示，只作外链，单列在 sources.json，单独使用时不会派发平台请求。失效或撤下映射后重跑即撤回。运行后检查 video/status.json、sources.json 与 withheld.jsonl，状态降级仍须传递已经验证的撤回。
- 数据接口默认关闭。项目恢复授权后才加 --grant。文件由项目负责人提供，字段 project、day_pt（YYYY-MM-DD）、expires_at（带时区）、search、read。两个桶各含 limit（项目实际上限）、other_used（不含本账本的已用量）、allocation（给本业务的当日独占总额，含已用）。取三者与业务限额的较小值。读取既有 YOUTUBE_KEY 或原项目 UniDataPipeline 私有配置，仅经请求头发送。VIDEO_220_PROXY=1 仅在授权执行机已具备 Research 的 RESEARCH_PROXY_PROFILE 与 RESEARCH_PROXY_HOST 时启用，仅直接连接建立失败时回退一次。禁复制代理配置。使用 [官方配额](https://developers.google.com/youtube/data/determine_quota_cost) 和 [数据存储规则](https://developers.google.com/youtube/terms/developer-policies)。
- --discover 会合并频道 ID，解析 Handle 和 /user/，仅无记录的 QID 按 --schools 中 names 的多语言顺序查询，每次最多五个。ranked.jsonl 只提供 QID，用 missing.jsonl 的 name 或另行提供 {qid,names} 开启搜索。发现结果进私有变更清单，交账号流程复核后再更新名单。对已签核主号使用 uploads、公开课程播放列表及逐集详情。禁嵌时只留原链接。
- --archives 接收授权方当次完整的 B 站 JSONL 导出，每行符合 bilibili.Archive。导入前由授权方核验稿件权利、UID、校方公开页面和直链，账号证据中保留 site:校方域名。缺授权、过期、缺直链或缺稿件时只保留账号，明细在 withheld.jsonl。无平台抓取或登录回退。
- 模型默认关闭。授权执行器通过已有 HARNESS_GATEWAY_HOST、HARNESS_GATEWAY_URL、HARNESS_GATEWAY_KEY、安全预置的 UNIRANK_MODEL_INDEX 和 UNIRANK_MODEL_INDEX_ID 接入 220。--agent-limit 1 --live 首笔后暂停等待回执，重跑复用相同证据键，禁止向模型传平台响应。用 python -m backend.pipelines.video.billing pending 给已有 220 只读核账入口提供哈希、窗口和流标记，以 billing apply 的标准输入送入其单笔七段账 JSON 数组，再以 --agent-limit 1 去掉 --live 读取已核建议。失败或冲突保持待审，未核账不使用回答。正式运行需接入受控账单传输。模型只用于推理，审核和主号标志仅由账号流程提供。
