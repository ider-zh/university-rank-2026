# 高考录取线生产验收

2026-12-21，北京时间。发布基线 `c87364e`，普通快进至 `1512c8b`（包含 `06eed2e`），再快进至 [4d0e337b59060bdd81be694db8c2785c508308f3](https://github.com/ider-zh/university-rank-2026/commit/4d0e337b59060bdd81be694db8c2785c508308f3)。两次均复核远端主线，按项目已有 main → Cloudflare 流程自动构建。第二次修复英文单条记录的单复数，补充本地和线上断言。未强推、未修改分支保护、未改录取数据、未恢复趋势，生产验收为只读。

## 覆盖和路由

[全站档案核对表](../gaokao-inline-catalog.tsv) · [逐校码覆盖表](../gaokao-inline-coverage.tsv) · [原始开发验收](../gaokao-inline.md)

1,000 所榜单高校中 27 所有核验映射，2025 年覆盖 27 所，2026 年覆盖 26 所。其余 973 所不挂分数线。两年合计 2,885 个招生校码，其余 2,858 个没有对应榜单档案，保留以校码定位的本校详情。所有已绑定校码从搜索结果、原地址和直接输入进入榜单档案。清华和北大中英文使用含校友区的静态页，其他 25 所使用 QID 动态档案。日文分数线控件沿用日语，学校正文使用中文档案。

## 生产传播与核对

北京时间 13:20:28 在清华生产详情观察到分数线资源从 `Gaokao.CGhv5pzD.js` 切到本地最终构建同名的 `Gaokao.DFool91S.js`。生产英文搜索单条结果显示 “1 record”。通过 Chrome 正常页面请求核对 2,885 项校名目录、2025 年吉林和北京、2026 年吉林共四份 JSON，与本地构建逐项相同。六个三语旧入口均实测跳转清华本页并保留 2025 年吉林筛选。最初的 Python urllib 静态请求返回 403，数据比对采用页面实际加载的响应，未修改访问策略。证据文件与 18 张截图仅存本地，避免因报告再次触发站点部署。

## 生产页面

下表数字为吉林院校及专业组线条数、专业线条数。除香港城市大学采用 2025 年外，样本均为 2026 年。

|高校|院校及组线|专业线|截图|
|---|---:|---:|---|
|[清华大学](https://www.unirank.net/zh/university/Q16955/?province=22#gaokao)|8|23|[档案](tsinghua-profile.png) · [分数线](tsinghua.png) · [新闻](tsinghua-news.png)|
|[北京大学](https://www.unirank.net/en/university/Q16952/?province=22#gaokao)|6|28|[中文动态](peking-zh.png) · [英文静态](peking-en.png)|
|[哈尔滨工业大学](https://www.unirank.net/zh/university/?id=Q632558&province=22#gaokao)|11|20|[本部](hit.png)|
|[哈尔滨工业大学（威海）](https://www.unirank.net/zh/university/?school=1457&province=22#gaokao)|5|8|[威海](hit-1457.png)|
|[哈尔滨工业大学（深圳）](https://www.unirank.net/zh/university/?school=3255&province=22#gaokao)|3|6|[深圳](hit-3255.png)|
|[香港中文大学](https://www.unirank.net/en/university/?id=Q15570&province=22#gaokao)|2|6|[英文](cuhk.png)|
|[香港城市大学](https://www.unirank.net/zh/university/?id=Q787360&province=22#gaokao)|2|4|[中文](cityu.png)|
|[牛津大学](https://www.unirank.net/en/university/Q34433/)|—|—|[海外对照，隐藏模块](oxford.png)|

- [清华旧链接](https://www.unirank.net/zh/gaokao/school/?school=140&year=2026&province=22&subject=物理类&batch=本科批&q=计算机类) 保留年份、吉林、物理类、本科批和计算机类。手机展开专业 026 并刷新后仍显示最低分 707、组线 696、组线位次 53。[中文](tsinghua-mobile.png) · [关联组线](major-mobile.png) · [切英文](english-mobile.png)
- 清华从 2026 年吉林切至 [2025 年吉林](https://www.unirank.net/zh/university/Q16955/?year=2025&province=22#gaokao) 为 7 和 25 条，再切至 [2025 年北京](https://www.unirank.net/zh/university/Q16955/?year=2025&province=11#gaokao) 为 4 和 20 条。[切年](tsinghua-2025.png) · [切省](tsinghua-beijing.png) · [榜单搜索](search-mobile.png)
- 生产 Chrome 直接读取 [清华新闻](https://api.unirank.net/api/v1/schools/Q16955/news)、[北大新闻](https://api.unirank.net/api/v1/schools/Q16952/news)、[牛津新闻](https://api.unirank.net/api/v1/schools/Q34433/news)，校验 HTTP 200、返回 QID 和首条展示链接。在哈工大和香港两校收到同校空列表，页面隐藏新闻。哈工大没有已发布 Hero 照片及相册，页面保留真实档案，其他抽检榜单学校的 Hero 和相册图片正常解码，清华灯箱可打开和关闭。
- [生产浏览器结果与时间记录](results.json) · [线上数据比对与三语旧链接](deployment.json) · [日语截图](ja-mobile.png)。手机用 390 × 844 的 Chrome 视口模拟，桌面为 1440 × 960。

## 回归记录

- `npm run build` 通过数据验证并生成 26 页。`npm run check` 为 0 错误、0 警告、13 条提示。Windows 本地 JSON 使用仓库 LF 字节，python3 指向本机 Python。
- 分数线、相册构建、相册、榜单、新闻和校徽共 73 项测试在完整构建后全部通过。相册产物有 813 校、831 图。
- `python tests/gaokao-browser.py --channel chrome --matrix` 逐项校验 27 个绑定校码 × 中英双语的搜索目标及两种入口，共 54 条搜索链接和 108 次校码进入。验证学校名称、信息卡、新闻组件、分数线、静态校友区。另测 390、768、1440 像素宽度、刷新、后退、切校、空值、失败重试、无数据和三语切换。该轮新闻使用本地响应。
- `python tests/gaokao-live.py --channel chrome --output reports/gaokao-live-4d0e337` 使用生产站和真实新闻接口。生产抽测学校及原始 URL 见上表和 results.json。
