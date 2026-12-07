# Contract — 用量与观测 API

**范围**：`apps/api/model_control.py` 中与用量相关的 6 个端点 + 会话元数据缓存契约（见
`session-metadata-cache.md`）。
**兼容策略**：新增字段只增不改；`cost_usd` 类型由 `number` 变为 `number | null`（语义修复，前端必须处理 null）。
**通用查询参数**（除特别说明）：

| 参数 | 类型 | 说明 |
|---|---|---|
| `start` | `YYYY-MM-DDTHH:MM:SS`（本地） | 含边界 |
| `end` | 同上 | 含边界 |
| `status` | `failed` / `retry_success` / 具体状态 | `failed` = `status != 'ok'`；`retry_success` = 成功且有 attempt 子行 |
| `search` | string | 匹配 id / 模型 / 供应商 / 账号 / Agent |
| `agent` | string | 精确匹配 `client_name` |
| `model` | string | 精确匹配 `model_resolved` |

**通用口径（所有端点必须成立）**

1. 请求计数只统计 `parent_request_id IS NULL`。
2. `total_tokens = input + output + cached + cache_write`；`input` 不含缓存读。
3. `cache_hit_rate = cached / (input + cached) × 100`，分母为 0 时 `0`。
4. 筛选条件同时作用于列表、汇总、趋势、热力图与 CSV（同一 `FilterSpec`）。
5. `billable=0` 的行计入请求数与列表，`cost_usd = null` 且 `unpriced = false`（"不计费"由 `billable = 0` 表达）。
6. 未计价：`billable = 1 AND cost_usd = null` 时 `cost_usd = null` 且 `unpriced = true`；`unpriced_requests` / `unpriced_models` 只统计这类行；不得用 `0` 表示未计价。

---

## 1. `GET /api/model-control/usage`（概览）

**响应**

```jsonc
{
  "requests": 1284,                 // ★根请求数（含失败根请求）
  "input_tokens": 920000,
  "output_tokens": 310000,
  "cached_tokens": 5400000,
  "cache_write_tokens": 42000,      // ★新增
  "reasoning_tokens": 12000,
  "total_tokens": 6672000,          // ★= 四项之和
  "cache_hit_rate": 85.4,           // ★新增
  "cost_usd": 12.34,                // 已计价部分之和
  "unpriced_requests": 7,           // ★新增（仅 billable=1 且 cost_usd=null）
  "currency": "USD",
  "accounts": [ /* 按 provider+account 的 status='ok' 聚合 */ ],
  "providers": [ /* 同上，按 provider */ ],
  "clients": [ /* 按 client_name */ ],
  "contexts": [ /* 按 model+provider+account 的上下文窗口 */ ]
}
```

**变更点**：`requests` 由"所有 ok 行（含 attempt）"改为"根请求"；`total_tokens` 补齐 `cache_write`；
新增 `cache_write_tokens`、`cache_hit_rate`、`unpriced_requests`。
**验收**：SC-001（固定样例 1170）、SC-002（与其它面一致）。

## 2. `GET /api/model-control/usage/report`

**响应**

```jsonc
{
  "summary": { /* 同 /usage 的标量字段 */ },
  "hourly":        [ { "bucket": "2026-12-07T10", "requests": 3, "total_tokens": 1170, "output_tokens": 50, "cached_tokens": 1000, "duration_ms": 1800, "cost_usd": 0.02 } ],
  "daily":         [ { "bucket": "2026-12-07", … } ],
  "heatmap":       [ { "bucket": "2026-12-07", "requests": 3, "total_tokens": 1170, "cached_tokens": 1000, "cost_usd": 0.02 } ],  // ★受筛选（53 周窗口）
  "daily_series":  [ { "bucket": "2026-12-07", "model_resolved": "…", "provider": "…", "client_name": "…",
                       "gateway_output_tokens": 42, "gateway_duration_ms": 1200, … } ],  // ★仅网关行有计时
  "hourly_series": [ … ],  // 同字段；图表“速度”必须用 gateway_output_tokens / gateway_duration_ms
  "breakdown":     [ { "model_resolved": "…", "provider": "…", "account_name": "…", "client_name": "…", "requests": 3, "total_tokens": 1170, "cached_tokens": 1000, "cost_usd": 0.02 } ],
  "filters":       { "agents": ["Codex"], "models": ["gpt-4o"] }
}
```

**变更点**：`heatmap` 从"全量 53 周"改为"53 周窗口 ∩ 当前 status/agent/model/search"；`start/end` 不裁剪热力图
（热力图固定最近 370 天，用于长周期视图）；`bucket` 一律本地时间字符串。
**空数据**：所有数组为空且 `summary.requests = 0`，前端显示空状态而非 0 值图表（FR-017）。

## 3. `GET /api/model-control/usage/requests`

**参数**：通用参数 + `limit` (1–500, 默认 100) + `offset` (≥0)。

**响应**

```jsonc
{
  "requests": [
    {
      "id": "…", "created_at": "…", "finished_at": "…",
      "client_name": "Codex", "model_requested": "gpt-4o", "model_resolved": "gpt-4o",
      "provider": "openai", "account_name": "primary",
      "input_tokens": 100, "output_tokens": 50, "cached_tokens": 1000, "cache_write_tokens": 20,
      "reasoning_tokens": 0, "total_tokens": 1170,
      "cost_usd": null,            // ★可空
      "unpriced": true,            // ★新增（billable=1 且 cost_usd=null 时为 true）
      "cost_currency": "USD",
      "status": "ok", "billable": 1, "attempt": 1, "parent_request_id": null,
      "ttft_ms": null, "duration_ms": 1800, "reasoning_effort": "high",
      "source": "gateway"
    }
  ],
  "total": 1284,
  "limit": 100,
  "offset": 0,
  "summary": { /* 与 /usage 标量一致 */ }
}
```

**不变式**：`summary` 必须与同一参数下 `/usage/report` 的 `summary`、以及 `/usage.csv` 的行集合一致。

## 4. `GET /api/model-control/usage/sessions`

**参数**：`start`、`end`、`agent`、`model`、`project`、`search`、`limit`、`offset`。

**响应（本次新增/变更字段）**

```jsonc
{
  "summary": {
    "sessions": 42,
    "tokens": 310000,              // ★不含缓存 = input + output
    "total_tokens": 6672000,       // ★含缓存 = 四项之和
    "input_tokens": 920000,
    "output_tokens": 310000,
    "cached_tokens": 5400000,
    "cache_write_tokens": 42000,   // ★新增
    "cost_usd": 12.34,
    "active_seconds": 5400,
    "projects": 5,
    "unpriced_models": 2,          // ★语义：Token>0、billable=1 且 cost 为 null
    "unpriced_requests": 7         // ★新增（仅 billable=1）
  },
  "daily": [ { "day": "2026-12-07", "requests": 9, "sessions": 3,
               "tokens": 1170, "total_tokens": 2170,
               "input_tokens": 100, "output_tokens": 50,
               "cached_tokens": 1000, "cache_write_tokens": 20,
               "cost_usd": 0.02, "duration_ms": 540000 } ],
  "hourly": [ { "weekday": "1", "hour": 10, "requests": 3, "sessions": 1, "tokens": 1170 } ],
  "models":    [ { "model": "gpt-4o", "sessions": 3, "requests": 9, "tokens": 3510, "cost_usd": 0.06 } ],
  "projects":  [ { "project": "OpenTalos", "sessions": 3, "tokens": 3510, "cost_usd": 0.06 } ],
  "sessions":  [ /* 会话行，含 agent/project/tokens/cost/active_seconds/messages/tools */ ],
  "total": 42,
  "shape":     [ { "label": "1–5", "sessions": 12 } ],
  "skills":    [ /* name/calls/sessions/last_used/agents/projects */ ],
  "tools":     [ { "name": "shell", "calls": 5, "sessions": 2, "share": 42.1 } ],
  "tool_series": [ { "week": "2026-12-01", "tool": "shell", "calls": 5 } ],
  "filters":   { "agents": [], "models": [], "projects": [] },
  "metadata_ready": true
}
```

**口径**：`tokens` 与 `total_tokens` 同时给出，前端「不含/含缓存」直接切换，不得二次相加。
`sessions[].tokens` 在 Token 缺失时为 `null`，前端计算中位/p90/排行前必须过滤，不得按 0 处理。
`hourly.tokens` 与 `daily.total_tokens` 同为含缓存口径（当前实现为 input+output，需统一）。
**空状态**：`sessions`、`daily` 为空时前端显示“当前范围没有会话”，`metadata_ready=false` 时显示“正在索引会话元数据”。

## 5. `GET /api/model-control/usage/context`

**参数**：`start`、`end`。

```jsonc
{
  "agents": [
    { "agent": "Claude Code", "requests": 12, "avg_context": 41000, "max_context": 92000,
      "cache_hit_rate": 88.1, "compactions": 2, "compaction_threshold": 60000, "cost_usd": 1.2 }
  ],
  "gateway_contexts": [ { "model_resolved": "…", "provider": "…", "account_name": "…",
                          "requests": 9, "avg_input_tokens": 1200, "max_input_tokens": 4000,
                          "context_window": 128000 } ],
  "prompts_available": false
}
```

**约束**：`prompts_available` 恒为 `false`，响应中不得出现任何消息正文（FR-023）。

## 6. `GET /api/model-control/usage.csv`

**参数**：`start`、`end`、`status`、`search`、`agent`、`model`、`provider`、`account_name`、`client_name`。

**响应**：`text/csv; charset=utf-8`，`Content-Disposition: attachment; filename="opentalos-usage.csv"`。

| 属性 | 契约 |
|---|---|
| 列 | 现有列不变（含 `billable`、`cache_write_tokens`、`total_tokens`） |
| 行集合 | ★根请求 ∩ 当前筛选，与 `/usage/requests` 的 `total` 一致 |
| 上限 | 50 万行（超出按时间倒序截断，响应头 `X-Truncated: 1`） |
| 排序 | `created_at DESC` |
| 桌面 | 通过 `pywebview.api.save_usage_csv(url, filename)` 原生保存，不导航 |

**错误码**

| 状态 | 场景 |
|---|---|
| 400 | 参数类型非法（FastAPI 校验）、`status` 不在允许集合 |
| 404 | 删除/更新不存在的价格条目（非本契约，列在此以免混用） |
| 503 | 账本不可读（SQLite 锁/损坏）— 返回 `{"detail": "usage ledger unavailable"}` |

## 7. 变更影响面（调用方清单）

| 调用方 | 需要改 | 原因 |
|---|---|---|
| `apps/web/app/usage/page.tsx` | 是 | 热力图本地键、未计价渲染、`cost_usd` 可空、概览字段 |
| `apps/web/components/usage/SessionsPanel.tsx` | 是 | 含缓存切换改用后端 `tokens`/`total_tokens` |
| `apps/web/components/usage/ContextPanel.tsx` | 是 | 时间范围改用 `usageRange()` |
| `apps/web/lib/model-control-api.ts` | 是 | 类型新增字段、`cost_usd: number \| null` |
| `apps/gateway/main.py`（`/usage`） | 否 | 直接透传 `usage_summary()`，字段只增 |
| `packages/gateway/routing.py`（`usage_by_account`） | 否 | 路由权重沿用 input+output，属另一指标 |
| `packages/model_platform/usage_alerts.py` | 是（小） | 阈值判断需跳过 `cost_usd = null` 的行 |
