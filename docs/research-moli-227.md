# 227 moli 研究验证记录

补充查验见 [Research 网络技能与 227 实测](research-web.md)。下文关于 search 子命令的结论只描述 CLI。上游 moli-websearch 还提供多个网站的检索配方，已另行适配。下文保留首次测试的参数与证据。

2026-12-25，北京时间 16:18–16:27。开发机经已信任的 SSH 配置访问 192.168.1.227。只执行短时 CLI、版本、帮助及只读探测，未启动服务、修改远端配置、接管浏览器标签页或提交生产任务。

## 文档与实机

在实测前读取 lexmount/moli 主分支的 [SKILL.md](https://github.com/lexmount/moli/blob/main/skills/moli-cdp-server/SKILL.md)（blob ac40ed444e60a6632cac557ba42281b6174d5d7f）、[协议指南](https://github.com/lexmount/moli/blob/main/skills/moli-cdp-server/references/protocols.md)（9e61ef6c158b583b158389736073e4a155639311）和 [README](https://github.com/lexmount/moli/blob/main/README.md)（0f2930113e72c9d13051225c3be91a70582363fc）。[搜索技能](https://github.com/lexmount/moli/blob/main/skills/moli-websearch/SKILL.md)描述外部搜索引擎的组合。以下结论仅针对实机版本。

下表中 M 指远端 ~/.local/bin/moli，F 指 M fetch --fail --block-private-networks --block-host-file-access。完整线上读取参数见 [适配器](../backend/research/tools.py)。返回码和摘要已脱敏。

| 项目 | 探测与结果 | 能力边界 |
|---|---|---|
| 版本、权限 | SSH 使用 BatchMode=yes、StrictHostKeyChecking=yes、无 TTY、关闭标准输入。非交互 PATH 未命中，固定路径 M --version 返回 moli 1.1.36，M --help 列出 fetch、serve、import | 已有权限可执行公开读取。未尝试登录、提权、写服务器或访问校内系统 |
| CDP | 远端本机 GET http://127.0.0.1:9222/json/version 返回 curl 7，监听列表未见 moli | 默认端点不可附加，未启动备用服务。持续会话、截图、CDP 操作未验收 |
| search | M search '浙江中医药大学 2026 预算' 返回 2、unrecognized subcommand。F --eval 读取 [百度结果页](https://www.baidu.com/s?wd=浙江中医药大学%202026年%20预算) 返回 0，含浙江高校预算榜与该校 28.77 亿元线索 | 可浏览外部引擎，无独立 search CLI。搜索结果可能波动，禁止用摘要直接确认事实 |
| fetch、正文和 URL | F --eval 读取 [学校主页](https://www.zcmu.edu.cn/) 的 location.href、document.title 与 body.innerText 返回 0，标题为浙江中医药大学。新闻和校方目录的正文与链接实测返回，适配器核验最终 HTML 地址 | 原生 DOM 输出，正文筛选、URL 白名单和来源分类由本地完成 |
| 动态交互 | 在主页一次性上下文新建按钮，onclick 里 setTimeout 30 ms 改 document.title 后 resolve，调用 click()，返回主页 URL 和 clicked，退出 0。目录链接 click 配合 --dump markdown 仍显示目录 | 原生 JS、事件、异步等待可用。未证明跨页 click 始终导航，正式流程提取 href 后逐页请求 |
| PDF 字节 | F -H 'Referer: 校方公告地址' --timeout-ms 42000 --http-timeout 40000 请求下方附件，退出 0，707835 字节，以 %PDF-1.7 开头。首次短时限请求退出 1，单独尝试 markdown 遇 HTTP 502、退出 22，完整工作流随后成功 | 默认输出原始字节。--dump pdf 是打印网页，未用于下载。记录公告中的请求 URL，原始下载未确认重定向后的地址 |
| PDF 文字和表格 | 对[校方 2025 PDF](https://xxgk.zcmu.edu.cn/2025yusuan.pdf)执行 F --dump markdown 返回 1，提示 raw download 只支持自动输出或 JSON。2026 PDF 本地 pdfplumber 0.11.9 逐页 extract_text、extract_tables 成功 | 文本、表格坐标与页码来自额外解析器，未验证原生 PDF 解析。无文本的扫描件需 OCR |
| 失败和超时 | 学校主页 --timeout-ms 1500 --wait-selector '#ur-never-exists' 返回 1、等待选择器超时。信息公开域 /ur-research-missing-test-20261225.htm 返回 HTTP 404、退出 22 | 就绪、传输、远端进程、本地 SSH 分层限时，拒绝把错误当空数据 |

## 首样本证据链

1. 搜索取得金额线索。独立检索到 [3 月 9 日新闻汇总](https://www.sohu.com/a/994350926_121123876)，227 重新读取正文，预算总收入段列该校 28.77 亿元。新闻仅泛指主管部门和各校网站，未含直接 PDF 超链接。依据校名、年份和预算词继续定向查找。未将用户例子计作证据。
2. [校方公开目录](https://xxgk.zcmu.edu.cn/cwzcxx/sfgl1.htm) → [2026 年 2 月 26 日公告](https://xxgk.zcmu.edu.cn/info/1072/9761.htm) → [原始 PDF](https://xxgk.zcmu.edu.cn/system/_content/download.jsp?urltype=news.DownloadAttachUrl&owner=1456529954&wbfileid=E8AEE14DD08A2DFE35DF4F15C06B1536)。附件共 30 页，SHA-256 为 `365a3b13c282093c3a730d1876e80d0cf12e105510a3bd1ea4ec3a318529c103`。校名映射来自仓库 gaokao_links_refactored_2025.csv，Q263932。
3. **浙江中医药大学 2026 年单位综合预算收支总计 287,728.73 万元人民币**。按 PDF 物理页从 1 数，第 5 页（印刷页 4）第二部分（一）给出总额，含上年结转结余。第 18 页（印刷页 17）公开表 1 表头给出单位和年份，第 19 页表格第 15 行收入总计与支出总计一致。第 20 页公开表 2 第 5 行学校名称对应总计相同。页码可用 PDF 阅读器直接跳转，行号按上述解析器的当页表格从 1 数。
4. 第 19 页本年收入 235,769.09 加上年结转结余 51,959.64 为 287,728.73 万元。本年支出 239,728.73 加年终结转结余 48,000.00 同为 287,728.73 万元。综合总计折合 28.772873 亿元，新闻四舍五入到 28.77 亿元。新闻预算总收入、当年支出和财政拨款分别保留原口径。

## 本机证据及范围

- [实测候选样本](../reports/research-227-20261225/candidates.json)包含该校两条、温州医科大学一条及一条既有 QID 录取线。内部研究记录，未接发布路径。公开原件只落本机忽略目录，库内以 URL 与摘要复验。
- 本机 .cache/ur/live 中同一 budget --live 调用两次，任务 844a97e36af63b51aec9730ad99a0dfbadfc16cb8a786f7b27fcfd71e19bbd3d 首次 search_hit=true、issues={}，第二次 reused=true。两个原始对象分别为 PDF 和新闻目标段，新闻段 SHA-256 为 a99bcf3079642fc0acdf2ae8a258e82baf68a2ec31052f31b050c4e3a3835a4c。8 校共 9 条候选，8 条来自该段，只有 1 条通过官方 PDF 核验。温州医科大学 Q3338511 的 26.40 亿元保留为新闻候选。未从其他段推断缺失校名。
- .cache/ur/import 中对既有 batch1 仅筛 Q263932，17 条明确匹配且数值有效的投档线进入同一契约。没有重新运行原采集。该校的捐赠指标未在本流程采集，不赋零。
- 本地 OpenCode 1.19.6 以 --pure run 模式连接本机回环模拟提供方，收到了复核决策及测试输入输出合计 25 tokens。只验证 CLI 与协议，未连接真实模型、未验证推理质量，也没有在 227 启动 OpenCode。
