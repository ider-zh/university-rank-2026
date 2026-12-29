# 校园相册受限上传接口（227）

面向 30 校试点的采集入库接口。采集端只拿"一个对象、一次、几分钟"的上传地址，不持有任何存储密钥；签名端单独进程运行，只对已审核且许可通过的 `QID/SHA-256` 放行。

## 组成

| 组件 | 位置 | 作用 |
| --- | --- | --- |
| 签名服务 `sign_server.py` | 227 `~/.local/share/unirank-campus-sign/app/`，容器 `unirank-campus-sign`，监听 `127.0.0.1:8791` | 持有存储凭据，签发单对象 PUT 地址；拒绝其他一切动作 |
| 上传器 `upload.py` | 仓库 `backend/pipelines/campus/collection/upload.py`，227 `~/.local/share/unirank-campus-sign/upload.py` | 校验本地字节、取签名、PUT、CDN 回读核对 |
| 审核清单 | 227 `~/.local/share/unirank-campus-sign/catalogs/`，只读挂载 | `registry.json` + 每校 `Q<id>.json`（已审数组） |
| 凭据 | Docker 卷 `unirank-campus-sign-secrets`（root 600），仅签名容器可读 | S3 accessKey/secretKey 与调用令牌 |
| 调用令牌 | 227 `~/.config/unirank-campus/sign-token`（600） | 采集端调用签名服务的 Bearer 令牌，可随时轮换 |

签名服务与采集端都不是存储管理员；桶权限、网关、站点清单均未改动。

## 签名接口

`POST http://127.0.0.1:8791/sign`

```json
{"qid": "Q13371", "hash": "<64位小写sha256>", "size": 519376}
```

请求头：`Authorization: Bearer <sign-token>`。`size` 可省略，给出时只做 20 MiB 上限检查。

已存在对象（复用）：

```json
{"status": "exists", "bucket": "unirank-campus",
 "key": "Q13371/<hash>.webp", "target": "gallery",
 "size": 519376, "mtime": "Fri, 18 Dec 2026 16:38:09 GMT",
 "message": "object already present; reuse it instead of uploading"}
```

不存在时签发新对象：

```json
{"status": "signed", "bucket": "unirank-campus", "key": "Q13371/<hash>.webp",
 "target": "gallery",
 "url": "http://192.168.1.227:8333/unirank-campus/Q13371/<hash>.webp?X-Amz-Algorithm=...&X-Amz-Signature=<redacted>",
 "expiresAt": "2026-12-19T02:47:26Z",
 "headers": {"If-None-Match": "*", "Content-Type": "image/webp"}}
```

- 地址有效期 300 秒，只签 `PUT`，签名覆盖 `host` 与 `if-none-match`。
- 上传时必须原样带 `headers`；`If-None-Match: *` 由存储端保证"已存在即 412"，不会覆盖。
- 对象键只能是 `Q<数字>/<sha256>.webp`；桶固定 `unirank-campus`。
- 该哈希必须在该校审核数组中且 `reviewed: true`、许可为 CC/PD 类；否则 403。
- 健康检查：`GET /health`（无需令牌），返回桶名、TTL、已加载学校数。
- `GET/PUT/DELETE/PATCH` 一律 405；不提供列表、读取、删除、改权限接口。

错误码：`400` 参数/路径非法，`401` 无令牌，`403` 未审核或非许可，`405` 方法不允许，`503` 存储端不可达。

## 上传器回执

```bash
python3 upload.py --qid Q13371 \
  --catalog catalogs/harvard.json --assets assets \
  --token-file ~/.config/unirank-campus/sign-token \
  --report out.json --apply
```

不带 `--apply` 只核查本地字节与清单，不发起任何网络写。回执：

```json
{
  "qid": "Q13371", "apply": true, "total": 16,
  "uploaded": 0, "reused": 16, "failed": 0,
  "items": [
    {"hash": "<sha256>", "status": "reused", "key": "Q13371/<sha256>.webp",
     "size": 519376, "cdnSha256": "<sha256>", "attempts": 1}
  ]
}
```

`status` 取值：`uploaded`（本次新建，CDN 回读一致）、`reused`（已存在，未写，CDN 回读一致）、`rejected`（策略拒绝，未重试）、`failed`（重试后仍失败）、`hash-mismatch`（本地字节与清单不符）、`missing-local`。

每个 `uploaded/reused` 都意味着已按 `cdn.knogen.com:10444` 实际 GET 全量字节并核对 SHA-256；不一致记为失败，不记为成功。

## 无密钥调用样例（回执形状）

以下为占位样例，不含任何真实凭据或签名：

```json
{"qid": "Q41506", "hash": "<sha256-of-webp>", "size": 316998}
```

```json
{"status": "signed", "bucket": "unirank-campus", "key": "Q41506/<sha256-of-webp>.webp",
 "url": "http://192.168.1.227:8333/unirank-campus/Q41506/<sha256-of-webp>.webp?X-Amz-Signature=<redacted>",
 "expiresAt": "<iso8601>", "headers": {"If-None-Match": "*", "Content-Type": "image/webp"}}
```

采集端拿到后：

```bash
curl -X PUT --data-binary @<hash>.webp \
  -H 'If-None-Match: *' -H 'Content-Type: image/webp' '<url>'
```

期望 `200`（新建）或 `412`（已被他处创建，按复用处理，再 CDN 回读核对）。

## 30 校接入约定

1. 每校一份已审数组，字段与此前一致：`id/title/source/author/license/licenseUrl/originalHash/inputHash/hash/caption/features/rating/reviewed`。
2. 把清单放到 227 `catalogs/`，`registry.json` 增加 `QID -> {catalog,name,links}`；签名服务 10 秒内自动重载，无需重启。
3. 本地 WebP 按 `<hash>.webp` 放在 `--assets` 指定目录（可多次传）。
4. `--apply` 之前先跑一次不带 `--apply` 的干跑，确认 16/16 或该校全部 `ready`。
5. 入库与发布分别计数：本工具只回执"入库"（`uploaded/reused`）；发布仍由站点清单导出与前端流程负责，不把入库当发布。

## 已验证（2026-12-19）

- 哈佛 16 图全部 `reused`，0 次 PUT，桶内 16 个对象的路径、大小、mtime 与运行前完全一致；每张都经 CDN 全字节 SHA-256 核对。
- 越界矩阵：无令牌 401、`../etc` 400、未审核哈希 403、未知学校 403、超大 size 400、坏 JSON 400、DELETE/PUT 405、GET /sign 404。
- 真实新建：用同一代码的临时签名容器把 1 张已审哈佛图写入 **scratch 桶 `test`** 的 `unirank-campus-selftest/` 前缀，PUT 200，CDN 回读一致；第二次运行返回 `reused`，无覆盖。该对象留在测试桶，不进入校园桶与站点清单。
- 单元测试 18 项通过：签名确定性、TTL 与头变更、审核/许可门禁、路径与参数拒绝、复用、412 复用、网络重试换新签名、策略拒绝不重试、HTTP 鉴权与方法限制。

## 边界与后续

- 目前存储只有一个 `admin` 身份，签名容器使用该既有凭据，但被代码限定为"单对象、PUT、5 分钟、审核白名单、不可覆盖"。若要 IAM 级最小权限，需要改 `/home/ider/release/knogenStore/master/s3config.json` 并重启 S3 网关，属共享存储变更，未擅自执行。
- 校园桶尚无第二所学校，`首张新图` 的真实入库等 Wikipedia 交付首份已审 `QID/哈希` 后即可执行；接口不再改动。
- 轮换令牌：重写 `~/.config/unirank-campus/sign-token` 与卷内 `/run/secrets/token`，重启 `unirank-campus-sign`。
