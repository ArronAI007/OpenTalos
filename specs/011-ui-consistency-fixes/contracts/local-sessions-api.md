# Contract — `/api/local-sessions`

**范围**：`apps/api/local_session_routes.py`
**兼容策略**：只新增字段；`tokens` 由恒为 0 变为可空（语义修复，前端必须处理 `null`）。

## 1. `GET /api/local-sessions`

**参数**

| 参数 | 类型 | 说明 |
|---|---|---|
| `source` | string（可选） | `codex` / `claude-code` / `pi` / `dsh` / `workbuddy` |
| `q` | string（可选） | 匹配标题、预览、cwd、来源名、模型 |
| `limit` | int 1..1000，默认 250 | |

**响应**

```jsonc
{
  "home": "/Users/me",
  "sources": [ { "id": "codex", "name": "Codex", "count": 12 } ],
  "sessions": [
    {
      "id": "codex:11111111-1111-1111-1111-111111111111",
      "source": "codex",
      "source_name": "Codex",
      "session_id": "11111111-1111-1111-1111-111111111111",
      "title": "重构用量页",
      "cwd": "/work/opentalos",
      "updated_at": "2026-12-07T10:00:00",
      "user_message_count": 6,
      "message_count": 14,
      "model": "gpt-4o",
      "tokens": 15230,             // ★ number | null
      "tokens_missing": false,     // ★ 新增；tokens === null 时为 true
      "cost_usd": null,            // 未计价 / 未知
      "archived": false,           // 保留既有字段
      "subagent": false,
      "parent_session_id": null
    }
  ]
}
```

**不变式**

1. `tokens_missing === (tokens === null)`。
2. `(source, session_id)` 唯一；不同来源同 id 各自独立取值。
3. `tokens = Σ(input+output)`，与 `/api/model-control/usage/sessions` 的「不含缓存」口径一致。
4. 列表仍从元数据缓存返回，不触发全量解析（P95 < 500ms）。
5. 会话文件已删除 → 该条目不出现。

## 2. `GET /api/local-sessions/{source}/{session_id}`

响应字段不变（详情已包含 `total_tokens` 等）。新增约束：

- 详情中的 `total_tokens` 若为 0 且日志无 usage，前端按"未知"展示（不下结论）。
- 非法 source / session_id 仍返回 404（沿用现有校验）。

**错误码**

| 状态 | 场景 |
|---|---|
| 404 | 不支持的 source、非法 session id、文件不存在 |
| 500 | 仅当元数据缓存与磁盘同时不可读；单个坏日志必须跳过 |

## 3. 调用方变更

| 调用方 | 变更 |
|---|---|
| `apps/web/app/conversations/page.tsx` | 渲染 `tokens ?? "未知"`，不再用 `> 0` 判断 |
| `apps/web/lib/local-sessions-api.ts` | 类型加 `tokens: number \| null`、`tokens_missing: boolean`；`resumeCommand` 改为从 `session-resume.ts` 导入 |
| `apps/web/components/conversations/LocalSessionDetailDialog.tsx` | 继续命令用同一映射；unsupported 时禁用按钮并显示原因 |
| `apps/web/components/usage/SessionsPanel.tsx` | 删除内联映射，改用 `session-resume.ts` |
