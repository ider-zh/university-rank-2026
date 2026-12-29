# 校园相册存储与回读

每校输入一份 `campus-album-v1`，文件名为 `<QID>.json`。客户端使用 Python 3.11 以上版本、Pillow 和 jsonschema。随附的 `storage-album.schema.json` 与前端交接的 Draft 7 版本一致。准备输入时沿用前端 `interface.mjs` 的转换结果，缓存目录直接包含 `<sha256>.webp`。

## 采集与前端调用

在已对接签名进程的 227 上运行，`--out` 指向专用内部回执目录。当前仓库只有哈佛的只读核验许可。

```sh
python3 backend/pipelines/campus/collection/storage.py verify preview/Q13371.json --cache harvard --out receipts
```

Python 调度入口为 `storage.run(album_path, cache, out, mode="verify")`。成功时 CLI 退出 0，JSON 摘要含 `runId`、`qid`、`mode`、`ok`、`stages`。任一步失败退出非零。校验不通过时在访问签名端及 CDN 前退出。若签名端不可达，客户端仍独立核验已通过审核的 CDN 对象。

每次运行对同校加锁，清空旧快照，每完成一个对象原子替换各阶段文件。完成后另存 `<out>/<QID>/runs/<runId>/`。中断后可重跑同一命令。读取时只使用同一批次、完整覆盖目标清单的结果，逐行校验 `stage`、`qid`、`sha256`、`key`、`runId` 和 `status`。运行中的单文件快照可能只覆盖部分对象。

| 按校文件 | 成功判据 | 用途 |
| --- | --- | --- |
| `intake.jsonl` | 签名端 GET 的 SHA-256 与 WebP 一致 | `storageVerified`。仅 `action=created` 表示本次写入并成功回读 |
| `reuse.jsonl` | 已有对象或条件创建冲突后回读一致 | `intake` 的子集，计入复用 |
| `cdn.jsonl` | 固定 HTTPS 公网 GET 200、MIME 为 WebP、哈希一致 | `cdnVerified`。其中 action 沿用存储结果，存储失败时为 unknown |

成功行使用 `status=success`，`hash` 与 `sha256` 都是衍生文件哈希，`bytes` 为回读字节数。失败行使用 `status=failed` 和固定错误码。回执仅供内部使用。采集侧可直接调用 `collector.load_receipt_files(Path("receipts"))`，按 `(qid, sha256)` 对账。前端仍要独立核实审核、校属与署名，发布阶段单独记账。

沿用 `backend/status/campus.py` 中的 `inventory(records, now)`。每校每阶段分别传入同阶段历史成功行，使用原有 `sha256/result/started/ms` 字段。首次观测到回执的时间不能代替对象创建时间。统计新增写入按成功的 `intake` 中 `action=created` 去重。复用、CDN、审核与正式发布分别统计。该工具不推送生产状态。

## 受信输入与服务边界

客户端使用脚本旁的 `approvals/<QID>.json`，隔离服务独立使用受信副本。审核人核准完整学校批次后维护 `qid`、`schoolName`、`mode` 与 `approved` 映射。键是 WebP SHA-256，值为对应 item 去掉 `storageVerified`、`cdnVerified`、`missing` 后，按 Python `json.dumps(sort_keys=True, ensure_ascii=False, separators=(",", ":"))` 的 UTF-8 字节计算的 SHA-256。校名、全部哈希集合和逐图摘要必须匹配。上传者不可写服务端批准清单、相册、缓存、程序及配置。签名端与客户端均不从输入自动生成审批。

一般学校要求 `reviewed=true`、`status=reviewed`、有效审核时间和审核人、`affiliationVerified=true`，审核字段完整。每张图逐项比对学校、规范路径、可信署名、Commons 文件页、许可与许可链接、实际 WebP 哈希、解码和尺寸。当前按每个对象一条匹配署名处理，额外署名将阻止整批继续。历史 Q13371 仅限核对过的 16 条记录，允许在 missing 中列出的三项历史空缺。显式校属否决始终阻断。该例外仅用于只读核验。

签名端入口 `backend/pipelines/campus/collection/storage_signer.py` 供独立 Linux 服务账户运行。固定受信目录 `/etc/campus/approved/` 下分别放置 `albums/<QID>.json`、`approvals/<QID>.json`、`cache/<QID>/<sha256>.webp`。签名进程只读私有 `/etc/campus/signer.json`（0600），使用既有受限身份的 accessKey 和 secretKey。服务账户与上传进程分离，配置留在签名端。套接字 `/run/campus/storage.sock` 权限 0660，父目录由服务账户持有、调用组可进入且不可写。已有套接字时拒绝覆盖。调用者每连接只提交一行 JSON，字段严格为 `op/qid/sha256`。签名进程自行访问 227 本机 S3，预签名有效期 60 秒，返回回读结果或固定错误码。

只有签名端配置显式开启 `allowCreate`、独立批次审批为 `upload`、调用模式为 `upload` 且首个 GET 返回 404 与 NoSuchKey 时，才向 `unirank-campus/<QID>/<sha256>.webp` 发起一次条件 PUT。条件、内容哈希、长度、类型及 Content-MD5 均签入，随后 GET 校验。409 或 412 只回读。403、缺桶、哈希冲突或其他错误均停止该对象的写入。丢失写入响应时重跑会先回读已有对象。该流程依赖存储端原子执行 `If-None-Match: *`，正式启用前须在授权隔离环境验证服务端能力。

## 离线测试

```sh
python -m unittest discover -s tests -p "campus_storage_signer_test.py"
python -m unittest discover -s tests -p "status_campus_test.py"
```

使用合成 WebP、临时审批和内存存储。Linux 覆盖私有配置与套接字权限。实测范围见 [哈佛核验记录](../../reports/campus-storage-20261219/README.md)。
