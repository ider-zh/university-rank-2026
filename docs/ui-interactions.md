# UniRank 界面与交互回归

## 阅读与导航

- `src/layouts/Layout.astro` 在首屏渲染前执行 `src/lib/appearance.js`。根节点的 `data-appearance` 记录用户偏好，`data-theme` 记录最终使用的颜色方案。默认跟随系统，手动选择浅色或深色写入当前站点的 `unirank.appearance`。恢复跟随系统会删除这个键。存储不可用时仍可在当前页切换。
- `src/styles/appearance.css` 提供界面配色和交互反馈。原生选择器与可见控件应等宽。WebKit 可能根据最长选项扩大透明的原生菜单，回归时请同时检查外观和地区菜单的实际点击范围。
- `src/lib/reading-nav.mjs` 在长校页滚过校头并上滑时显示紧凑导航。它复用当前页的语言切换与返回榜单链接。招生表头读取 `--school-nav-offset`，无需硬编码导航高度。进入分区、打开相册或使用键盘时检查焦点与遮挡。
- 语言切换保留路径、查询参数和片段。比较链接只分享语言和公开校号。浏览历史单独保存原榜单的条件和位置。缺少 Navigation API 或没有对应的历史记录时，校页保留普通榜单链接。

## 校页与榜单

| 入口 | 应当看见 |
| --- | --- |
| `/zh/#rankings` | 手机展开行的五项数值对应 0 至 100 的条长。勾选两校后可从底栏直接进入比较。实际名次决定前三标记。 |
| `/en/university/Q13371/` | 校园相册、按指标展开的定义和校友列表。系统减少动态效果时可手动切换相片。 |
| `/ja/university/?id=Q13371` | 大字下相册按钮允许换行。上滑出现的校名和榜单入口不遮住滚动表头。 |
| `/zh/university/?id=Q581046` | 无图布局和可展开的列表简介。只对明确且重复的星号分隔符做结构化展示，保持文本转义。 |
| `/zh/university/Q16952/?year=2026#gaokao` | 先选年份，超过 10 个可选省份时使用搜索网格。有效的链接省份优先，只将手动选择或清除记入本地。 |
| `/zh/university/?id=Q1432030&year=2026&province=41#gaokao` | 专业表头在文档滚动中可见，每页 10 条，宽屏和窄屏展示同一组数据。 |

社交账号、课程与人物、学位点、教育统计分别遵循[社交账号](school-detail-social.md)、[课程和人物](school-extras.md)、[学位与重点学科](school-degrees.md)、[教育统计](school-stats.md)的接入规则。审核数据缺失时，保留学校原有内容，省略对应的补充区和目录项。已核实的 0 与空值分开处理。

## 复验

在已准备项目依赖、Python Playwright、Chrome 和本地数据的工作树根目录运行。以下示例使用 PowerShell，默认读取构建生成的 `dist`。使用其他输出目录时，相应修改 `--dist` 和 `UNIRANK_TEST_DIST`。

```powershell
npm.cmd run build
npm.cmd run check
$env:UNIRANK_TEST_DIST = (Resolve-Path -LiteralPath dist).Path
node --test tests/*.test.mjs
foreach ($name in @('appearance','ranking','school-detail','school-extras','school-stats','school-academics')) {
    python -B "tests/$name-browser.py" --dist dist --channel chrome
    if ($LASTEXITCODE -ne 0) { throw "$name failed" }
}
```

若已有 Playwright 的 WebKit 运行时，可用 `python -B tests/appearance-browser.py --dist dist --engine webkit` 补测。学校补充数据的回归使用拦截响应，在浏览器中构造样例。人物简介需覆盖触摸后立即按空格、按键重复和移走焦点。不要把测试数据写入公开目录。
