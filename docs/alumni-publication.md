# 校友分区发布

沿用 `backend.pipelines.publication.site` 和既有 site 账本。源目录为当前已验收批次的 `payload`，含原始 `manifest.json`。审批人核对源版本、入榜范围、派生发布许可、逐人已核账的审核回执、媒体授权、拼图读回和禁集。任何一项未完成都保留当前版本。禁止以演练审批替代公开审批。

## 私有交接

站点审批保留 version、scope、catalog、sample、review、rights、withdrawalWatermark、withdrawn、restricted，改用 `alumni` 代替 `frozen`。其 `baseVersion` 为当前站点完整摘要，`schools` 为合并已批准变更后的完整数组。每校一项。

- agent 含 schoolQid 和 people。按名次递增保留 id、rank、names、descriptions、relationshipVerified、creditId、originalSha256、cropSha256。仅明确无人合格时交空数组，此时整项只含 agent。
- media 含 universityId、sprite、people 和 credits。格子按相同次序提供 id、rank、creditId、originalSha256、cropSha256、rect。署名逐格提供 creditId、title、sourceUrl、author、license、licenseUrl、modifications。
- readback 取独立存储回执中的 key、sha256、bytes、width、height，须与 sprite 完全相符。发布进程不持有存储密钥。

`src/data/alumni.json` 是唯一新增站点成员。schema 为 1，release 沿用 catalog，schools 按 QID 键控。成员由站点清单绑定，新版本为清单原始字节摘要。私有审批在两端按 `<siteVersion>.json` 原字节归档，与站点目录隔离。下一次更新按接收账本的 upstream 核对前版审批。

## 操作次序

仓库根执行。每次审批由独立受信渠道配置对应的 UNIRANK_SITE_APPROVAL。先核验源版本、当前指针、epoch、下一序号，冻结提交和时间。

1. `python -m backend.pipelines.publication.site DATA inspect PAYLOAD REVIEW` 计算待审版本。核对非校友清单完全相同、旧样本仅有精选入口、名单与每格授权。审批人绑定 siteVersion 后再使用正式决定。
2. `python -m backend.pipelines.publication.site DATA prepare PAYLOAD APPROVAL SEQ COMMIT CREATED`。版本和批次固定后使用现有 exchange 受控传输。仅传摘要目录，审批单独投递。
3. 确认读端已支持新分区和私有拼图。由单写者执行 `python -m backend.pipelines.publication.site INBOX install SITE APPROVAL BATCH EPOCH EXPECTED`。核对 active、序号、接收回执与版本，验收三语名单、署名和图像摘要后回传回执并用 acknowledge 核销。回执仅证明接收。中断时先核账本及指针，沿用同一批次恢复。提高水位时现有接收器会先停用旧指针，若停在此处，核对记录后以 empty 为 EXPECTED 续装。
4. 激活核对后由调度调用 `alumni.progress(decision, state.current, run=..., start=..., at=..., target=..., removed=..., first=...)`，按本批唯一序列持久化返回的私有 JSONL，重放使用原字节。removed 为本次撤回的学校集合。计数范围须覆盖合并后的学校。运行心跳及暂缓、失败由调度按原始回执记录。

## 撤回与回退

以当前已核审批和禁集为准。关系用 `person_key(person, school)`，人物用 `person_key(person)`，原图、裁剪、署名或拼图使用对应摘要。先用 `affected(prior["alumni"]["schools"], keys)` 核查所有学校。用 `withdrawal(prior, keys)` 生成待审变更，合入当前策略，维持其他禁集，重新走完整审批、发布和核销。受影响拼图一起禁用，移除整校名单和署名，补人重制后另行发布。旧 URL 应返回版本冲突。跨校同一拼图摘要一起停用。

仅同水位且禁集相容的已安装批次可用 `rollback` 代替 `install`，提供该批次原审批、原批次号及当前 EXPECTED。跨水位回退须将可保留内容重新投影到当前版本，沿用最新禁集并重新送审。禁止直接改指针或复用已撤回版本。

隔离验收运行 `python -m unittest discover -s tests -p "publication_alumni_test.py"` 和 `python -m unittest discover -s tests -p "publication_site_test.py"`。仅使用合成输入与临时目录。
