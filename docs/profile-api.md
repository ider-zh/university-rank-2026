# 学校三语档案与访客省份 API

分支：`tom/profile-api-155`

本服务只读取已经导出的公开档案和网关地理头；不调用模型、不重新生成档案、不连接生产数据库，也不持久化访客 IP。

## 1. 学校三语档案

### `GET /api/v1/universities/{qid}/profile`

示例：

```http
GET /api/v1/universities/Q13371/profile
```

可选查询参数：

- `release`：精确指定档案 release；缺省使用 `src/data/catalog.json` 当前版本。

成功时直接返回 `school-profile-v1` 的公开对象：

```json
{
  "schemaVersion": "school-profile-v1",
  "release": "catalog-20260913T072051Z",
  "qid": "Q13371",
  "locales": {
    "zh": { "descriptionMd": "...", "infobox": [] },
    "en": { "descriptionMd": "...", "infobox": [] },
    "ja": { "descriptionMd": "...", "infobox": [] }
  }
}
```

每个 locale 只暴露 `descriptionMd` 与 `infobox`；每个 infobox 字段只保留 `key`、`label`、`valueMd`。evidence、claims、quotes、revision pin、session id、token usage、源 URL 与内部哈希不会进入响应。

### 缓存与条件请求

- `Cache-Control: public, max-age=60, stale-if-error=86400`
- `ETag: "<sha256>"`
- 请求携带 `If-None-Match` 且 ETag 匹配时返回 `304`。
- `HEAD` 与 `GET` 使用相同校验和响应头，但不返回 body。

### 失败保留与迁移兜底

当前 release/QID 的读取顺序：

1. 当前版本目录中的合格 `school-profile-v1` 文件。
2. 本进程最近一次合格版本；若配置 `PROFILE_LAST_GOOD_DIR`，新进程也可读取持久化的公开 last-good 缓存。
3. 未指定 `release` 时，其他 release 目录中的合格 v1 档案。
4. 迁移期旧版 `public/content/<release>/<qid>.json` 中带 `source-grounded` 状态的 `introductions.zh/en`。

兜底来源通过响应头标识：

- `X-Profile-Fallback: last-good`
- `X-Profile-Fallback: previous-release`
- `X-Profile-Fallback: legacy-introductions`

旧资料没有日文和信息框时不会伪造字段；迁移响应使用：

```json
{
  "schemaVersion": "school-profile-api-v1",
  "profileVersion": "legacy-introductions-v1",
  "fallback": "legacy-introductions",
  "release": "...",
  "qid": "...",
  "locales": {
    "zh": { "descriptionMd": "...", "infobox": [] },
    "en": { "descriptionMd": "...", "infobox": [] }
  }
}
```

错误响应不包含内部异常或文件路径：

| 状态 | code | 场景 |
| --- | --- | --- |
| 400 | `invalid_release` | release 参数不符合安全字符规则 |
| 404 | `not_found` | QID 无当前、历史、last-good 或旧版合格资料 |
| 405 | `method_not_allowed` | 非 GET/HEAD/OPTIONS |
| 503 | `profile_unavailable` | 当前文件损坏且没有任何合格兜底 |

QID 路径不符合 `Q[1-9]\d*` 时由路由直接返回 404，避免把非法路径传入文件系统。

### 12 校联调数据

`public/school-profiles/v1/catalog-20260913T072051Z/` 已放入 fixed12 的 12 个公开 JSON。测试会逐个执行 `validateSchoolProfile`，并断言顶层和 locale 字段没有 evidence 等额外键。

## 2. 访客省份

### `GET /api/v1/geo/province`

成功识别：

```json
{
  "province": "浙江",
  "provinceId": "33",
  "provinceCode": "33",
  "isoCode": "CN-ZJ",
  "countryCode": "CN",
  "source": "trusted_gateway"
}
```

无法确认、非中国地区、网关头缺失或直连 peer 不在信任列表时：

```json
{ "province": null, "provinceId": null, "source": "unavailable" }
```

响应为 `Cache-Control: no-store`。服务不解析或记录 `X-Forwarded-For`，不保存 IP，也不回显原始地理头。

### 可信网关配置

只有 TCP 直连 peer 命中 `GEO_TRUSTED_PROXIES`（逗号分隔的精确 IP 或 IPv4 CIDR）时才读取地理头。默认空列表，即不信任任何客户端头。

自定义 `X-Unirank-Province-Code` 还要求显式设置 `GEO_GATEWAY_REWRITES_PROVINCE=true`。应用无法自行证明网关已经清除外部传入的同名头；该开关只能在网关完成“先清除来访头、再用网关 GeoIP 结果重写”的配置并验证后打开。未打开时，即使直连 peer 属于可信网段，只要请求携带自定义省份头，也返回 `province: null`；Vercel/Cloudflare 官方头仍按可信 CDN 路径处理。

支持的头按优先级：

1. `GEO_PROVINCE_HEADER`，默认 `X-Unirank-Province-Code`：接受两位行政区划码（如 `33`）、ISO 代码（`ZJ` / `CN-ZJ`）或标准省名；必须满足上述网关重写条件。
2. `X-Vercel-IP-Country-Region`，并可结合 `X-Vercel-IP-Country`。
3. `CF-Region-Code`，并可结合 `CF-IPCountry`。

nginx 类网关应在写入自己的结果前显式清空来访头，例如：

```nginx
proxy_set_header X-Unirank-Province-Code "";
# 由可信 GeoIP 模块/map 计算 $unirank_province_code 后再写入
proxy_set_header X-Unirank-Province-Code $unirank_province_code;
```

非中国 region、无法映射的代码或未验证的网关重写均返回空省份，不做猜测。

## 3. 本地运行与测试

```sh
npm run api:profile
# http://127.0.0.1:8788/api/v1/universities/Q13371/profile
```

指定 last-good 缓存和网关网段：

```sh
PROFILE_LAST_GOOD_DIR=./backend/api/data/profile-last-good \
GEO_TRUSTED_PROXIES=127.0.0.1/32,10.0.0.0/8 \
GEO_GATEWAY_REWRITES_PROVINCE=true \
npm run api:profile
```

定向测试：

```sh
node --test tests/profile-api.test.mjs
```

容器示例见 `backend/api/compose.yaml`，仅绑定本机 `127.0.0.1:18788`。本分支不包含 nginx/CDN/生产切换。当前仅沿用本地只读预览；220 New API 仅限模型调用，不向 220 部署，也不沿用 #155 的 push/PR 授权。

## 4. 回滚

1. 网关移除 `/api/v1/universities/` 与 `/api/v1/geo/province` 到本服务的路由，或回退到上一版本分支/镜像。
2. 动态档案和版本化站点 API 均由后端提供。前端仅携带界面与契约，详见[站点 API](../contracts/site-v1.md)。
3. 如 last-good 缓存异常，可删除 `PROFILE_LAST_GOOD_DIR` 对应 release/QID 缓存；该目录只是公开 JSON 缓存，不包含 evidence。
4. 省份接口失败时前端按 `province=null` 走原有手动选择，不影响学校档案页。

## 5. 千校 dry-run 状态

截至本接口分支起点，千校阶段一只读审计已完成：ranking 1000 所均 eligible、重复 0；既有 extractor live queue 970 条中 931 done、39 dead；fixed12 为 12/12 exported。source-seed 离线审计、20–50 所 live 试跑、push/PR 与生产切换仍按 Orca 授权范围执行；本接口实现不启动千校生成。
