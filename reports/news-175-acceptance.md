# 175 新闻工作流独立离线验收报告

- 分支：`ava/news-175-acceptance`
- 基线提交：`bb89b98`（`news-discovery-172`）
- 执行时间：2026-12-23
- 执行环境：Windows 本地隔离 worktree，Node `v22.23.2`
- 测试文件：`tests/news-175-acceptance.test.mjs`
- 相关回归：`tests/news-api.test.mjs`、`tests/news-translation.test.mjs`、`scripts/news/discover.test.mjs`、`scripts/news/collect.test.mjs`

## 1. 隔离方式

测试不连接生产数据库、公网新闻源、220 New API 或 224 推理服务。

- 每次运行创建独立临时目录，写入合成 `NEWS_ROSTER`、SQLite 新闻库、发现状态库和 HTTP 缓存。
- 院校使用合成 QID `Q900175` 与保留测试域名 `acceptance-example.edu`，不读写真实院校状态。
- 所有网页、RSS、超时、HTTP 错误和模型响应均由进程内 fake loader / fake translator 注入。
- 未修改 `backend/news`、`scripts/news` 下任何实现文件；未推送、未部署、未写 227 生产目录。

## 2. 已验证契约

| 场景 | 验收结论 |
|---|---|
| 每日防重与重启 | 同一规范 URL 多次采集、跨日刷新和重新打开 SQLite 后仍只有一条新闻；TTL 内不重复抓取。 |
| 哈佛校级源与院系源 | 合成 Gazette 候选可被发现；当前院系子域 `seas.*` 受发现前缀策略限制，详见已知缺口。 |
| 校属与同名机构 | 仅接受本校主机及子域；仿冒域名、跨校 canonical 和非允许主机被拒绝。 |
| 代理超时与退避 | `AbortError` 映射为 `network-timeout`，首次退避 1 小时；退避时间持久化，重开状态库后仍生效。 |
| 日界/重启租约 | 过期 discovery lease 在重新发布状态时被标记为 `interrupted`，避免旧持有者继续覆盖。 |
| 阻断后零翻译、零展示 | `pending` 与 `rejected` 条目不进入翻译队列，不写标题/摘要翻译，公开新闻 API 返回空数组；拒绝状态不会被后续采集自动复活。 |
| 中性涉华与无关负面控制 | 已批准的中性中文/英文/日文内容和无关负面校园新闻可正常进入既有翻译流程，未做简单关键词过度拦截。 |
| 提示注入 | 模型返回 URL、HTML 或不合法译文时不落库；新闻标题只作为待处理数据，不获得工具权限。 |
| 内容更新与旧缓存 | 正文摘要可被新非空摘要更新；HTTP 成功缓存到期后失效；标题变更后不继承旧标题译文。 |
| 异常待审 | 待审、拒绝、无效模型输出和旧数据保留路径均有断言。 |

## 3. 当前基线缺口

以下三项在 `bb89b98` 上仍未形成完整产品契约。测试以 `[known-gap]` 保留可执行失败证据；缺口关闭后，测试包装器会要求将其转为普通强断言。

1. **院系级新闻源覆盖不足**

   `visibleURL` 只允许有限的中心新闻子域前缀，且 `collectNews` 在第一个成功来源返回后结束。Gazette 有旧稿、SEAS 有新稿时，当前单源模型不能保证采集到 SEAS。

   后续需要学校/学院/院系来源注册表，或把聚合搜索作为发现与补全层，并在原始出版方页面校验通过后固化院系来源。

2. **缺少采集前的自动化涉华内容策略闸门**

   当前系统只有人工 `pending/rejected` 审核状态；常规 refresh 导入路径默认批准。本报告验证的是“一旦策略层或人工置为 pending/rejected，翻译与公开展示均被阻断”，不能证明已有自动涉华负面语义识别。

   上线前需要明确策略规则、三语判定、误申诉/复核、审计字段和模型调用前状态机；在该闸门接入前，不应宣称自动拦截已实现。

3. **跨源同稿聚类缺失**

   当前持久化唯一性以规范 URL 为主。同一报道在校级 Gazette、院系站或转载源使用不同 URL 时，可能形成多张公开卡片。需要 canonical URL、标题/日期/来源指纹和跨源故事聚类表。

## 4. 测试证据

新增离线验收：

```text
node --test tests/news-175-acceptance.test.mjs
# tests 13
# pass 13
# fail 0
```

其中 3 项为 `[known-gap]` 契约测试，分别对应院系源、采集前策略闸门和跨源去重；它们在基线实现上按预期捕获失败，并由测试包装器显式标记为已知缺口。

相关新闻模块回归：

```text
node --test \
  tests/news-175-acceptance.test.mjs \
  tests/news-api.test.mjs \
  tests/news-translation.test.mjs \
  scripts/news/discover.test.mjs \
  scripts/news/collect.test.mjs
# tests 53
# pass 53
# fail 0
```

原始 TAP 输出保存在：

- `reports/news-175-acceptance.tap.txt`
- `reports/news-175-related.tap.txt`

## 5. 建议的下一步

1. 为院系来源建立独立 `source_type=department`、调度周期、健康状态和归属证据。
2. 在 refresh 入库前增加可审计的策略决策层；阻断状态必须早于翻译入队和公开 API 读取。
3. 增加跨源故事聚类与 canonical 选择，保留所有来源 URL 作为证据，但公开层只展示主卡片。
4. 上述实现完成后，将本报告中的 3 个 `[known-gap]` 测试转为普通验收断言并接入 CI。
