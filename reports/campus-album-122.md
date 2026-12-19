# 事项 122 · 30 校相册正式构建验收

2026-12-19，分支 `jack/unirank-campus-album`。本次负责人授权 30 校 48 张照片进入正式构建。所有图片均保留站内副本，共 16,692,008 字节。哈佛 16 张、斯坦福 3 张、MIT 2 张，其余 27 校各 1 张。本地构建与检查均未写入生产、上传图片、推送分支或改动排名数据。

## 授权、上限与署名

- [发布清单](../archives/campus-release/release-manifest.json) 的 `version=1`，批次授权字段为 `releaseBasis="owner-authorized"`、`releaseAuthorizedBy="负责人"`、`releaseAuthorizedAt="2026-12-19"`。指令只提供日期，按日记录。48 个 `items` 各含 `qid` 和完整 WebP `sha256`。同目录的 30 份 `<QID>.json` 保存原始 v1 元数据，`<QID>/<sha256>.webp` 是逐图校验的本地输入。新工作树无需依赖未跟踪的预览缓存或外部回执。
- 16 条 reviewed=true 与 32 条 reviewed=false 保留原值，48 条 reviewer、reviewedAt 均为 null，affiliationVerified 缺失。授权不修改审核状态、校属核验、存储或发布回执。构建只向浏览器提供展示字段和必要署名。
- 未发现每校截断到 16 的原代码。原正式导出只遍历哈佛注册项，哈佛源数据共 16 张。[release.mjs](../scripts/campus/release.mjs) 的 `selectReleased` 先核对授权组合、有效状态和署名，再按原顺序取前 `CAMPUS_MAX_PHOTOS` 张，默认 60。保留原评分、排序、低分和小图标记，包括 LSE 69 分、斯坦福 1280×320 全景。合成测试覆盖默认 60、自定义 17 和 70。
- [Astro 配置](../astro.config.mjs) 在 build 和 dev 开始时执行[正式导出](../scripts/campus/export-site.mjs)。[接口校验](../scripts/campus/interface.mjs) 对清单以外的组合拒绝准入。撤销后旧文件移至 `archives/campus-retired/`，防止构建复制残留。相册专用简体校验只转换中文槽，保留英文、日文和原始署名，支持重复构建。
- **缺作者、许可、许可链接或原作链接的条目清单为空。** 30 校逐图核对，CC BY-SA 36、CC BY 10、CC0 2，共 48 项。双语 `/image-credits/#<QID>` 各显示 48 项，保留作者、原作、原作链接、许可链接与本地副本。各语言相册统一链接至该校署名。后续缺许可信息的图会被单独排除并打印对象键。

## 分发和浏览器验证

[SchoolGallery](../src/components/SchoolGallery.tsx) 的哈佛缩略图及灯箱主地址为 `https://cdn.knogen.com:10444/buckets/unirank-campus/Q13371/<sha256>.webp`。两个视图共用失败记录，onError 触发后改用同哈希站内副本并移除该处理器。其余 29 校直接使用 `/media/catalog-20260913T072051Z/campus/<QID>/<sha256>.webp`。站内清单的 url 始终指向本地副本。[响应头](../public/_headers) 为中英文大学详情及查询入口增加指定 CDN 的 img-src，状态页原规则保持原样。

### 本次测试结果

- `npm.cmd run build` 在本分支的独立 LF 副本 `test-results/release-lf` 中成功。Windows 的 python3 由本机 Python 3 执行，避免 CRLF 改变既有清单数据的字节数。重复构建校验了含相册的 3,444 份显示 JSON。默认中英文各 6 个静态详情页及 1 个 SPA 入口，共生成 19 个 Astro 页面，含复制的状态页共 20 个 HTML。已将成品复制到工作树 `dist/`，5,165 文件复制成功。
- `node --test tests/campus-*.test.mjs` 在本工作树 49/49 通过。扫描 5,165 个文件，30 校 48 张逐项核对顺序、标记、图注、哈希与许可，站内相册目录恰为 30 JSON 和 48 WebP。候选与授权差集为 0，清单外哈希 0 命中、预览角标 0 命中。旧校徽分类 `Small images` 用完整单词区分于角标 `Small image`。反例覆盖撤销 MIT 单图、整校撤销，以及把未授权图片哈希放进 HTML、文件名和改名后的原图字节。
- LF 副本全量 Node 测试 114/114，使用 `node --import ../sharp.mjs --test --test-concurrency=3 tests/*.test.mjs`，预加载文件只关闭 Sharp 缓存。Python 测试 52/52。`npm.cmd run check` 检查 105 份文件，0 错误、0 警告，新闻模块 3 条提示。
- [浏览器验收脚本](../scripts/campus/accept-release.py) 通过。运行 `python scripts/campus/accept-release.py`，以本机回环 HTTP 服务器按成品 `_headers` 设置大学页 CSP。Chromium 逐校实测 30 个中文查询入口、五校英文查询入口及有图的五校中英文静态页。斯坦福同时有静态页和 SPA。核对标题、清单响应、图片解码、三语切换、全部 48 张的图注及 alt、灯箱翻页循环、退出与焦点恢复、手机两列与触控、双语署名页。新加坡国立大学两种路由、两种语言及模拟空清单均无相册区块。
- 哈佛 16 个真实 CDN GET 均为 200，逐一比对响应体 SHA-256 与 WebP 文件名一致，网格和灯箱加载成功。浏览器定向模拟 CDN 请求 `internetdisconnected`，站内保持在线，16 张全部回退并成功解码，三语灯箱逐图核对同哈希本地地址。另对第 2 张同时阻断 CDN 和本地副本，切换语言后仍仅各请求一次。其余 29 校未请求 CDN。全程未改系统 hosts，未进行线上部署。逐图取证由脚本写入 `test-results/release-sources.json`。

### 五校截图

[截图目录](screenshots/campus-release/) 记录中文 SPA 相册区块。桌面视口 1440×1100，手机模拟视口 390×844。手机截图保留完整两列相册，长图超出单屏高度。哈佛截图取自 CDN 断连场景。

|学校|张数|桌面|手机|
|---|---:|---|---|
|哈佛|16|[桌面](screenshots/campus-release/harvard-desktop.png)|[手机](screenshots/campus-release/harvard-mobile.png)|
|斯坦福|3|[桌面](screenshots/campus-release/stanford-desktop.png)|[手机](screenshots/campus-release/stanford-mobile.png)|
|MIT|2|[桌面](screenshots/campus-release/mit-desktop.png)|[手机](screenshots/campus-release/mit-mobile.png)|
|LSE|1|[桌面](screenshots/campus-release/lse-desktop.png)|[手机](screenshots/campus-release/lse-mobile.png)|
|JHU|1|[桌面](screenshots/campus-release/jhu-desktop.png)|[手机](screenshots/campus-release/jhu-mobile.png)|

### 逐图来源

下表按清单顺序列出学校、图注与 WebP 哈希前 12 位。哈希链接指向对应站内副本的源文件，完整键见发布清单。正常来源按 Chromium 的 currentSrc 记录。仅哈佛使用 CDN，最后一列记录实际阻断 CDN 后的兜底结果。

|学校|序号|图注|WebP|正常来源|站内副本为兜底|断开 CDN 后使用兜底|
|---|---:|---|---|---|---|---|
|Harvard University (Q13371)|1|安嫩伯格大厅的木拱架、吊灯与彩窗|[d81f7b345c6b](../archives/campus-release/Q13371/d81f7b345c6ba940e5735e08b39a8d7b1518735b51ca88a9546eee26e0e91e01.webp)|cdn|是|是，local|
|Harvard University (Q13371)|2|哈佛庭院秋日草坪上的彩色座椅|[6d5108918598](../archives/campus-release/Q13371/6d5108918598dff20257afd9db5db7fc4486e4a7dba12839b95d2b2ccdcd35c4.webp)|cdn|是|是，local|
|Harvard University (Q13371)|3|雪夜里亮灯的怀德纳图书馆柱廊|[0f42813d622a](../archives/campus-release/Q13371/0f42813d622ad628823bd0d27c8d917fbc67c27d05f8da05fb69b0f72c8530e5.webp)|cdn|是|是，local|
|Harvard University (Q13371)|4|查尔斯河两岸的绿树与水中倒影|[f81b8508a975](../archives/campus-release/Q13371/f81b8508a97541b2913a3f70414fbe6316bd720455df0d5e3be5047bbf242bcd.webp)|cdn|是|是，local|
|Harvard University (Q13371)|5|马修斯楼的红砖山墙与拱窗|[012b8b784724](../archives/campus-release/Q13371/012b8b7847244da403a70025d0f1398d81ef8b18c543fe4c3015567fbded1ff6.webp)|cdn|是|是，local|
|Harvard University (Q13371)|6|俯瞰校园红砖楼群与秋色中的树木|[45f4d158488e](../archives/campus-release/Q13371/45f4d158488ee16604c402ec526a47d97f00078398cfc0251a4c49ff4ee66234.webp)|cdn|是|是，local|
|Harvard University (Q13371)|7|怀德纳图书馆石阶上方的红色盾徽旗|[4db7e1fcc204](../archives/campus-release/Q13371/4db7e1fcc204a6d7ea3721f9699ea7779216471f31fb6ca1080b0ff2bcf2e780.webp)|cdn|是|是，local|
|Harvard University (Q13371)|8|雪地与蓝天之间的纪念教堂白色尖塔|[8a419b0309dc](../archives/campus-release/Q13371/8a419b0309dc8276eadd71b022fdcd0297c1740ffbee1d681e1868e632653ba4.webp)|cdn|是|是，local|
|Harvard University (Q13371)|9|哈佛庭院里穿过草坪的林荫小径|[3b9e12b004ac](../archives/campus-release/Q13371/3b9e12b004aca8285ecf0f3ac603468a56216dbd28de7c910ed522ea712ffabb.webp)|cdn|是|是，local|
|Harvard University (Q13371)|10|洛克阅览室的高窗、长桌和台灯|[251bff0e310c](../archives/campus-release/Q13371/251bff0e310ce1e45094697fac77c3d0dd8a30085b5cccf3d871fd06292e4b1e.webp)|cdn|是|是，local|
|Harvard University (Q13371)|11|自行车后轮、变速器和红色车架|[29f56e0aa44e](../archives/campus-release/Q13371/29f56e0aa44ea2696a81d1ff13c23115874027eaae5723897585534019ebc3ca.webp)|cdn|是|是，local|
|Harvard University (Q13371)|12|蓝天下纪念堂塔楼的尖拱与砖饰|[062c969dbd3d](../archives/campus-release/Q13371/062c969dbd3df95523a93d8e4a750fdd6b78f84106bad17aaf5b7168528874da.webp)|cdn|是|是，local|
|Harvard University (Q13371)|13|十月积雪覆盖的校园草地与树枝|[64101f4ac0b0](../archives/campus-release/Q13371/64101f4ac0b0d8b0f8495005ea415ef5d41e30265428db7212464fa2c1d71bbe.webp)|cdn|是|是，local|
|Harvard University (Q13371)|14|从树荫下的砖门望向科学中心|[ba0089592afc](../archives/campus-release/Q13371/ba0089592afcf132db771ddcd7a1511e3a703ec70912c39b4706c5097cfdded9.webp)|cdn|是|是，local|
|Harvard University (Q13371)|15|树荫下坐在草坪椅上阅读的人|[4999083043ee](../archives/campus-release/Q13371/4999083043ee3f29b4a63c9cc5fde827a92ac239df58da6ece5ca4d87df3e3b4.webp)|cdn|是|是，local|
|Harvard University (Q13371)|16|暮色中树影后的哈佛体育场拱廊|[a66475647f01](../archives/campus-release/Q13371/a66475647f014189bfcbdbb59291f01a6b5104cac55ea8b152c138634a7847ae.webp)|cdn|是|是，local|
|Massachusetts Institute of Technology (Q49108)|1|秋树与草坪后的麻省理工学院大穹顶和柱廊|[22dbabb9f75c](../archives/campus-release/Q49108/22dbabb9f75c3664b86195a812f280dff00d8b1b664649b3a5f7cfa5ca8a9fe9.webp)|local|否|否，直接 local|
|Massachusetts Institute of Technology (Q49108)|2|白色柱廊前的草坪与渐红的树叶|[d638b148c346](../archives/campus-release/Q49108/d638b148c3462789fe38c2f7ed7a35f7007799cb77e24d6cfc5fbe8ba801c4d4.webp)|local|否|否，直接 local|
|Stanford University (Q41506)|1|从椭圆草坪望向斯坦福大学主庭院的红瓦屋顶和拱廊|[c636556e9921](../archives/campus-release/Q41506/c636556e99213db732500afb8a5479e05fa9c85da7fd071243aa619364feabcc.webp)|local|否|否，直接 local|
|Stanford University (Q41506)|2|胡佛塔的红色圆顶与街边树木|[873391caa4d7](../archives/campus-release/Q41506/873391caa4d770d97ca30e227af535782055e78093afaf1d8a91853c7a8b9fcb.webp)|local|否|否，直接 local|
|Stanford University (Q41506)|3|棕榈树之间的弗朗西斯·阿里亚加校友中心入口|[62744b12bb38](../archives/campus-release/Q41506/62744b12bb38296e0c18c2793173129c364956b88d5ac89250ddce55b473b1e2.webp)|local|否|否，直接 local|
|University of California, San Francisco (Q1061104)|1|加州大学旧金山分校再生医学大楼旁的步道与树木|[8141f0bda121](../archives/campus-release/Q1061104/8141f0bda121beb45a0bc822c98f28d4788fbbcdf5a5a444eacdd7d5874c5724.webp)|local|否|否，直接 local|
|University of Science and Technology of China (Q1074103)|1|中国科学技术大学东校区原北门与门内的林荫道|[db78714754b7](../archives/campus-release/Q1074103/db78714754b7a914ae432b3e6b38b5b4cbbfd563e107633d968599d12c8ab67d.webp)|local|否|否，直接 local|
|Jilin University (Q1432030)|1|吉林大学校园内树荫下的唐敖庆星纪念碑|[a464aebfb518](../archives/campus-release/Q1432030/a464aebfb5183fe5c66a2d50985d0ae6a73072ee1d059f59e1ed885fb6b60361.webp)|local|否|否，直接 local|
|University of Massachusetts Amherst (Q15142)|1|从南侧运动场望向马萨诸塞大学阿默斯特分校的校园建筑|[9996f6bd495c](../archives/campus-release/Q15142/9996f6bd495c1b0450ac4179492837842c95a854923dfa977d14b34eb732855d.webp)|local|否|否，直接 local|
|University of Edinburgh (Q160302)|1|爱丁堡大学老学院中庭的草坪和穹顶|[f3bf402e969e](../archives/campus-release/Q160302/f3bf402e969e1818563d058ac8546c20c55691425272dd5fe41d2a437de8b5e9.webp)|local|否|否，直接 local|
|California Institute of Technology (Q161562)|1|加州理工学院入口两侧的浅色楼宇和草坪|[2f016fd97c31](../archives/campus-release/Q161562/2f016fd97c316633a9fd03ca109822c042415e1edf98bef60a0e78d11992ba06.webp)|local|否|否，直接 local|
|University of California, Berkeley (Q168756)|1|加州大学伯克利分校纪念草坪与萨瑟塔|[2d468c34a5b2](../archives/campus-release/Q168756/2d468c34a5b2e6e92553b00511acb54000bd00cfa03f9cdeeda3492f7112c10d.webp)|local|否|否，直接 local|
|Peking University (Q16952)|1|北京大学校门前的石狮与彩绘屋檐|[1cb470496a65](../archives/campus-release/Q16952/1cb470496a65c29b6f266baef108d23c69403693d84b33010b6d39bb1ccbcdf7.webp)|local|否|否，直接 local|
|Tsinghua University (Q16955)|1|蓝天下清华大学二校门的拱券与立柱|[e8821fc3a2b8](../archives/campus-release/Q16955/e8821fc3a2b8f957eeadfd25fd68d6546d1a4963b4ce9924073b8060fe9a7870.webp)|local|否|否，直接 local|
|University of London (Q170027)|1|伦敦大学议政厅大楼逐层收窄的塔身|[2bde180d3862](../archives/campus-release/Q170027/2bde180d3862d53395f12bc4eec44ba023e77b9a8b53db6bc7eb0fea42e21a29.webp)|local|否|否，直接 local|
|London School of Economics and Political Science (Q174570)|1|俯瞰伦敦政治经济学院楼宇间的连廊与街道|[e250881a091b](../archives/campus-release/Q174570/e250881a091b3b002abf77483e839bc14e141b4b29bd889d627faf7d3957fa50.webp)|local|否|否，直接 local|
|University of California, Los Angeles (Q174710)|1|加州大学洛杉矶分校罗伊斯大厅的双塔与拱廊|[56bc4b7e4268](../archives/campus-release/Q174710/56bc4b7e42689fe2574e699e9cdbc096d0b7afddeb84cfe875883376cdec39f9.webp)|local|否|否，直接 local|
|Sun Yat-sen University (Q178972)|1|中山大学珠海校区的水岸步道和远处的山丘|[edd23b222d2d](../archives/campus-release/Q178972/edd23b222d2d81542b7a4223bc55ef78002e94ee1a02207d67029a70c9167316.webp)|local|否|否，直接 local|
|Imperial College London (Q189022)|1|伦敦帝国理工学院展览路正门的玻璃幕墙|[c087d760e17e](../archives/campus-release/Q189022/c087d760e17e595d9f39c30612e2338e46e124429bee0828951b5ecc0b8d778d.webp)|local|否|否，直接 local|
|Carnegie Mellon University (Q190080)|1|卡内基梅隆大学的斯科特楼与带有塔楼的哈默施拉格楼|[53fc9a37607c](../archives/campus-release/Q190080/53fc9a37607c9b0518c6158926389bfa7ab09d9306ee8d15605aea47f1e1a348.webp)|local|否|否，直接 local|
|University College London (Q193196)|1|伦敦大学学院威尔金斯楼的柱廊与台阶|[e40e3ca7186b](../archives/campus-release/Q193196/e40e3ca7186be6419d9a7f932d4422548eb69725c28303db45e55d14f28f0768.webp)|local|否|否，直接 local|
|Johns Hopkins University (Q193727)|1|约翰斯·霍普金斯大学校友纪念一号宿舍楼的红砖立面和草坪|[ee34717689ad](../archives/campus-release/Q193727/ee34717689adf05a10e32ea08ebba47aa97e856ff0beb9f47a28e52fcf706a0c.webp)|local|否|否，直接 local|
|University of Oxford (Q34433)|1|牛津大学拉德克利夫图书馆的石砌拱门与圆柱|[bdb07602ffd4](../archives/campus-release/Q34433/bdb07602ffd4cebc2eb6a37c78099a4519eaa0c9f337227b93a96f75aeba7f1c.webp)|local|否|否，直接 local|
|University of Cambridge (Q35794)|1|剑桥大学圣约翰学院第二庭院通往第三庭院的门楼|[f1e7acf128c6](../archives/campus-release/Q35794/f1e7acf128c624857afad30f1a6d339064e024f511200ffe21ff464193ad32fd.webp)|local|否|否，直接 local|
|University of Illinois Urbana–Champaign (Q457281)|1|从主草坪望向秋树掩映的伊利诺伊大学厄巴纳－香槟分校学生中心|[9803fc65a0b8](../archives/campus-release/Q457281/9803fc65a0b8cd9b7e751f466f8f50748cf1516d89cc7154e96bc506d8ed2693.webp)|local|否|否，直接 local|
|University of Texas at Austin (Q49213)|1|暮色中亮灯的得克萨斯大学奥斯汀分校主楼塔|[a730b48a3701](../archives/campus-release/Q49213/a730b48a3701ebe7bf322aa87aedd8aa8ced63a2f171dd6ab0396d60b90f16b1.webp)|local|否|否，直接 local|
|Fudan University (Q495015)|1|复旦大学校门前的街道与门后的雕像|[75bd89f8c1a8](../archives/campus-release/Q495015/75bd89f8c1a85b2aeb1e7bb1fbdbbdd50bddd90d2b8f25a0fef2cdc9aec597a3.webp)|local|否|否，直接 local|
|Shandong University (Q604470)|1|山东大学千佛山校区主楼和楼前广场|[89af746e11c3](../archives/campus-release/Q604470/89af746e11c34226e50577202fb3e3dd8cb7995b398d1a73e4969ff570ce6593.webp)|local|否|否，直接 local|
|University of California, San Diego (Q622664)|1|加州大学圣迭戈分校普赖斯中心广场的台阶与蓝色遮阳伞|[54fc5e5cf585](../archives/campus-release/Q622664/54fc5e5cf58591c2d7ba3cafe46c0697b5b3e9f64bfd2cb72467f6dd8bdfb55d.webp)|local|否|否，直接 local|
|Pennsylvania State University (Q739627)|1|宾夕法尼亚州立大学老主楼前的草坪和树木|[ba485a972cd2](../archives/campus-release/Q739627/ba485a972cd2b4cac73edc8ca476b11d41614aca8b2552b686af691f9e7c0e24.webp)|local|否|否，直接 local|
|Georgia Tech (Q864855)|1|佐治亚理工学院大西洋路的红砖步道与绿树|[224f48796e7a](../archives/campus-release/Q864855/224f48796e7a4fee0f501510b07143d76476c83309f8c60046d12fa82b3858ab.webp)|local|否|否，直接 local|
|University of Illinois at Chicago (Q955764)|1|伊利诺伊大学芝加哥分校的高层建筑与树木|[fa88f4e228e3](../archives/campus-release/Q955764/fa88f4e228e3e416f064880b30f451fe436cb21b398e10bb7c3e1b6209a9676b.webp)|local|否|否，直接 local|

---

## 历史记录 · 本次负责人授权前的隔离验收

以下保留前一阶段的本机 QA、回执、旧门禁和构建记录。本次准入与实测结果以上文为准。

2026-12-19，北京时间。分支 `jack/unirank-campus-album`，从 `04127c5` 独立工作树开始。仅本地开发与演练。未推送、未上线、未上传对象、未修改新闻或排名数据，未写生产状态或任何外部回执。

**本地验收** [30 校清单](http://127.0.0.1:4422/campus-qa.html) · [哈佛中文](http://127.0.0.1:4422/zh/university/Q13371/) · [哈佛英文](http://127.0.0.1:4422/en/university/Q13371/) · [MIT SPA](http://127.0.0.1:4422/zh/university/?id=Q49108) · [斯坦福](http://127.0.0.1:4422/zh/university/Q41506/) · [无相册的新加坡国立大学](http://127.0.0.1:4422/zh/university/Q738236/) · [首页](http://127.0.0.1:4422/)。预览机仅绑定回环地址。重启使用 `node scripts/campus/dev.mjs --serve`。完整重建见[接口交接](../docs/campus-album-interface.md)。

## 基线与来源

- 只读访问 [生产中文页](https://www.unirank.net/zh/university/Q13371)、英文页、中文 SPA 及首页均为 200。生产中文响应 33,790 字节，SHA-256 为 `3871ca4f3ffab60522839ab9f4006a20e05a216d3dd3de7bcb065c8694cdad19`。静态页挂 SchoolHeader、UsSupplement、SchoolNews，未挂 SchoolGallery。SPA 客户端 `UniversityDetail.BYKaUUZu.js` 同样未检出 SchoolGallery 或 /campus/。完整响应及资源摘要见[逐项证据](campus-album-122-evidence.json)。
- 事项 107 的部署记录（`jack/unirank-status:reports/status-107.md`）记载 f9a5e25 在既有 dist 上补充状态页。独立 LF 归档重建 f9a5e25 得 5,085 文件。对照生产的 7 个资源中，SchoolHeader、UsSupplement、SchoolNews、Rankings、React client 五项同名且逐字节相同。生产 CSS `catalog.S_0QCDrb.css` 和 SPA 包与重建的 `catalog.BG4G6By9.css`、`UniversityDetail.BGNm7BV5.js` 不同，未据此猜测当前精确提交。基线采用现网结构、实测资源与既有部署记录。生产状态页 HTML、JS、CSS 与状态分支按 LF 归一化一致。
- 相比 8058eee，04127c5 已在 `src/pages/[locale]/university/[id].astro` 和 `src/components/UniversityDetail.tsx` 接入相册，均位于 Infobox 之后、新闻之前。原 `scripts/campus/export-site.mjs` 从 registry、已审数组与缓存生成清单，原 image-credits.astro 构建时读取清单。旧报告见 [20261218 记录](campus-gallery-20261218.md)。参考工作区有旧截图 9 张，`git ls-tree` 确认该提交的 reports/screenshots 不含受跟踪文件。原 tests/campus-album、campus-site 与 status-campus-contract 测试保留。
- 04127c5 缺少已上线的 `public/_headers` 和 `public/system`。从 f9a5e25 原样补入四个文件，`git diff f9a5e25 -- public` 为空。源码差异仅涉及相册、两入口挂载、署名和样式，没有新闻与榜单冲突。前端增加完整清单校验、换校同步隔离、三语回退、平板三列、灯箱可访问名称与分页播报，署名页逐校隔离损坏清单，移除可见 QID 及原作名称空间前缀。
- 范围外发现：首轮牛津空态与同一生产页仍有“AI 辅助资料摘要 · 待人工复核 · 百科来源”和“背景照片：… 已缩放、背景裁切与遮罩”等原站文案。按协调方要求留作独立事项，本轮不改资料与背景图模块。

## 16 张与全校状态 14 的对账

[证据 JSON](campus-album-122-evidence.json) 按清单顺序记录对象全键、请求状态、MIME、精确字节数、尺寸、图注、总分、评审输入哈希、批次及回执。对 `https://cdn.knogen.com:10444/buckets/unirank-campus/Q13371/` 的匿名目录请求 403，index.json 404。逐个 GET 已知 16 个完整 SHA-256 对象全部 200、image/webp，共 9,636,056 字节，单图 251,482 至 1,016,710 字节。短键探测未命中。目录不可列举，结论仅覆盖这 16 个已知对象。解码、WebP 哈希、三项原始哈希唯一性、四项分数、尺寸与原始数组和 [逐图复核](campus-harvard-20261218.json) 一致。匿名 GET 只作旁证。

[全校状态](https://api.unirank.net/api/v1/operations) 的 `data.photos` 快照为 total=14、added=0、updated=0、at=1797637059、start=1797585285、last=1797586260。at 为采样时间，start/last 为首末完成时间，新增与更新按北京时间自然日切分。`jack/unirank-status:backend/status/collect.py:108` 的 photos() 只按输入哈希合并 gallery、restored、verified、ratings 成功结果，无 qid 维度。**14 是全校累计评审指标，不可归属 Q13371，不参与院校准入或相册计数。**

历史档案交叉比对可解释该窗口的数值差。gallery 的 11 个成功输入、restored 恢复的 id 22、26、verified 的 id 21 合计 14 个。其余两张仅有 bench 记录，分别为 id 7 校园秋色航拍 `45f4d158488e` 和 id 16 怀德纳图书馆盾徽旗 `4db7e1fcc204`。16 张均已审、无重复或淘汰。相册 16 与状态 14 独立保留。若要纳入上述两张，由采集侧决定是否真实重跑并产生 gallery 或 verified 成功记录。回归测试按历史档案检查差额 ID、哈希和数量，拒绝用全校 total 覆盖单校 count。

## 试点、核验与上线前缺项

- [交接文档](../docs/campus-album-interface.md) · [Schema](../schemas/campus-album-v1.json) · [哈佛原始交付样例](../docs/examples/campus-album-v1/Q13371.json) · [30 校逐条快照](campus-122-pilot.json)。名册 `scripts/campus/pilot.json` 与正式 registry 分离。采集工作区 `archives/campus-95/preview` 只读导入 30 份，48 图中哈佛 16 条 reviewed=true，其余 32 条 reviewed=false，全部仅用于隔离验收。27 个 File: 标题前缀已去除，30 份校验全部通过，items 和 credits 以 File: 开头的标题 0 条。保留斯坦福 1280×320 小图、LSE 69 分低分图，JHU 仅有 AMR I, JHU.jpg。MIT id 4 树木图标记校属待核。
- 实读 `campus-upload-receipts/reports/campus-storage-20261219/Q13371/{intake,cdn,reuse}.jsonl`。三份各有 16 条 success，runId `20261218T235345670175Z-c4b762c25344`。以 runId + qid + sha256 与清单逐一相交。**已验证 16、新增写入 0、全部复用、无发布回执**。reuse 是 intake 子集。`archives/campus-verification/Q13371.json` 的 16 个 storageVerified、cdnVerified 均由同批回执设为 true。未写 published。校属审核、审核人 reviewer、审核时间 reviewedAt 保留缺失，预览验收表单列。`--publish` 返回 E_ADMISSION，16 条均缺 affiliationVerified。
- 其他 29 校的审核、存储与 CDN 核验待补齐，入库和发布未开通。正式上线还需负责人明确授权，完成署名许可核验、回归、校属及审核资料补齐，独立记录发布回执。当前不具备上线条件。
- 本地 QA 位于 `archives/campus-preview`、`archives/campus-qa-site`，仅专用本机预览脚本设置 loopback 与编译开关。开发角标受 previewMode 控制。首次检查只覆盖默认构建的 6 校中英文静态详情和该次构建的其他文件。院校 ID 原本存在于榜单、资料和路由，隔离检查针对相册路径和待审图片哈希。

## 补验 · 默认六校和千校构建覆盖面

`scripts/remote_export.py` 的 `SAMPLE_IDS` 固定 6 校。`src/lib/data.ts` 按 `src/data/release.json` 成功读取 `public/data/sample-20260913T072051Z/ranking/core.json`，其中只有哈佛、斯坦福、清华、北大、牛津和新加坡国立。默认 `getStaticPaths()` 遍历这 6 条记录及 zh、en 两个语言，生成 12 个详情页。首页的 featured 与该样本相同，Rankings 将其余 994 校链接到 SPA 查询页。这是样本契约的分工。千校榜单与资料由 `src/lib/catalog.ts` 另读 `catalog-20260913T072051Z`，实测 ranking.json 有 1,000 个唯一 ID，1,000 份独立详情均存在。

补验在独立 LF 副本设置 `UNIRANK_STATIC_SCOPE=catalog` 后执行 `npm.cmd run build`。Windows 的 python3 由临时命令转交本机 Python 3，数据校验和 Astro 生产构建均通过。未启用 QA，也未改变默认路由、榜单或线上数据。静态模板对新增的 994 校读取 catalog 双语资料，校友区块仍仅在有校友样本的 6 校生成。

|构建产物|中文详情|英文详情|Astro 生成页|目录内 HTML|扫描文件|预览角标命中|32 个待审哈希命中|
|---|---:|---:|---:|---:|---:|---:|---:|
|默认 `dist/`|6|6|19|20|5,087|0|0|
|千校 `test-results/coverage-build/dist/`|1,000|1,000|2,007|2,008|7,075|0|0|

每次另有 7 个 Astro 页面，包含根首页、双语首页、双语署名页和两个 SPA 入口。目录内 HTML 还包括复制自 public 的 `system/status.html`。数量统计为本地生成文件与路径核验，未逐校执行浏览器交互。

[构建回归测试](../tests/campus-build.test.mjs) 按名录逐校核对双语路径和相册、新闻挂载点，并核对校友区块实际标记。取 [30 校快照](campus-122-pilot.json) 中 reviewed=false 的 32 个不同 SHA-256，逐一检查每个文件的相对路径、原始字节和文件摘要。独立反例分别将待审哈希放入 HTML、文件名并给真实图片改名，三处全部检出，测试按预期失败。对实际构建执行结果如下。

```text
default  files=5087 html=20 pendingHashes=32 hashHits=0 badgeHits=0
catalog  files=7075 html=2008 pendingHashes=32 hashHits=0 badgeHits=0
```

千校构建日志位于 `test-results/coverage-build.log`，测试输出位于 `test-results/coverage-full-final.log`。复跑时在仓库根设置 `UNIRANK_STATIC_SCOPE=catalog` 和 `UNIRANK_TEST_DIST=test-results/coverage-build/dist`，执行 `node --test tests/campus-build.test.mjs`。默认范围检查不设上述变量。

## 测试和演练

- 最终结果为相册专项 44/44，含回执匹配 12/12。完整 Node 套件原工作树 104/109，隔离 LF 副本 109/109。Python 52/52。30 份输入逐份校验均通过，48 条标题前缀残留 0，中文和英文署名页各 48 项，浏览器提取可见正文均无 File:。首轮检查发现既有校徽署名也嵌入了文件名称空间，在署名页显示时一并去掉前缀，保留作者和文件名。30 校表实测 30 行，缺清单时标“未接入”。
- 回执合成测试覆盖同批成功、跨批、缺 intake、缺 cdn、duplicate、failed、错学校、错 SHA、复用子集、仅有复用、目录缺失和批次歧义。复跑 `node --test tests/campus-receipts.test.mjs`。实际三校首轮结果为哈佛 intake=16、cdn=16、both=16、reused=16、newIntake=0，MIT 与斯坦福各项匹配数均为 0。30 校阶段其余待审条目同样无可匹配回执。
- 30 校最终构建重跑同一回滚演练，冷启 1837 ms，含验证 2133 ms，回滚 76 ms，含验证 187 ms，恢复 73 ms，含验证 172 ms。相册版切换前后校验和均为 `1f7a0b69ced60152c7841f4dc4853a62cebea703c337d52246acaca8e63862fc`，基线校验和与首轮一致。记录见 `test-results/rollback-30.log`。
- `node --test tests/*.test.mjs` 在本机 CRLF 工作树的 5 项旧数据契约失败均指向 quality-summary.json 长度差异。`git ls-files --eol` 显示索引 LF、工作树 CRLF。另将暂存树以 `git -c core.autocrlf=false archive` 导出 LF 副本，预加载仅含 `import sharp from 'sharp'; sharp.cache(false);` 的文件避免 Windows 临时图片锁，重跑完整套件。未修改数据文件或原校验器。
- `python -m unittest discover -s tests -p '*_test.py'` 52/52。Playwright Chromium `python scripts/campus/acceptance.py` 覆盖静态与真实 SPA、三语、键盘循环/焦点恢复/Esc、触摸事件、分页、四种宽度和坏清单。手机为 390 像素模拟视口，触摸通过浏览器 TouchEvent 测试，未用实体手机。
- 两轮 `node scripts/campus/export-site.mjs --preview` 对 30 份清单和 48 个 WebP 的 78 个文件逐字节一致。按相对路径排序、逐文件 SHA-256 后将紧凑 JSON 映射再做 SHA-256，得到 `ba6a4c0e45b531825b03c7c8eaf153c549f568196559156a62df99f4dff7b193`。未排除时间戳。generatedAt 仅在原始转换时生成。正式导出受校属和回执拦截，未绕过。
- 在 `test-results/baseline` 用 `git -c core.autocrlf=false archive -o test-results/base.tar f9a5e25 src public astro.config.mjs package.json tsconfig.json`、`tar -xf test-results/base.tar -C test-results/baseline` 解包，再从该目录运行 `node ../../node_modules/astro/bin/astro.mjs build`。保留前版 dist 与隔离相册副本。`node scripts/campus/rollback-drill.mjs` 在独立回环端口 4423 实测切换。三校验收版冷启 3379 ms，含验证 3808 ms。切回前版 123 ms，含验证 289 ms。恢复相册 104 ms，含验证 274 ms。前后相册中文哈佛 HTML 摘要均为 `3db144af85531d9407b2a0bad1ed028028ab9054ed733717a7061b338bad81bf`，基线为 `887beece868689d3a06d00a6ce4fa1943a9d1a4b14ee3b3cdcbd44c82091b33e`。检查首页、中英文详情、SPA 壳、状态页与保留文件字节一致，新闻组件保留，相册标记有→无→有，清单 HTTP 200→404→200。日志 `test-results/rollback.log`。演练期间 4422 端口独立运行。真实回滚应保留发布前生产部署 ID 与 dist，经授权切回上一成功部署并复验相同检查点。本次没有调用生产控制面。

## 截图

[截图目录](screenshots/campus-122/) 内 Harvard 的 zh、en、ja、tablet、mobile、lightbox、spa 分别为中文桌面、英文、日文局部切换、平板、手机、灯箱、查询入口。MIT 的 preview、mobile、spa-page 证明客户端已渲染两张。Stanford 的 preview、mobile 覆盖全景小图。home 为原站首页。oxford-no-gallery 为三校阶段空态，30 校纳入牛津后改用 nus-no-gallery 验证空态。review 为本地验收表。
