# Contract: Gateway Correlation

## 内部请求头

OpenTalos 内部调用 Gateway 时附加：

```text
X-OpenTalos-Session-Id: <session_id>
X-OpenTalos-Turn-Id: <turn_id>
X-OpenTalos-Agent-Run-Id: <agent_run_id>
X-OpenTalos-Parent-Request-Id: <parent_request_id>
```

约束：

- 头可选；外部客户端不传时按独立请求记录。
- 头值必须是 UUID/受限字符串，最长 128。
- Gateway 不信任这些头做鉴权，只用于关联和审计。
- 不得把请求头写入上游 Provider 请求。

## Gateway 请求记录扩展

`gateway_requests` 新增：

```text
session_id TEXT
turn_id TEXT
agent_run_id TEXT
parent_request_id TEXT
attempt INTEGER NOT NULL DEFAULT 1
billable INTEGER NOT NULL DEFAULT 1
```

## 重试语义

- 每次实际网络尝试一条记录。
- `parent_request_id` 指向首次尝试的请求 ID。
- 只有最终计费成功的请求 `billable=1`；失败/未计费尝试 `billable=0`。
- Session 用量只聚合 `billable=1 AND status='ok'`。

## 事件关联

Gateway 完成请求后写入：

```json
{
  "type": "usage.updated",
  "session_id": "sess_hex",
  "turn_id": "turn_hex",
  "agent_run_id": "run_hex",
  "request_id": "req_hex",
  "payload": {
    "input_tokens": 1200,
    "output_tokens": 340,
    "cached_tokens": 100,
    "reasoning_tokens": 50,
    "cost_usd": 0.0123,
    "cost_currency": "USD"
  }
}
```

没有 Session 的请求不写 Session 事件，但仍写入 Gateway 账本。
