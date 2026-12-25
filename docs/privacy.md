# 隐私与数据边界（Privacy & Data）

OpenTalos 是**本地优先**的 AI 控制台：模型配置、API Key / 订阅凭据、会话记录、用量与日志默认保存在你的本机。

## 1. 本地数据目录

- 桌面/本地运行时默认使用用户数据目录（由 `apps/runtime_paths.py` 决定，例如 macOS `~/Library/Application Support/OpenTalos`）；可通过环境变量 `OPENTALOS_DATA_DIR` 覆盖。
- SQLite 数据库默认位于 `<data>/chat.db`（可用 `OPENTALOS_DB_PATH` 覆盖），包含任务/消息、模型控制面配置、请求用量与本地索引。
- 本地知识库索引保存在同一 SQLite 的 `knowledge_chunks` 表中，内容来自你上传的项目文件与任务附件；默认关键词检索完全在本机完成。若你在模型控制面显式配置了 embedding 模型（或 `EMBED_*`），混合检索会把这些片段/查询发送到你配置的 embedding 服务生成向量；未配置或不可用时自动降级为本地关键词检索。
- Trace/运行报告默认写在 `<data>/traces/`；媒体生成结果在 `<data>/media/`。
- 发行版卸载默认保留本地数据；需要彻底清理时使用 `OpenTalos --uninstall --purge --yes`（仅针对桌面安装包）。

## 2. 密钥与凭据存储

- Provider API Key、订阅账号 OAuth 凭据、同步备份凭据等仅保存在本机数据目录/本地配置中，不随 Git 仓库或应用更新上传。
- Agent 配置中的敏感字段使用本机 AES-GCM 密钥加密，密钥文件与数据目录放在一起；**迁移或备份数据目录时请同时保留该密钥**，否则加密配置不可解密。
- 不要在公开 Issue/PR/日志分享中粘贴 API Key、订阅 Cookie/Token、私钥或完整本地数据目录。
- 订阅账号池功能要求用户使用自己合法拥有的账号，并遵守对应厂商的服务条款；OpenTalos 不绕过任何厂商认证或配额限制。

## 3. 日志、Trace 与用量

- 请求账本/用量记录保存在本地 SQLite；Trace 与 HTML 报告保存在本地数据目录。
- 导出/分享诊断信息前请检查并脱敏其中的请求内容、路径与凭据。
- 遥测/统计**默认为本地或关闭**；OpenTalos 不会默认向外部服务器上报你的行为数据。任何未来可选的外部上报都必须显式同意并支持关闭。

## 4. 自托管（Docker Compose）

使用 `docker compose up` 自托管时：

- 配置、SQLite 数据库、密钥/凭据保存在命名数据卷 `opentalos-data`，挂载到容器 `/data`（`OPENTALOS_DATA_DIR=/data`、`OPENTALOS_DB_PATH=/data/chat.db`）。
- `docker compose down -v` 会**删除数据卷及其中所有本地配置/数据**；如需保留请先备份卷或使用 `docker compose down`（不带 `-v`）。
- 默认配置面向单机/本机访问（文档默认连接 `localhost`/`127.0.0.1`）；如需局域网或远程访问，请自行评估网络暴露风险并调整 CORS/反向代理、访问控制与传输安全。

## 5. 模型请求与外部服务

- OpenTalos 仅在你配置并调用 Provider/模型、搜索服务或外部 Agent 时，将请求发送到你指定的上游服务；请阅读对应上游的隐私政策与数据处理条款。
- DeepResearch/网页搜索等功能依赖外部 API（如 Tavily），需自行配置对应 Key。

## 6. 可选 Team Edition 能力

017–021 的租户、计费、OIDC、套餐限流、护栏等企业能力保留为可选自托管模块；它们不会改变上述默认本地/无外部遥测边界。是否启用由部署者决定。
