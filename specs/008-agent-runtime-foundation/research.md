# Research: Agent Runtime Foundation

## Decision: 采用“事件日志 + 状态投影”

**Decision**: `session_events` 作为不可变事实源，`agent_sessions`、`session_usage` 作为投影/聚合表；API 读取投影，事件流读取事件表。

**Rationale**: 需要断线重放、审计能力开关、恢复崩溃后的状态，同时不能让 UI 每次扫描全量事件。

**Alternatives considered**:
- 只更新 `tasks.status`：无法重放、无法审计，放弃。
- 只存事件、不建投影：UI 查询成本高，复杂聚合难，放弃。

## Decision: SQLite WAL + busy_timeout + 单写者

**Decision**: 所有 SQLite 连接统一启用 WAL、busy_timeout、foreign_keys；Gateway 账本写入通过单个写队列/锁批量提交。

**Rationale**: API 与 Gateway 是多进程；默认 rollback journal 在高频写入时容易出现 `database is locked`。

**Alternatives considered**:
- 直接换 PostgreSQL：单用户桌面过重，违反 YAGNI。
- 每个进程独立数据库：账本无法统一查询，放弃。

## Decision: SSE 作为 Session 事件流

**Decision**: 使用 SSE (`text/event-stream`) 推送 Session 事件，保留 `after` 游标；客户端断线后从最后序号重放。

**Rationale**: 事件是单向服务器推送；现有聊天已使用 SSE，复用解析和部署模型。

**Alternatives considered**:
- WebSocket：双向能力当前不需要，增加连接管理复杂度。
- 轮询：延迟高，事件多时浪费请求。

## Decision: Gateway 关联通过内部请求头

**Decision**: 内部调用 Gateway 时传递 `X-OpenTalos-Session-Id`、`X-OpenTalos-Turn-Id`、`X-OpenTalos-Agent-Run-Id`、`X-OpenTalos-Parent-Request-Id`；外部客户端不传时按独立请求记录。

**Rationale**: 不改变 OpenAI/Anthropic 请求体，兼容现有客户端；请求头可被 Gateway 中间件统一读取。

**Alternatives considered**:
- 写入 JSON body：污染上游协议，且部分 SDK 不允许额外字段。
- 只靠时间窗口猜关联：不可靠，放弃。

## Decision: 能力策略在统一执行入口拦截

**Decision**: 能力清单在代码中声明，Session 策略存 SQLite；所有工具调用进入统一 `CapabilityGate`，在审批和沙箱之前检查。

**Rationale**: 只在 UI 隐藏开关无法防止模型请求；统一入口可以覆盖直接调用、子 Agent 和别名。

**Alternatives considered**:
- 每个工具自行检查：容易漏，且策略不一致。
- 只在 Agent prompt 中声明：不是安全边界。

## Decision: 重试请求使用独立 attempt，只有实际计费成功进入 Session 汇总

**Decision**: Gateway 每次尝试保留 `attempt`、`billable`、`parent_request_id`；Session 用量只聚合 `billable=1` 的记录。

**Rationale**: Provider 超时重试可能产生重复请求；Token 账本必须避免重复计数。

**Alternatives considered**:
- 只记录最终请求：丢失失败尝试和重试诊断信息。

## Decision: 外部 Agent 本期只建运行记录，不实现完整 Supervisor

**Decision**: 复用 `agent_runs` 表达内置/外部运行，外部 Agent 适配器后续写入同一事件模型；本期不实现 PTY、进程组和 Windows 控制台。

**Rationale**: 先把 Session/运行模型稳定，避免 Supervisor 与账本同时重构。

**Alternatives considered**:
- 一次性实现所有外部 Agent 进程管理：范围过大，无法独立验证。

## Decision: 保留 30 天历史，按 Session 聚合

**Decision**: 事件和运行记录默认保留 30 天，用量账本长期保留；提供按时间范围查询。

**Rationale**: 满足监控和故障排查，避免桌面数据库无限增长。

**Alternatives considered**:
- 永久保留所有事件：体积和查询成本不可控。
- 只保留当前 Session：无法做历史审计。
