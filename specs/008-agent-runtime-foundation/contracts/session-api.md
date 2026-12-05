# Contract: Session API

所有接口前缀：`/api/sessions`。请求/响应使用 JSON，错误使用 `{ "detail": "..." }`。

## GET `/api/sessions/{session_id}`

返回 Session 当前状态投影。

**200 Response**

```json
{
  "session": {
    "id": "sess_hex",
    "task_id": "task_hex",
    "agent_id": "react",
    "status": "running",
    "current_turn_id": "turn_hex",
    "created_at": "2026-12-05T10:00:00Z",
    "updated_at": "2026-12-05T10:00:05Z",
    "ended_at": null,
    "error": null,
    "usage": {
      "input_tokens": 1200,
      "output_tokens": 340,
      "cached_tokens": 100,
      "reasoning_tokens": 50,
      "total_tokens": 1540,
      "cost_usd": 0.0123,
      "cost_currency": "USD"
    }
  }
}
```

**Errors**: `404` Session 不存在；`400` 非法 ID。

## GET `/api/sessions/{session_id}/events?after={sequence}&limit={limit}`

回放事件。

**Query**

| Name | Type | Default | Constraints |
|---|---|---|---|
| `after` | integer | 0 | >=0 |
| `limit` | integer | 200 | 1..1000 |

**200 Response**

```json
{
  "events": [
    {
      "id": "evt_hex",
      "session_id": "sess_hex",
      "sequence": 12,
      "turn_id": "turn_hex",
      "agent_run_id": "run_hex",
      "request_id": "req_hex",
      "type": "tool.started",
      "payload": {"tool": "shell", "call_id": "call_1"},
      "created_at": "2026-12-05T10:00:03Z"
    }
  ],
  "next_after": 12
}
```

**Errors**: `404` Session 不存在；`400` 游标非法。

## GET `/api/sessions/{session_id}/events/stream?after={sequence}`

SSE 事件流。

**Headers**

```text
Content-Type: text/event-stream
Cache-Control: no-cache
Connection: keep-alive
```

**Event format**

```text
id: 13
event: session
data: {"sequence":13,"type":"tool.finished","payload":{...},"created_at":"..."}

: keep-alive
```

- 连接建立后先补发 `after` 之后的历史事件。
- 每 15 秒发送注释心跳。
- 客户端断线后使用最后 `id` 作为新的 `after`。
- 会话终态后服务端发送 `session.completed`/`session.failed`/`session.cancelled` 并关闭流。

## GET `/api/sessions/{session_id}/usage`

返回按 Provider/模型拆分的用量。

```json
{
  "session_id": "sess_hex",
  "currency": "USD",
  "totals": {
    "input_tokens": 1200,
    "output_tokens": 340,
    "cached_tokens": 100,
    "reasoning_tokens": 50,
    "total_tokens": 1540,
    "cost_usd": 0.0123,
    "requests": 2
  },
  "breakdown": [
    {
      "provider": "deepseek",
      "model": "deepseek-flash",
      "input_tokens": 1200,
      "output_tokens": 340,
      "cached_tokens": 100,
      "reasoning_tokens": 50,
      "total_tokens": 1540,
      "cost_usd": 0.0123,
      "requests": 2
    }
  ]
}
```

**Errors**: `404` Session 不存在。

## POST `/api/sessions/{session_id}/cancel`

请求取消正在运行的 Session。

**Request**: 无 body。

**200 Response**

```json
{"cancelled": true, "status": "cancelled"}
```

**409**: Session 已是终态；返回当前状态。

## GET `/api/sessions?status={status}&task_id={task_id}&limit={limit}`

列出 Session（用于运行记录页）。

- `status` 可选，枚举同 Session 状态。
- `task_id` 可选。
- `limit` 默认 50，1..200。
