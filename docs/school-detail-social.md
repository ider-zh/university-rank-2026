# 学校详情页的官方账号

构建只从环境变量 `UNIRANK_SOCIAL_DIR` 指向的目录中读取普通文件 `social-public.json`。目录应在站点和 `public/` 之外。只交接已经核验为校级、允许展示且无冲突的账号。此投影只有平台和网址，无法单凭网址判断学校归属或审批状态。数据维护方负责核验和撤销。请始终保留内部候选文件的原名 `social-preview.json`，勿改名或复制到构建输入或站点目录。

## 用法

在装好依赖、目录数据已生成的工作树中执行以下命令。第一次运行可先用 `npm run build` 生成目录数据。

```powershell
$env:UNIRANK_SOCIAL_DIR = 'G:/Users/ider/UniRank-review-215/social-handoff'
node --input-type=module -e "import fs from 'node:fs';import {readPublicSocial} from './src/lib/school-social-node.mjs';const {release}=JSON.parse(fs.readFileSync('src/data/catalog.json'));const {universities}=JSON.parse(fs.readFileSync('public/data/'+release+'/ranking.json'));console.log(readPublicSocial(process.env.UNIRANK_SOCIAL_DIR,new Set(universities.map(u=>u.id))).size)"
node --test tests/school-detail.test.mjs
npm run build
```

未设置目录、未提供公开文件或公开文件为 `{"schema_version":1,"by_qid":{}}` 时不生成链接和学校账号文件。构建期间保持输入版本不变。撤销账号后重新构建，将生成目录作为完整版本替换。

## 校验与交付

- `by_qid` 的键为当前目录中的学校 QID，值为非空数组。每项只允许 `platform` 和 `canonical_url`。一个学校每个平台至多一条，同一地址不可跨校。结构、平台、网址、重复记录或学校校验失败会中止构建。
- 只接受 HTTPS 主页，不附尾斜线、查询参数、片段或跳转参数。支持 YouTube 的 `www.youtube.com/@handle` 或频道 ID、X 的 `x.com/handle`、Instagram 和 Facebook 的 www 域名单段账号、哔哩哔哩的 `space.bilibili.com/数字`、微博的 `weibo.com/u/数字`。精确约束见 `src/lib/school-social.mjs`。
- 静态页直接渲染本校记录。查询页只携带获准 QID 的内容版本索引，按需请求同源的 `/data/social/QID-版本.json`，再核对学校、版本、链接格式和内容摘要。查询页需要安全上下文提供 Web Crypto，例如 HTTPS 或 localhost。缺数据、请求失败或不匹配时隐藏整个入口。
- 公开文件和内部预览均不进源码仓库。演示或测试投影只在隔离目录中配合独立输出目录使用。切勿将测试输出用于发布。
