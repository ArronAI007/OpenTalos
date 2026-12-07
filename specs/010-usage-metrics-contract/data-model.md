# Data Model — 用量指标契约与回归防护

**原则**：不新增表、不新增列、不做迁移。全部改动是"派生字段语义 + 响应字段 + 文件格式版本"。
唯一允许的存储层语义变化：`gateway_requests.cost_usd` 由"0 表示没价"改为"NULL 表示未计价"。

## 1. 用量账本记录（`gateway_requests`，已存在）

| 字段 | 类型 | 本次语义 |
|---|---|---|
| `id` | TEXT PK | 请求 id |
| `created_at` / `finished_at` | TEXT | **本地**无时区 `YYYY-MM-DDTHH:MM:SS.ffffff`，日界与小时分桶均按本地时间 |
| `parent_request_id` | TEXT NULL | NULL = 根请求（所有请求计数只看根） |
| `attempt` / `billable` | INTEGER | 重试序号 / 是否计费（本地拒绝=0） |
| `model_requested` / `model_resolved` | TEXT | 客户端请求模型 / 实际发送模型 |
| `provider` / `account_name` / `client_name` | TEXT | 供应商 / 账号 / Agent |
| `input_tokens` | INTEGER | **不含缓存读**的输入 |
| `output_tokens` | INTEGER | 输出 |
| `cached_tokens` | INTEGER | 缓存读 |
| `cache_write_tokens` | INTEGER | 缓存写 |
| `reasoning_tokens` | INTEGER | 推理（已含在 output 内） |
| `cost_usd` | REAL **NULL** | **NULL = 未计价**；数值（含 0） = 已计价 |
| `cost_currency` | TEXT | 币种 |
| `ttft_ms` / `duration_ms` | INTEGER NULL | 首字耗时 / 总耗时（会话日志多无 ttft） |
| `status` | TEXT | `ok` / `error` / … |
| `source` | TEXT | `gateway` / `session` |

### 派生值（不作为列存储）

| 名称 | 定义 | 使用位置 |
|---|---|---|
| `tokens`（不含缓存） | `input + output`；**Token 缺失时为 `null`**（不参与中位/p90/均值/排行/趋势） | 会话列表/排行/趋势“Token”列（明细列使用 `total_tokens`） |
| `total_tokens`（含缓存） | `input + output + cached + cache_write` | 概览、请求页汇总、CSV、热力图 |
| `cache_hit_rate` | `cached / (input + cached) × 100`，分母 0 → 0 | 请求页/会话页/上下文页 |
| `unpriced` | `cost_usd IS NULL AND billable = 1`（被拒绝请求不计入未计价） | 明细行、汇总计数 |
| `active_seconds` | 相邻请求 `gap ≤ 300s` 的间隔求和 | 会话页活跃时长 |
| `context_tokens`（单次） | `input + cached` | 上下文页平均/峰值 |
| `output_speed` | `output / gateway 耗时`（仅 gateway 且耗时 > 0） | 请求明细 |

### 校验规则

- Token 字段非负；写入端已做 `max(0, ...)`（`pricing.estimate_cost` 内）。
- Token 缺失（旧日志/无 usage 字段）时 `tokens` 为 `null`，聚合函数必须跳过，不得补 0；会话响应用 `tokens_missing = true` 标注。
- `billable=0` 的行不得带 `cost_usd`（重算时写 NULL），但**不得**被判为 `unpriced`：未计价只对 `billable = 1` 的行成立。
- `parent_request_id` 非空时必须带 `attempt ≥ 2`（`record_attempt` 已保证）。
- `cost_currency` 与 `control_settings` 的币种一致（改币种即全表重算）。

### 状态迁移（费用）

```text
                 ┌──────────── 有自定义价 / 有内置估算价 ────────────┐
未计价(NULL) ─────┤                                                   ├──▶ 已计价(数值)
     ▲           └──────────── 两价皆无 / 删除自定义价 ───────────────┘
     └────────────────────────── reprice(force=true) ────────────────────┘
```

- 触发：保存价格、删价、改币种、会话日志导入完成、后台定时 reprice。
- 不变式：重算只改 `cost_usd`/`cost_currency`，**永不改 Token 字段**。

## 2. 会话元数据快照（文件 `session-metadata.json`，格式 v2）

位置：`<data>/cache/session-metadata.json`（`<data>` = `OPENTALOS_DATA_DIR` 或仓库 `.data`）。

```jsonc
{
  "version": 2,
  "home": "/Users/me",           // 产生该快照的 home，用于隔离校验
  "scanned_at": 1765142400,       // epoch 秒，24h TTL
  "sessions": [
    {
      "session_id": "…",
      "source": "codex|claude|pi|dsh|workbuddy",
      "title": "…",
      "project": "…",
      "cwd": "…",
      "file": "…",
      "size_bytes": 1234,
      "updated_at": "2026-12-07T10:00:00",
      "started_at": "2026-12-06T09:00:00",
      "messages": 12, "user_messages": 4, "assistant_messages": 8,
      "tool_calls": 3,
      "models": ["…"],
      "skills": {"review": 2},
      "tools": {"shell": 5},
      "tool_days": {"shell|2026-12-06": 5},
      "compactions": 1
    }
  ]
}
```

### 校验 / 失效

| 条件 | 行为 |
|---|---|
| 文件不存在 / JSON 非法 / `version != 2` | 视为未命中，触发重扫 |
| `home != 当前 home` | 视为未命中（不读取、不展示） |
| `scanned_at` 超过 24h | 视为未命中 |
| 会话文件 mtime/size 变化 | 由 `SessionMetadataScanner` 增量重扫后整体重写 |

不变式：**同一进程内不得把 A 数据目录的快照返回给 B 数据目录**；缓存写入是原子替换
（临时文件 + `os.replace`）。

## 3. 模型价格条目（`control_model_prices`，已存在）

| 字段 | 说明 |
|---|---|
| `model_id` | 模型标识（精确匹配；估算价表支持前缀族匹配） |
| `input_per_mtok` / `output_per_mtok` | 必填 |
| `cached_per_mtok` / `cache_write_per_mtok` / `reasoning_per_mtok` | 可选，缺省回退 input/output |
| 币种 | 全局 `control_settings.price_currency` |

**价格解析优先级**（唯一实现 `model_platform.pricing.resolve_price`）：

```text
用户自定义价（精确 model_id）
  > 内置估算价（DEFAULT_MODEL_PRICES，精确或前缀族）
    > 无价 → estimate_cost 返回 None → cost_usd = NULL（未计价）
```

## 4. 用量报表响应模型（派生，非存储）

| 响应 | 关键字段（★ = 本次新增/语义变更） |
|---|---|
| `GET /usage`（概览） | `requests`★根请求数、`total_tokens`★四元组合计、`input_tokens`、`output_tokens`、`cached_tokens`★、`cache_write_tokens`★、`unpriced_requests`★、`cost_usd`、`accounts/providers/clients/contexts` |
| `GET /usage/report` | `summary`（同上 + `cache_hit_rate`）、`hourly`、`daily`、`heatmap`★受筛选、`daily_series`、`hourly_series`、`breakdown`、`filters` |
| `GET /usage/requests` | `requests[]`（每行 ★`unpriced`、★`cost_usd` 可空）、`total`、`summary` |
| `GET /usage/sessions` | `summary`（★`tokens`、★`total_tokens`、★`cache_write_tokens`、★`unpriced_models`、`unpriced_requests`）、`daily`（★`tokens`/`total_tokens`）、`hourly`、`models`、`projects`、`sessions`、`shape`、`skills`、`tools`、`tool_series`、`filters`、`metadata_ready` |
| `GET /usage/context` | `agents[]`、`gateway_contexts[]`、`prompts_available`（恒 false，不落盘提示词） |
| `GET /usage.csv` | 列不变；★行集合 = 根请求 ∩ 当前筛选 |
| `GET /local-sessions` | ★缓存按 home 隔离；`sessions[].total_tokens` 仍为 0 时前端不展示（D8 属独立 spec） |

## 5. 与 009 §11 Spec-kit 模板 `data-model.md` 的差异

009 建议新增表/字段/迁移；本特性**明确不迁移**：所有缺口用派生字段与响应字段解决，迁移风险（5 万行账本、
双端读取方）与收益不成比例。若后续需要"价格来源审计"再单独引入表。
