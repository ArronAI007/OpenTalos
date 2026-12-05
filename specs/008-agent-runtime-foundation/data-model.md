# Data Model: Agent Runtime Foundation

## Storage Strategy

- 使用现有 SQLite 数据库文件，迁移通过 `packages/storage/sqlite.py` 统一执行。
- `session_events` 是追加式事实表；`agent_sessions`、`session_usage` 是可重建投影。
- 所有时间使用 UTC ISO-8601 字符串，界面按本地时区展示。
- 所有 ID 为 UUID hex 字符串。

## Entity: AgentSession

对应一次用户任务/对话执行。

| Field | Type | Constraints | Notes |
|---|---|---|---|
| `id` | TEXT | PK | UUID |
| `task_id` | TEXT | NOT NULL, INDEX | 关联现有任务 |
| `agent_id` | TEXT | NULL | 内置或外部 Agent 标识 |
| `status` | TEXT | NOT NULL | `idle/running/waiting_approval/tool_running/completed/failed/cancelled` |
| `current_turn_id` | TEXT | NULL | 当前轮次 |
| `created_at` | TEXT | NOT NULL | UTC |
| `updated_at` | TEXT | NOT NULL | UTC |
| `ended_at` | TEXT | NULL | 终态时间 |
| `error` | TEXT | NULL | 可读错误，限制长度 |
| `metadata` | TEXT | NULL | JSON，非敏感附加信息 |

**State transitions**:

```text
idle → running
running → waiting_approval | tool_running | completed | failed | cancelled
waiting_approval → running | cancelled | failed
tool_running → running | failed | cancelled
completed/failed/cancelled → terminal（不再迁移）
```

## Entity: SessionTurn

一次用户输入及对应的 Agent 响应。

| Field | Type | Constraints | Notes |
|---|---|---|---|
| `id` | TEXT | PK | UUID |
| `session_id` | TEXT | NOT NULL, FK, INDEX | 关联 Session |
| `ordinal` | INTEGER | NOT NULL, >=1 | 轮次序号 |
| `status` | TEXT | NOT NULL | `running/completed/failed/cancelled` |
| `started_at` | TEXT | NOT NULL | UTC |
| `ended_at` | TEXT | NULL | UTC |
| `input_tokens` | INTEGER | NOT NULL DEFAULT 0 | 汇总 |
| `output_tokens` | INTEGER | NOT NULL DEFAULT 0 | 汇总 |

**Constraints**: `UNIQUE(session_id, ordinal)`。

## Entity: SessionEvent

不可变事件，供审计和断线重放。

| Field | Type | Constraints | Notes |
|---|---|---|---|
| `id` | TEXT | PK | UUID |
| `session_id` | TEXT | NOT NULL, INDEX | 关联 Session |
| `sequence` | INTEGER | NOT NULL, >=1 | Session 内单调递增 |
| `turn_id` | TEXT | NULL | 关联轮次 |
| `agent_run_id` | TEXT | NULL | 关联 AgentRun |
| `request_id` | TEXT | NULL | 关联 GatewayRequest |
| `type` | TEXT | NOT NULL | 事件类型 |
| `payload` | TEXT | NOT NULL | JSON，必须脱敏 |
| `created_at` | TEXT | NOT NULL | UTC |

**Constraints**: `UNIQUE(session_id, sequence)`；事件只插入不更新。

**Event types (initial)**:

```text
session.started
session.status_changed
session.completed
session.failed
session.cancelled
turn.started
turn.completed
agent.started
agent.finished
tool.started
tool.finished
tool.denied
approval.requested
approval.resolved
usage.updated
external.stdout
external.stderr
external.exited
```

## Entity: SessionUsage

按 Session/Provider/模型聚合的用量投影。

| Field | Type | Constraints | Notes |
|---|---|---|---|
| `id` | TEXT | PK | UUID |
| `session_id` | TEXT | NOT NULL, INDEX | 关联 Session |
| `provider` | TEXT | NULL | Provider |
| `model` | TEXT | NULL | 模型 |
| `input_tokens` | INTEGER | NOT NULL DEFAULT 0 | 汇总 |
| `output_tokens` | INTEGER | NOT NULL DEFAULT 0 | 汇总 |
| `cached_tokens` | INTEGER | NOT NULL DEFAULT 0 | 汇总 |
| `reasoning_tokens` | INTEGER | NOT NULL DEFAULT 0 | 汇总 |
| `total_tokens` | INTEGER | NOT NULL DEFAULT 0 | 汇总 |
| `cost_usd` | REAL | NOT NULL DEFAULT 0 | 以 USD 记账 |
| `cost_currency` | TEXT | NOT NULL DEFAULT 'USD' | 展示币种 |
| `requests` | INTEGER | NOT NULL DEFAULT 0 | 成功计费请求数 |
| `updated_at` | TEXT | NOT NULL | UTC |

**Constraints**: `UNIQUE(session_id, provider, model)`。

## Entity: CapabilityDefinition

代码内静态清单，不落库。

| Field | Type | Constraints | Notes |
|---|---|---|---|
| `id` | TEXT | 唯一 | 如 `shell`、`file_write` |
| `kind` | TEXT | 枚举 | `tool/skill/mcp/subagent/context` |
| `risk` | TEXT | 枚举 | `low/medium/high` |
| `default_enabled` | BOOLEAN | 必填 | 默认策略 |
| `default_approval` | TEXT | 枚举 | `never/always/session` |
| `sandbox` | TEXT | 枚举 | `none/workspace/required` |
| `description` | TEXT | 必填 | 用户可读 |

## Entity: SessionCapabilityPolicy

某个 Session 实际生效的能力策略。

| Field | Type | Constraints | Notes |
|---|---|---|---|
| `session_id` | TEXT | PK 组成, FK | Session |
| `capability_id` | TEXT | PK 组成 | 能力标识 |
| `enabled` | INTEGER | NOT NULL, 0/1 | 是否启用 |
| `approval` | TEXT | NOT NULL | `never/always/session` |
| `sandbox` | TEXT | NOT NULL | `none/workspace/required` |
| `source` | TEXT | NOT NULL | `default/user/agent` |
| `updated_at` | TEXT | NOT NULL | UTC |

**Validation**: capability 必须存在于 `CapabilityDefinition`；`enabled=0` 时不得执行。

## Entity: AgentRun

一次 Agent 执行，内置和外部共用。

| Field | Type | Constraints | Notes |
|---|---|---|---|
| `id` | TEXT | PK | UUID |
| `session_id` | TEXT | NOT NULL, FK, INDEX | Session |
| `turn_id` | TEXT | NULL, FK | 轮次 |
| `parent_run_id` | TEXT | NULL | 子 Agent |
| `agent_id` | TEXT | NOT NULL | 内置/外部 Agent |
| `kind` | TEXT | NOT NULL | `builtin/external` |
| `status` | TEXT | NOT NULL | `starting/running/completed/failed/cancelled` |
| `started_at` | TEXT | NOT NULL | UTC |
| `ended_at` | TEXT | NULL | UTC |
| `exit_code` | INTEGER | NULL | 外部 Agent |
| `error` | TEXT | NULL | 可读错误 |
| `metadata` | TEXT | NULL | JSON，不含凭证 |

## Entity: GatewayRequestCorrelation

扩展现有 `gateway_requests`。

| Added Field | Type | Constraints | Notes |
|---|---|---|---|
| `session_id` | TEXT | NULL, INDEX | 可空；外部调用独立 |
| `turn_id` | TEXT | NULL | 轮次 |
| `agent_run_id` | TEXT | NULL | AgentRun |
| `parent_request_id` | TEXT | NULL | 重试/嵌套 |
| `attempt` | INTEGER | NOT NULL DEFAULT 1 | >=1 |
| `billable` | INTEGER | NOT NULL DEFAULT 1 | 0/1 |

**Rules**:

- 没有 `session_id` 的请求仍正常记录。
- Session 汇总只聚合 `billable=1 AND status='ok'` 的请求。
- 重试请求使用同一 `parent_request_id`，但保留独立 `id` 和 `attempt`。

## Relationships

```text
Task 1 ── * AgentSession
AgentSession 1 ── * SessionTurn
AgentSession 1 ── * SessionEvent
AgentSession 1 ── * SessionUsage
AgentSession 1 ── * AgentRun
AgentRun 1 ── * GatewayRequestCorrelation
SessionTurn 1 ── * AgentRun
SessionTurn 1 ── * SessionEvent
```

## Migration Notes

- 新表使用 `CREATE TABLE IF NOT EXISTS`。
- `gateway_requests` 使用 `ALTER TABLE ADD COLUMN`，旧请求字段为 NULL，不伪造 Session 关联。
- 旧任务首次打开监控时按需创建 Session，不回填所有历史事件。
- 事件保留 30 天，清理任务只能删除终态 Session 的旧事件，不能删除仍在运行的 Session。
