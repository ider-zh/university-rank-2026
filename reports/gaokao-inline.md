# 高校详情页高考录取线验收

2026-12-21 本地验收。基线 `origin/main c87364e1d2134561116dc53e759a99d4cdeca196`，分支 `jack/gaokao-inline-university`。未推送、部署或写入生产。

## 覆盖

[榜单 1,000 校逐项核对](gaokao-inline-catalog.tsv) · [两年 2,885 个校码逐校统计](gaokao-inline-coverage.tsv) · [QID 白名单](../src/data/gaokao-links.json)

|年份|全部校码|院校及组线|专业线|绑定榜单高校|绑定院校及组线|绑定专业线|
|---|---:|---:|---:|---:|---:|---:|
|2025|2,880|177,096|777,901|27|4,599|17,807|
|2026|2,810|159,818|406,027|26|4,362|8,800|

两年合并后，榜单高校绑定 27 所，原有内地 25 所全部保留，新增香港 2 所。973 所没有可靠对应，详情页隐藏该模块。其余 2,858 个招生校码按原校名和代码各自提供校码详情，未编造 QID、排名或校史。年度统计留空表示该年没有记录。数字为原始记录条数，非人数。

- 新增香港中文大学 Q15570 ↔ [1220](https://static-data.gaokao.cn/www/2.0/school/1220/info.json)，核对 `province_name=香港`、`school_site=www.cuhk.edu.hk`、榜单档案网站 `cuhk.edu.hk` 及两年分片，独立排除深圳 3202。
- 新增香港城市大学 Q787360 ↔ [1221](https://static-data.gaokao.cn/www/2.0/school/1221/info.json)，核对 `province_name=香港`、`school_site=www.cityu.edu.hk`、榜单档案网站 `cityu.edu.hk` 及 2025 分片，独立排除东莞 3687。该校只显示 2025 年。
- 榜单香港大学、香港理工大学、香港科技大学、香港浸会大学及 12 所台湾高校均无可核实的对应校码。广州 3674、北师香港浸会大学 1275 等独立保留。西北大学 37 与美国 Q309350、南非 Q1998811 同名，东北大学 134 与美国 Q37548 同名，均排除。
- 逐分片校验实际行、校名一致性、拆分文件校码及学校与招生省索引。校名一致只产生复核候选，运行时仅使用白名单。校码是招生数据内的学校标识，前台只展示校名及实际专业代码。

## 入口和交互

- `/zh/university/Q16955/` 和 `/en/university/?id=Q16952` 均在 Hero 下方显示同一组件。面板按年获取学校省份索引，选省后只取对应分片，按校码过滤两类行，核对分片校名。年份、省、科类、批次、专业关键词、两张表独立分页和展开行均由 URL 恢复。切校清空旧状态，取消未完成的分片请求。
- 榜单搜索框按名称检索招生院校和校区。校码详情示例为 `/zh/university/?school=1457&province=22#gaokao`。已核实分开招生的哈工大威海和深圳、山东大学威海、北师大珠海、人大苏州从主校提示直达各自详情。
- 三语旧 `/gaokao/`、`/gaokao/school/` 仅保留静态跳转壳。带校码的旧链接转入对应高校，保留可用筛选。没有指定院校的目录转到榜单搜索，原招生省和筛选继续传给搜索结果。日文筛选、表头及提示保持日文，学校档案沿用已有中文版本，原始招生字段保留中文。
- 移除详情页、首页及页脚中的来源、内部标识、复核提示。许可署名集中在原授权页。修复相册初始化引起的整页滚动，缩略图仅横向移动。未修改新闻接口、榜单计算或录取数据。不提供跨年趋势。

## 本地复验

1. `npm ci`，`npm run build` 通过全部数据校验并构建 26 页。Windows 检出时按 Git 原文件恢复已跟踪 JSON 的 LF，验证字节数与校验值，未提交数据文件换行差异。临时将 python3 指向本机 Python 3.14。
2. `npm run check` 为 0 错误、0 警告、13 条提示。`node scripts/gaokao/schools.mjs` 可重建两份清单。检查静态 HTML，六个旧入口无分数线组件，页面无旧入口链接，生成的校码目录与清单逐项一致。
3. `node --test tests/gaokao*.test.mjs tests/school-news.test.mjs tests/news-details.test.mjs tests/ranking*.test.mjs tests/school-logo.test.mjs tests/campus-site.test.mjs tests/campus-album.test.mjs` 共 67 项通过。
4. `python tests/gaokao-browser.py --channel chrome --screenshots reports/screenshots/gaokao-inline` 用本地静态站和仓库真实分片、Hero、相册测试。新闻用本地测试响应验证渲染、锚点和语言切换，未验证线上新闻可用性。设备为 Chrome 视口模拟，宽 390、768、1440 像素，页面无横向溢出。
5. 清华吉林 2026 物理类本科批专业 026 最低分 707，关联组 008 最低分 696、最低位次 53。2025 吉林专业样本最低分 716。北大吉林 2026 有 6 条院校及组线、28 条专业线。哈工大本部 34、威海 1457、深圳 3255 分别为 11、5、3 条院校及组线。另测北大医学部 1217、香港两校、无数据牛津和美国西北大学、缺位次、歧义关联、无专业线、加载失败重试、刷新、浏览器后退、切校、榜单检索、相册弹窗与关闭。

## 截图

[清华详情首屏](screenshots/gaokao-inline/1440-integrated.png) · [桌面分数线](screenshots/gaokao-inline/1440-tsinghua.png) · [手机分数线](screenshots/gaokao-inline/390-tsinghua.png) · [手机专业线](screenshots/gaokao-inline/390-major.png) · [北大英文](screenshots/gaokao-inline/390-peking.png) · [日语 2025](screenshots/gaokao-inline/768-ja-2025.png) · [哈工大本部](screenshots/gaokao-inline/campus-34.png) · [威海](screenshots/gaokao-inline/campus-1457.png)
