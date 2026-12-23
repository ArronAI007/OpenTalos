# Team Edition 与 022 缺口处置

OpenTalos 的核心定位是**本地优先的 AI 控制台（Local-first AI Control Plane）**。017–021 已实现的租户、钱包计费、OIDC/短时密钥、套餐限流、安全护栏与 Embeddings 能力保留在代码库中，作为**可选的 Team Edition（自托管团队版）能力**：

- 不进入开源 v1 首屏主宣传与首次启动主路径；
- 开源 v1 三个月内不继续扩张企业级 MaaS 特性；
- 需要团队治理的用户可在自托管环境按需启用；具体部署/权限边界见仓库配置与后续 Team Edition 文档。

> 评估基线：`specs/022-maas-gap-analysis/spec.md` 的 37 条缺口（G-01–G-37）。开源 v1 **只保留**与采纳/传播直接相关的 4 个子集，其余 33 条进入 Team Edition Backlog（不阻塞 v1.0）。

## 处置总览

| 处置 | 数量 | 缺口 |
|---|---|---|
| `v1_subset`（开源 v1 保留最小子集） | 4 | G-04、G-07、G-21、G-24 |
| `team_backlog`（Team Edition Backlog） | 33 | 其余全部缺口 |

## 逐条处置映射（G-01–G-37）

| Gap ID | 缺口名称 | 处置 | v1 范围 / 理由 |
|---|---|---|---|
| G-01 | 多实例共享状态与横向扩展 | team_backlog | 多实例/分布式属于团队自托管版生产底座 |
| G-02 | 分布式限流/配额/并发租约 | team_backlog | 依赖共享状态与多实例，团队版范围 |
| G-03 | 持久化异步任务队列与 Worker | team_backlog | 通用持久队列属于团队版运维底座 |
| G-04 | 容器化与无头服务端部署 | **v1_subset** | 仅最小单命令 Docker Compose（api/gateway/web + 共享数据卷）；不含多实例编排 |
| G-05 | 外部密钥管理/KMS 与轮换 | team_backlog | 外部 KMS 属于企业部署与合规需求 |
| G-06 | 高可用/容灾与时间点恢复 | team_backlog | HA/DR 属于团队版运维能力 |
| G-07 | 指标/Tracing/SLO 与告警路由 | **v1_subset** | 仅保留基础健康检查/请求账本/用量/Trace 可演示子集；SLO 值班告警进入 Backlog |
| G-08 | 租户数据保留/删除/驻留合规 | team_backlog | 企业合规策略非开源 v1 采纳阻塞项 |
| G-09 | 不可篡改审计导出与合规报表 | team_backlog | 企业审计与合规报表需求 |
| G-10 | 成本预测、异常检测与滥用风控 | team_backlog | 运营风控属于团队/平台能力 |
| G-11 | Files API（租户文件对象） | team_backlog | 模型能力扩展非三个月 v1 阻塞项 |
| G-12 | Batch API（离线批量推理） | team_backlog | 依赖持久队列与 Files，进入模型能力 Backlog |
| G-13 | Images API 对外开放 | team_backlog | 媒体 API 非 v1 阻塞项 |
| G-14 | Audio API（TTS/STT/翻译/Realtime） | team_backlog | 音频 API 非 v1 阻塞项 |
| G-15 | Rerank API 与 rerank 模型用途 | team_backlog | 检索排序 API 非 v1 阻塞项 |
| G-16 | Moderation API | team_backlog | 对外审核 API 非 v1 阻塞项 |
| G-17 | Video generation API | team_backlog | 视频生成 API 非 v1 阻塞项 |
| G-18 | 模型生命周期与版本治理 | team_backlog | 完整模型治理属于后续迭代 |
| G-19 | 多模态护栏 | team_backlog | 依赖媒体 API，属于团队安全治理 |
| G-20 | 向量存储/RAG 检索服务 | team_backlog | RAG/向量库非 v1 阻塞项 |
| G-21 | 公开 API 文档、Playground 与 SDK | **v1_subset** | 仅保留 README / Quickstart / 文档入口子集；完整 Playground/SDK 进入 Backlog |
| G-22 | 通用租户事件 Webhook 与回调 | team_backlog | 企业集成/异步事件需求 |
| G-23 | 用量/账单程序化导出与报表 | team_backlog | 企业财务对账需求 |
| G-24 | API 版本与弃用契约 | **v1_subset** | 仅保留公开版本策略/变更日志/README 说明子集；完整弃用通知机制进入 Backlog |
| G-25 | 意图/成本/延迟感知路由与实时路由追踪 | team_backlog | 智能路由优化非 v1 采纳阻塞项 |
| G-26 | 语义/提示缓存 | team_backlog | 成本优化能力，后续规划 |
| G-27 | A/B 实验、灰度与影子流量 | team_backlog | 平台实验能力，后续规划 |
| G-28 | 生产质量反馈与在线评估 | team_backlog | 离线评估/benchmark 已在核心能力中，在线质量反馈进入 Backlog |
| G-29 | 过载保护与准入排队 | team_backlog | 依赖持久队列，团队版/规模化能力 |
| G-30 | 租户级微调/自定义模型 | team_backlog | 训练/微调产品化非 v1 阻塞项 |
| G-31 | 上游容量与账号配额治理 | team_backlog | 规模化供应链治理，团队版需求 |
| G-32 | 自托管/专属部署与预留吞吐 | team_backlog | 长期企业与专属部署方向 |
| G-33 | 托管 Agent API（runs/threads/异步/版本） | team_backlog | 托管 Agent 服务非 v1 阻塞项 |
| G-34 | 托管 MCP 工具网关与 A2A 注册发现 | team_backlog | 租户级托管工具网关属于平台 Backlog |
| G-35 | 提示词管理与版本化 | team_backlog | API 化 prompt 管理非 v1 阻塞项 |
| G-36 | 租户自助注册/入驻与通知渠道 | team_backlog | 获客/通知自动化属于 Team Edition |
| G-37 | 计划周期自动扣费/续费与催缴 | team_backlog | 周期扣费/催缴属于商业计费 Backlog |

## 开源 v1 明确不包含

- 公网 SaaS 运营、企业 SLA/销售/合规认证/发票体系；
- 多实例/Redis/Postgres/KMS/多租户计费/身份/护栏扩张；
- 新模型 API 系列（Files/Batch/Audio/Images/Rerank/Moderation/Video 等）；
- 通用办公套件集成与长期托管服务。

上述能力如需推进，由各自独立 spec 评估；不影响开源 v1 的定位、首屏与首次成功路径。
