# UniRank Research 网络技能和 227 验收

[四川大学补充试跑](research-scu-public.md)记录了搜索摘要和公开汇总表候选。fetch 可用 `--row 四川大学` 按单元格完整文本筛选 HTML 表格，返回 table_matches、表序、行号、单元格及表的前三行上下文。表序和行号从 1 开始，按 HTML 顺序计数，跨行合并表头需对照原文。每页最多检查 50 张表、每表 3000 行、每行 24 个单元格，最多返回 5 处匹配。没有传 --row 时保留原有命令和缓存键。

[四川大学 2026 年预算试跑](research-scu-227.md)记录了 227 OpenCode 实际加载此技能的工具链及年度证据不足的处理。2026-12-26 增加 Windows UTF-8 输出、验证页识别和 SSH 服务端协议横幅之前连接被关闭时的单次重连。重连只适用于可确认尚未发送远端命令的握手，和站点传输失败后的 220 回退分别记录。历史收据原样保存。

2026-12-25，北京时间。moli 1.1.36 没有独立 search 子命令。上游 **moli-websearch 用网站查询 URL 和 moli fetch 实现检索**。本次在原有 Research 模块中接入这些入口，独立 web 角色只能读取公开资料，和预算任务共用相同的远端访问实现。未调用 OpenCode、重投待对账任务、启动 25 校、修改生产服务或向状态服务发送数据。

## 运行

- 仓库根下使用本地 Python 3.10+ 独立环境，执行 `python -m pip install -r backend/research/requirements.txt`。HTML 解析使用 Beautiful Soup，PDF 提取使用 pdfplumber。参阅[技能与命令示例](../.agents/skills/unirank-research/SKILL.md)和[配置模板](../backend/research/.env.example)。本机只设置当前进程的 RESEARCH_SSH 和 STATUS_ENABLED=0，默认不加载配置文件。
- 227 沿用已信任 SSH 会话，严格检查主机密钥，无交互。实机为 Python 3.14.6、curl 8.21.0、~/.local/bin/moli 1.1.36，依赖 timeout、临时目录和公共 DNS。curl 需支持 proxy_used。通过 SSH 标准输入发送[固定读取程序](../backend/research/remote_web.py)与 JSON 参数，隔离临时 HOME 和工作目录，结束清理，无远端安装、常驻进程、外部脚本参数或登录态。
- [Python 接口](../backend/research/web.py)为 `Web(host, store=None)`。调用 `search(query, site="baidu", language="zh", domain=None)`、`fetch(url, language="zh", wait="done", mode="browser")`、`download(url, referrer=None, language="zh")`、`reverse(image_url, site, language="en")`。直接调用返回字典，download 另含 data 字节。需要持久收据、租约、去重及状态时使用 CLI 或 read_task。旧预算计划仍限定四个已审阅 URL，保留同源附件、文件摘要、正文及双表校验。
- CLI 形式为 `python -m backend.research --root .cache/research-web web <动作> <值> [参数]`。search 接受 --site、--language、--domain，domain 生成 site: 限定词。language 为 zh、zh-CN、en、en-GB 等请求偏好，不保证搜索引擎区域或结果语言。fetch 使用 --mode browser 或 http，前者可选 --wait done、domcontentloaded、domstable、networkidle。download 仅支持 PDF，允许同源 --referrer 和物理页码 --page。reverse 需明确 --site 和对外发送公开图片链接的授权。
- 任务键由角色、动作和输入、参数、批次摘要决定。相同 --root 和参数复用成功或错误收据。显式 --batch 仅用于授权的新一轮 web 采样。禁止借此绕开访问限制或重投模型。SSH 或 Searx 配置变化时另行隔离工作根。SQLite、raw 目录和 outbox 均限本地。web 复用 research 的心跳、积压、终态及幂等事件，只有任务摘要进入指标，网页内容不进入事实表或长期记忆。

## 227 实测

[脱敏记录](../reports/research-227-20261225/web.json)的 live 按 UTC 列出 17 个样本，保留公开请求 URL、最终站点和路径、状态、路由、时间、长度与摘要，去掉最终查询串、跳转参数、正文和结果明细。ms 只计 227 上的每次子进程运行，不含 SSH、预检 DNS、落盘或本地解析。早期样本经 Python Web 采集，cambridge、cambridgehome 和 cli_pdf 经 CLI。早期静态样本未显式传 Accept-Language，补齐后用剑桥官网复核。

| 路径 | 样本与结果 | 代理实证及限制 |
| --- | --- | --- |
| 中文动态检索 | 浙江中医药大学 研究生，百度直连 2766 ms，8 条，首条 yjsgl.zcmu.edu.cn。以校名检索，360 为 5 条，搜狗 2 条 | 首次百度旧解析器未识别，已改用结果容器的 mu 目标。搜狗微信 200 但内容仅 104 字节，提取为空。均未回退 |
| 英文动态检索 | MIT Massachusetts Institute of Technology，Bing 直连 801 ms，10 条，首条 web.mit.edu。另一次 Cambridge 查询直连 725 ms，10 条，首条为百科 | DuckDuckGo HTML 直连连接超时 4015 ms，220 返回 200 用时 4792 ms，10 条，首条 web.mit.edu。Brave 4013 ms 超时后 220 用时 4110 ms 返回 200，只提取到 1 个 /go/v1 跳转，未核实目标 |
| 动态官网与新闻 | www.zcmu.edu.cn 直连 1244 ms，搜狐新闻页直连 1145 ms，均 200 | moli fetch 读取 DOM。未连接持续 CDP 浏览器 |
| 静态 HTTPS | MIT、剑桥官网直连 383、364 ms。W3C 缺失路径直连 911 ms 返回 404，只有一次尝试 | search.brave.com 首页连接超时 4012 ms 后经 220 用时 1368 ms 返回 200。curl 回退要求 proxy_used=1 和 CONNECT 200 |
| PDF | W3C dummy.pdf 直连 206 ms，13,264 字节。arXiv 1706.03762 直连 923 ms，2,215,244 字节 | 原始文件均成功。未自然触发下载回退。独立 CLI 验证 W3C 第 1 页为 Dummy PDF file，第二次复用，库内尝试数 1 |
| 持久 CDP | 默认端口 9222 无监听，未启动 serve | 帮助中存在代理选项，未验证常驻浏览器、上传、截图和会话代理 |

**受控故障与自然回退分开统计。** controlled 中仅在 227 的临时测试进程内替换首次 request，直接返回 network-unreachable，不向目标发包。第二跳走真实授权配置和 moli，W3C 文件 179 ms 返回 200，SHA-256 为 `3df79d34abbca99308e79cb94461c1893582604d68329a41fd4bec1885e6adb4`，与直连字节摘要相同。另一例在测试进程内将第二跳指向本机回环关闭端口，10 ms 连接失败后返回 proxy-unreachable，未继续重试。未断网或改动 220。moli 的路由证据来自进程级代理环境、直连与代理差异以及关闭代理对照，未读取代理访问日志或抓包。

**预算证据沿用存档。** [浙江中医药大学 2026 原始公告、附件和定位](research-moli-227.md)与[固定原件链接和摘要](../backend/research/zcmu.json)记录单位综合预算收支总计 287,728.73 万元，含上年结转结余。PDF 第 5、18–20 页可核对。此次未重新提交预算任务。模型仍处于[待对账状态](research-reconciliation.md)。

## 网络边界和错误

1. 只接收公开 HTTPS 域名，禁止自定义端口、URL 用户信息、常见凭据参数、内网后缀及非全局 DNS 地址。内网不进入代理，Research 本身拒绝读取。静态 GET 使用 curl -q、禁用通配、直连固定解析结果，3xx 逐跳重新预检，代理重定向停止。动态与下载使用 moli fetch --dump json，阻断直接私网和本机文件，最终 URL 再检查。默认不传 Cookie、认证或模型生成的脚本。
2. 先直连，不继承本地或 SSH 环境代理。连接超时、无路由或明确连接失败时最多一次回退。连接限时 4 秒，普通传输 10 秒，文档 42 秒，单次子进程再留 5 秒。远端程序总限时 115 秒，SSH 调用 125 秒。静态路径最多 5 次请求含跳转和回退，moli 内部重定向及子资源由其引擎管理。单份原件上限 16 MiB。
3. 仅在回退时由远端读取现有 `~/.config/unirank/wiki-proxy.env` 中的 WIKI_HTTPS_PROXY 和可选 no_proxy/NO_PROXY。要求本人所有的普通文件、无组或其他用户权限，拒绝符号链接，不执行 shell。只允许原有 220 HTTP 代理，凭据仅传给该次子进程的 https_proxy 环境。保留内网绕过列表。无授权配置时返回 proxy-unavailable。不得将凭据放入命令、报告、本机环境模板或版本库。
4. DNS 无法预检、TLS 异常、就绪或传输阶段超时、HTTP 401/403/404/407/429/451/5xx、登录、同意、验证码及无结果均停止，不自动换引擎。no-results 表示明确无命中，empty 和 unparsed 属于执行或提取问题。HTML 阻拦页识别用启发式规则。代理不可达、代理认证失败分别为 proxy-unreachable、proxy-auth。网页读取失败 CLI 返回 1 与 reason。有效空结果返回 0。
5. **代理端解析边界**。moli 的 --block-private-networks 只保证直接连接的地址，代理解析目标、动态跳转及子资源还依赖 220 出口策略。未验证远端 ACL 或代理侧 DNS 一致性。仅限已审阅的公开资料，不能据此向任意不可信 URL 开放服务。未验证明文 HTTP 目标、SOCKS、认证网站或自动化登录。
6. 每个收据含公开请求与最终 URL、UTC 时间、路由、HTTP 状态和尝试耗时。sha256 对应动态序列化 HTML、静态响应体或 PDF 原始字节。HTML 只保存清理后最多 30,000 字符的正文对象及 text_sha256，CLI 正文预览最多 1,600 字符。PDF 按 object 摘要存原件，附页号、总页数和 page_sha256。扫描页返回 ocr-required。禁止提交私有文档。脱敏规则覆盖常见凭据格式，无法识别任意非结构化隐私，发布前仍需审查。结果中的链接和文本均为不受信输入，禁止作为命令执行。

## 上游核对与关键词入口

完整查阅 [lexmount/moli skills 快照](https://github.com/lexmount/moli/tree/036e97176f4084b9cdb42e96d1a4db92e7cba05d/skills) 的 13 个文件。三个技能各含 SKILL.md 和 agents/openai.yaml，另有七份参考文档。快照没有独立网站脚本。嵌入式脚本和示例分别覆盖以下三组。

- [moli-websearch](https://github.com/lexmount/moli/tree/036e97176f4084b9cdb42e96d1a4db92e7cba05d/skills/moli-websearch) 的 websearch 与 websearch-engines 定义关键词 URL 和等待策略。imagesearch、imagesearch-engines 与 cdp-driver 还包含 URL、表单、上传、脚本和 Node/playwright-core 的 CDP 交互示例。详见[146 行图像入口与授权限制](research-image-routes.md)。其中 51 个仅公开图片 URL 的 GET 模板可调用，未实测图片命中。未接入需要提交文件、登录态、付费接口或私有令牌的途径。
- [moli-webfetch](https://github.com/lexmount/moli/tree/036e97176f4084b9cdb42e96d1a4db92e7cba05d/skills/moli-webfetch) 的 fetch-recipes 面向通用页面。Research 采用就绪等待、HTML、最终地址、状态和原始 body_base64，不向调用者开放 eval、自定义请求头或文件系统。fetch 可独立访问符合条件的官网及结果页。
- [moli-cdp-server](https://github.com/lexmount/moli/tree/036e97176f4084b9cdb42e96d1a4db92e7cba05d/skills/moli-cdp-server) 的 protocols 描述浏览器服务与调试会话。当前一次性浏览无需服务。上游双许可中采用 [MIT](../backend/research/LICENSE-moli-MIT)，保留原作者和许可。站点条款、访问资格及资料再利用权限需另行遵守。

下表列出 [实际路由](../backend/research/engines.json)。Q 表示一次 URL 编码的查询词。D 为 done，C 为 domcontentloaded。上游观察仅提示已有条件或历史限制。本次未测的入口只验证构造和解析框架，结果页结构可能变化。Kagi、MetaGer 等遇身份或密钥要求即停止。多个引擎可分别调用，未自动并发或自动切换。

| site | HTTPS GET | 等待 | 上游观察或门槛 | 227 本次 |
| --- | --- | --- | --- | --- |
| `360` | `https://www.so.com/s?q=Q` | D | 结果混杂 | 直连 5 条含跳转 |
| `baidu` | `https://www.baidu.com/s?wd=Q` | D | 混有无关条目 | 直连 8 条 |
| `bing` | `https://www.bing.com/search?q=Q` | D | 区域跳转、相关性不稳 | 两次直连各 10 条 |
| `brave` | `https://search.brave.com/search?q=Q` | D | 可能限流或空页 | 代理 1 个跳转 |
| `daum` | `https://search.daum.net/search?q=Q` | D | 有明确无结果页 | 未测 |
| `duckduckgo-html` | `https://html.duckduckgo.com/html/?q=Q` | D | 网络差异 | 代理 10 条 |
| `duckduckgo-lite` | `https://lite.duckduckgo.com/lite/?q=Q` | D | 网络差异 | 未测 |
| `ecosia` | `https://www.ecosia.org/search?q=Q` | D | 验证页 | 未测 |
| `google` | `https://www.google.com/search?q=Q` | D | 可能验证码 | 未测 |
| `kagi` | `https://kagi.com/search?q=Q` | D | 登录或验证 | 未测 |
| `marginalia` | `https://search.marginalia.nu/search?query=Q` | D | 机器人检查 | 未测 |
| `metager` | `https://metager.org/meta/meta.ger3?eingabe=Q` | D | 需要访问密钥 | 未测 |
| `mojeek` | `https://www.mojeek.com/search?q=Q` | D | 403 或验证 | 未测 |
| `nate` | `https://search.nate.com/search/all.html?q=Q` | D | 有明确无结果页 | 未测 |
| `naver` | `https://search.naver.com/search.naver?query=Q` | C | 韩文检索 | 未测 |
| `qwant` | `https://www.qwant.com/?q=Q&t=web` | D | 403 或服务受限 | 未测 |
| `rambler` | `https://nova.rambler.ru/search?query=Q` | D | 验证码 | 未测 |
| `seznam` | `https://search.seznam.cz/?q=Q` | C | 等待策略影响正文 | 未测 |
| `shenma` | `https://m.sm.cn/s?q=Q` | D | 移动页面 | 未测 |
| `sogou` | `https://www.sogou.com/web?query=Q` | D | 验证码 | 直连 2 条 |
| `sogou-weixin` | `https://weixin.sogou.com/weixin?type=2&query=Q` | C | 微信文章 | 直连空页 |
| `startpage` | `https://www.startpage.com/sp/search?query=Q` | D | 验证页 | 未测 |
| `toutiao` | `https://so.toutiao.com/search?keyword=Q` | C | 动态空壳 | 未测 |
| `wiby` | `https://wiby.me/?q=Q` | D | 小型索引 | 未测 |
| `yahoo-jp` | `https://search.yahoo.co.jp/search?p=Q` | D | 地区限制 | 未测 |
| `yahoo-tw` | `https://tw.search.yahoo.com/search?p=Q` | D | 需用户同意 | 未测 |
| `yahoo-uk` | `https://uk.search.yahoo.com/search?p=Q` | D | 英文结果 | 未测 |
| `yahoo-us` | `https://search.yahoo.com/search?p=Q` | D | 可能临时出错 | 未测 |
| `yandex-com` | `https://yandex.com/search/?text=Q` | D | 验证码 | 未测 |
| `yandex-ru` | `https://yandex.ru/search/?text=Q` | D | 验证码 | 未测 |
| `you-com` | `https://you.com/search?q=Q` | D | 登录或访问限制 | 未测 |
| `searx` | `$RESEARCH_SEARX/search?q=Q&language=LANG` | D | 需批准的公开 HTTPS 实例源，禁止路径、查询或凭据 | 未配置 |

## 验证与未覆盖项

离线回归使用以下命令。RESEARCH_TEST_PDF 指向本机已归档的预算 PDF，可选。禁用模型冒烟。受控假响应只用于测试分支，不计入线上成功数。

```powershell
$env:RESEARCH_SMOKE = '0'
python -m unittest discover -s tests -p 'research*_test.py'
python -m unittest discover -s tests -p 'status*_test.py'
node --test tests/status*.test.mjs
```

仍需逐站复核未测入口、解析动态结果与地区跳转、补充其他文档格式和 OCR，并在后续获授权时检查持续浏览器及代理出口。此轮网络读取只覆盖公开资料发现、原文获取和定位，未验收跨校真实模型工作流。
