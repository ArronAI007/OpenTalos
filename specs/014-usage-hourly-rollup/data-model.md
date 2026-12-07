# Data Model — 用量小时级聚合

无迁移脚本；三张表在 `_SCHEMA` 中用 `CREATE TABLE IF NOT EXISTS` 建立。

## 1. `usage_hourly`（报表聚合）

| 字段 | 类型 | 说明 |
|---|---|---|
| `bucket_hour` | TEXT | `YYYY-MM-DDTHH`（本地时间，与账本一致） |
| `model_resolved` | TEXT NULL | 实际模型 |
| `provider` / `account_name` | TEXT NULL | 供应商 / 账号 |
| `client_name` | TEXT NULL | Agent |
| `source` | TEXT | `gateway` / `session` |
| `ok` | INTEGER | 1 = `status='ok'`，0 = 其他 |
| `requests` | INTEGER | 根请求数 |
| `input_tokens` / `output_tokens` / `cached_tokens` / `cache_write_tokens` / `reasoning_tokens` | INTEGER | 四项 Token + 推理 |
| `duration_ms` | INTEGER | 总耗时（全部来源） |
| `gateway_output_tokens` / `gateway_duration_ms` | INTEGER | 仅 `source='gateway'`，用于输出速度 |
| `cost_usd` | REAL | 已计价行费用之和 |
| `unpriced_requests` | INTEGER | `billable=1 AND cost_usd IS NULL` 的根请求数 |

主键：`(bucket_hour, model_resolved, provider, account_name, client_name, source, ok)`。
索引：`(bucket_hour)`。

## 2. `usage_session_hourly`（会话聚合）

| 字段 | 类型 | 说明 |
|---|---|---|
| `bucket_hour` | TEXT | 同上 |
| `session_id` | TEXT | 会话 id |
| `client_name` | TEXT NULL | Agent 标签（与账本 `client_name` 一致） |
| `model_resolved` / `provider` / `account_name` | TEXT NULL | 维度 |
| `requests` | INTEGER | 根请求数 |
| `input_tokens` / `output_tokens` / `cached_tokens` / `cache_write_tokens` / `reasoning_tokens` | INTEGER | |
| `duration_ms` | INTEGER | |
| `cost_usd` | REAL | |
| `first_at` / `last_at` | TEXT | 该小时内的首末请求时间（用于跨小时活跃） |
| `active_within` | REAL | 该小时内 `gap ≤ 300s` 的秒数之和 |

主键：`(bucket_hour, session_id, client_name, model_resolved, provider, account_name)`。
索引：`(bucket_hour)`。

## 3. `usage_rollup_state`（单行状态）

| 字段 | 说明 |
|---|---|
| `id` | 恒为 1（`CHECK (id = 1)`） |
| `last_rowid` | 已聚合到的账本最大 `rowid` |
| `rows` | 已聚合行数（用于识别删除/清空） |
| `cost_revision` | 价格版本（reprice 时递增的字符串） |
| `built_at` | 建立时间（诊断用） |

**不变式**

1. 聚合行的 Token 合计 = `input+output+cached+cache_write`。
2. 仅根请求（`parent_request_id IS NULL`）进入聚合。
3. `usage_hourly` 的 `cost_usd` 只累加非空费用；`unpriced_requests` 单独计数。
4. 会话行的 `active_within` ≤ 该小时跨度；跨小时由查询时补齐。

## 4. 刷新语义

```text
ensure_rollups():
  state = read state row
  current = (max(rowid), count(*), cost_revision)
  if state matches current: return            # 稳态，~40ms
  if state.cost_revision != current.cost_revision: full rebuild
  else: rebuild hours of rows with rowid > state.last_rowid
  write new state atomically (same transaction)
```

## 5. 与 010 契约的关系

对外字段、排序、空状态全部沿用 010；聚合只是内部实现。回退路径保证搜索/特殊状态结果不变。
