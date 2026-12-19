# 校园相册线上恢复复核 · 2026-12-19

**结论：负责人 e1030 的“无需拦截、相册公开”决定已在生产生效。30 校 48 张已授权照片、30 份清单、院校页面均可公开访问；旧 302 已全部撤销；未改 Hero、语言切换或其他改版；未代签。**

本报告取代 `campus-album-122-gate.md` 与 `campus-album-120-verification.json` 中的隔离状态。旧报告保留为历史记录，不再代表线上现状。

## 一、线上复核

- 生产：https://www.unirank.net
- 数据版本：`catalog-20260913T072051Z`
- 仓库：`campus-gate-main`，detached `dcc4f7d`（与 `origin/main` 同点）
- 复核时间：2026-12-19（北京时间）
- 负责人原话：“无需拦截, 现在首要任务是为所有学校提供可访问的相册照片, 不要对图片访问进行任何限制。”

| 项目 | 结果 |
|---|---:|
| 相册学校 | 30 / 1000 所 catalog 学校 |
| 照片 | 48 张（27 校各 1、MIT 2、斯坦福 3、哈佛 16） |
| 清单 URL | 30 / 30 返回 200 `application/json` |
| 图片 URL | 48 / 48 返回 200 `image/webp` |
| 字节校验 | 78 / 78 URL 通过，48 / 48 SHA-256 与文件名一致 |
| 旧相册 302 | `public/_redirects` 中 `/campus/` 规则 0 条 |
| 浏览器渲染 | 95 / 95 通过，0 页面异常、0 横向溢出、95 / 95 有 h1 |
| 审核字段外泄 | 公开清单 0 处 `reviewed/reviewer/reviewedAt/affiliationVerified` |
| 许可状态 | 48 / 48 `licensed`，署名与许可链接 48 / 48 完整 |

浏览器覆盖：中文桌面 1440（30 校）、中文手机 390（30 校）、英文手机 390（30 校）、英文桌面 1440（5 校样本）。精选 6 校走静态详情页，其余 24 校走 `/zh/university/?id=<QID>` 或 `/en/university/?id=<QID>` SPA 路由；此前“25 所非精选校失败”是脚本把 SPA 当成静态页造成的假失败，已按真实路由重跑。

## 二、逐校覆盖

| 学校 | QID | 照片 | 路由 | 线上入口 |
|---|---|---:|---|---|
| 哈佛大学 | `Q13371` | 16 | 静态 | [中文](https://www.unirank.net/zh/university/Q13371/) · [English](https://www.unirank.net/en/university/Q13371/) |
| 斯坦福大学 | `Q41506` | 3 | 静态 | [中文](https://www.unirank.net/zh/university/Q41506/) · [English](https://www.unirank.net/en/university/Q41506/) |
| 麻省理工学院 | `Q49108` | 2 | SPA | [中文](https://www.unirank.net/zh/university/?id=Q49108) · [English](https://www.unirank.net/en/university/?id=Q49108) |
| 爱丁堡大学 | `Q160302` | 1 | SPA | [中文](https://www.unirank.net/zh/university/?id=Q160302) · [English](https://www.unirank.net/en/university/?id=Q160302) |
| 北京大学 | `Q16952` | 1 | 静态 | [中文](https://www.unirank.net/zh/university/Q16952/) · [English](https://www.unirank.net/en/university/Q16952/) |
| 宾夕法尼亚州立大学 | `Q739627` | 1 | SPA | [中文](https://www.unirank.net/zh/university/?id=Q739627) · [English](https://www.unirank.net/en/university/?id=Q739627) |
| 得克萨斯大学奥斯汀分校 | `Q49213` | 1 | SPA | [中文](https://www.unirank.net/zh/university/?id=Q49213) · [English](https://www.unirank.net/en/university/?id=Q49213) |
| 复旦大学 | `Q495015` | 1 | SPA | [中文](https://www.unirank.net/zh/university/?id=Q495015) · [English](https://www.unirank.net/en/university/?id=Q495015) |
| 吉林大学 | `Q1432030` | 1 | SPA | [中文](https://www.unirank.net/zh/university/?id=Q1432030) · [English](https://www.unirank.net/en/university/?id=Q1432030) |
| 加州大学伯克利分校 | `Q168756` | 1 | SPA | [中文](https://www.unirank.net/zh/university/?id=Q168756) · [English](https://www.unirank.net/en/university/?id=Q168756) |
| 加州大学旧金山分校医学院 | `Q1061104` | 1 | SPA | [中文](https://www.unirank.net/zh/university/?id=Q1061104) · [English](https://www.unirank.net/en/university/?id=Q1061104) |
| 加州大学洛杉矶分校 | `Q174710` | 1 | SPA | [中文](https://www.unirank.net/zh/university/?id=Q174710) · [English](https://www.unirank.net/en/university/?id=Q174710) |
| 加州理工学院 | `Q161562` | 1 | SPA | [中文](https://www.unirank.net/zh/university/?id=Q161562) · [English](https://www.unirank.net/en/university/?id=Q161562) |
| 剑桥大学 | `Q35794` | 1 | SPA | [中文](https://www.unirank.net/zh/university/?id=Q35794) · [English](https://www.unirank.net/en/university/?id=Q35794) |
| 卡内基梅隆大学 | `Q190080` | 1 | SPA | [中文](https://www.unirank.net/zh/university/?id=Q190080) · [English](https://www.unirank.net/en/university/?id=Q190080) |
| 伦敦大学 | `Q170027` | 1 | SPA | [中文](https://www.unirank.net/zh/university/?id=Q170027) · [English](https://www.unirank.net/en/university/?id=Q170027) |
| 伦敦大学学院 | `Q193196` | 1 | SPA | [中文](https://www.unirank.net/zh/university/?id=Q193196) · [English](https://www.unirank.net/en/university/?id=Q193196) |
| 伦敦帝国学院 | `Q189022` | 1 | SPA | [中文](https://www.unirank.net/zh/university/?id=Q189022) · [English](https://www.unirank.net/en/university/?id=Q189022) |
| 伦敦政治经济学院 | `Q174570` | 1 | SPA | [中文](https://www.unirank.net/zh/university/?id=Q174570) · [English](https://www.unirank.net/en/university/?id=Q174570) |
| 马萨诸塞州立大学艾莫斯特分校 | `Q15142` | 1 | SPA | [中文](https://www.unirank.net/zh/university/?id=Q15142) · [English](https://www.unirank.net/en/university/?id=Q15142) |
| 牛津大学 | `Q34433` | 1 | 静态 | [中文](https://www.unirank.net/zh/university/Q34433/) · [English](https://www.unirank.net/en/university/Q34433/) |
| 清华大学 | `Q16955` | 1 | 静态 | [中文](https://www.unirank.net/zh/university/Q16955/) · [English](https://www.unirank.net/en/university/Q16955/) |
| 山东大学 | `Q604470` | 1 | SPA | [中文](https://www.unirank.net/zh/university/?id=Q604470) · [English](https://www.unirank.net/en/university/?id=Q604470) |
| 圣迭戈加利福尼亚大学 | `Q622664` | 1 | SPA | [中文](https://www.unirank.net/zh/university/?id=Q622664) · [English](https://www.unirank.net/en/university/?id=Q622664) |
| 伊利诺大学芝加哥分校 | `Q955764` | 1 | SPA | [中文](https://www.unirank.net/zh/university/?id=Q955764) · [English](https://www.unirank.net/en/university/?id=Q955764) |
| 伊利诺伊大学厄巴纳-香槟分校 | `Q457281` | 1 | SPA | [中文](https://www.unirank.net/zh/university/?id=Q457281) · [English](https://www.unirank.net/en/university/?id=Q457281) |
| 约翰·霍普金斯大学 | `Q193727` | 1 | SPA | [中文](https://www.unirank.net/zh/university/?id=Q193727) · [English](https://www.unirank.net/en/university/?id=Q193727) |
| 中国科学技术大学 | `Q1074103` | 1 | SPA | [中文](https://www.unirank.net/zh/university/?id=Q1074103) · [English](https://www.unirank.net/en/university/?id=Q1074103) |
| 中山大学 | `Q178972` | 1 | SPA | [中文](https://www.unirank.net/zh/university/?id=Q178972) · [English](https://www.unirank.net/en/university/?id=Q178972) |
| 佐治亚理工学院 | `Q864855` | 1 | SPA | [中文](https://www.unirank.net/zh/university/?id=Q864855) · [English](https://www.unirank.net/en/university/?id=Q864855) |

## 三、交互与失败回退

- 哈佛 16 张：中文、英文各逐张点击 16 次，16 / 16 主图解码成功，计数 1/16 到 16/16 正确，图注与 alt 均非空。
- CDN 回退：阻断 `cdn.knogen.com` 后，哈佛中文、英文均自动切到站内同哈希副本，16 / 16 解码成功，0 页面异常。当前 CDN 正常时仍优先 CDN。
- 无相册学校：新加坡国立大学 `Q738236`（静态）与里昂高师 `Q10159`（SPA）在中英文下均不渲染空相册区块，h1、Hero、正文和新闻完整，0 异常、0 横向溢出。
- 窄屏：320px 下哈佛 16 图、MIT 2 图均正常，0 横向溢出。
- 移动端图注：中文页显示中文图注，英文页显示英文图注；48 张照片的三语图注数据齐全（zh / en / ja 各 48 条）。

## 四、缺口与未决

1. **三语 UI 未落地。** 站点只有 `zh` / `en` 路由；`/ja/university/...` 返回 200，但实际渲染中文首页，没有相册。日文图注 48 / 48 存在，但组件只取 `caption[0]`（zh）或 `caption[1]`（en），日文永远不会显示。若“三语”指完整日文页面，需要新增 `/ja` 路由与 UI，不能靠现有实现冒充。
2. **相册只覆盖 30 / 1000 所学校。** 其余 970 所没有已授权照片，页面正常但无相册。若“所有学校”指 1000 所都有相册，缺口是 970 所、素材未授权，不能用占位图或第三方图补。
3. **48 / 48 仍无真实审核签署。** `archives/campus-release` 保留真实字段原值，公开清单按设计不外泄；本次未补 `reviewer/reviewedAt/affiliationVerified`，也未代签。公开授权与审核记录如何呈现仍需负责人定文案。
4. **`Q13371/29f56e0aa44e` 校属视觉证据不足**（事项 130：自行车特写无可见校属标识），是否在页面加“校属待核”提示未定。
5. **缺失清单的响应是 200 HTML。** 不存在相册的学校请求 `/media/.../campus/<QID>.json` 会拿到 SPA 的 HTML 200，组件 `response.json()` 失败后静默不渲染相册；用户无感，但网络面板会出现一次 JSON 解析失败。属轻微技术债，不影响本次公开。

## 五、构建与部署

- `astro.config.mjs` 的 `campus-release` 集成在 `astro:config:setup` 的 `build` / `dev` 阶段调用 `exportSite`，因此 `npm run build` 会自动导出相册文件；`package.json` 没有 `prebuild` 不是缺口。
- 本次未重新部署、未推送、未改 main、未改榜单/高考/Hero/语言切换；只做线上复核并补报告与截图。
- 未再执行任何 CDN 或存储 DELETE，未改桶权限，未删源件。此前两次 DELETE 仅针对哈佛 `d81f7b...`，均 403，无成功写入；当前负责人已允许公开访问，不再做限制。

## 六、证据

- 逐校清单：`reports/campus-album-live-coverage-20261219.csv`
- 机器可读汇总：`reports/campus-album-live-20261219.json`
- 截图：`reports/screenshots/campus-release-live-20261219/`
  - `harvard-zh-mobile.png`、`harvard-en-mobile.png`、`harvard-zh-desktop.png`
  - `mit-zh-mobile.png`、`stanford-zh-mobile.png`
  - `nus-noalbum-zh-mobile.png`
- 复验脚本（临时目录，不随仓库交付）：
  - `G:\Users\ider\AppData\Local\Temp\4\pwprobe\verify-campus-render2.mjs`（30 校真实路由）
  - `...\check-harvard-slides.mjs`（16 张逐张 + CDN 阻断）
  - `...\check-en-all.mjs`（英文 30 校）
  - `...\check-noalbum.mjs`（无相册回退）
