# Contract: Capability API

所有接口前缀：`/api/capabilities` 或 `/api/sessions/{session_id}/capabilities`。

## GET `/api/capabilities`

返回代码中声明的能力清单。

```json
{
  "capabilities": [
    {
      "id": "shell",
      "kind": "tool",
      "risk": "high",
      "default_enabled": false,
      "default_approval": "always",
      "sandbox": "required",
      "description": "Run shell commands"
    },
    {
      "id": "web_search",
      "kind": "tool",
      "risk": "low",
      "default_enabled": true,
      "default_approval": "never",
      "sandbox": "none",
      "description": "Search the web"
    }
  ]
}
```

## GET `/api/sessions/{session_id}/capabilities`

返回该 Session 实际生效的策略。

```json
{
  "session_id": "sess_hex",
  "capabilities": [
    {
      "id": "shell",
      "enabled": false,
      "approval": "always",
      "sandbox": "required",
      "source": "user"
    }
  ]
}
```

## PUT `/api/sessions/{session_id}/capabilities`

替换或增量更新策略。

**Request**

```json
{
  "capabilities": [
    {"id": "shell", "enabled": true, "approval": "always", "sandbox": "required"},
    {"id": "file_write", "enabled": false}
  ]
}
```

**Validation**

- `id` 必须存在。
- `enabled` 必填布尔。
- `approval` 可选，枚举 `never/always/session`。
- `sandbox` 可选，枚举 `none/workspace/required`。
- 未知字段返回 `422`。

**200 Response**

```json
{"session_id": "sess_hex", "capabilities": [...]}
```

**Errors**: `400` 非法能力/策略；`404` Session 不存在；`409` Session 已进入终态。

## 执行前拦截契约

所有工具执行入口必须调用：

```text
CapabilityGate.check(session_id, capability_id, context)
  → allowed
  → denied(reason)
  → approval_required(request)
```

- `denied` 时不得产生任何工具副作用。
- `approval_required` 时写入 `approval.requested` 事件，等待用户决定。
- 策略变化写入 `session.status_changed` 或 `capability.updated` 审计事件。
- 子 Agent 继承所属 Session 的策略，不得自行放宽。
