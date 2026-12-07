# Quickstart — 验证用量小时级聚合

## 1. 自动化

```bash
.venv/bin/pytest -q tests/gateway/test_usage_rollup.py tests/gateway tests/apps/api
```

覆盖：等价性（聚合 vs 逐行）、增量刷新、跨小时活跃、价格重算、清空自愈、回退条件。

## 2. 性能对比

```bash
# 优化后（默认走聚合）
.venv/bin/python scripts/bench_usage.py --rows 55000 --runs 5
```

期望：

| 指标 | 目标 |
|---|---|
| `usage_report(all)` | p95 < 1000ms（预计 < 150ms） |
| `usage_report(30d)` | p95 < 1000ms |
| `session_usage_report(all)` | p95 < 1000ms（预计 < 200ms） |
| `query_requests(100)` | p95 < 200ms（不变） |

## 3. 手工核对

1. 打开用量 → 请求，切换时间范围/状态/Agent/模型：汇总、趋势、热力图、明细、CSV 数字一致。
2. 打开用量 → 会话：Token、活跃时长、项目/模型排行与明细一致。
3. 修改某模型价格 → 请求页费用与未计价数量立即变化。
4. 搜索任意关键词 / 选择"重试后成功"：结果与明细一致（可接受较慢）。
5. 删除 `usage_rollup_state` 行后刷新：自动重建，数字不变。

## 4. 回滚

聚合是纯派生数据。回滚代码后旧路径继续工作；如需清空：

```sql
DELETE FROM usage_hourly;
DELETE FROM usage_session_hourly;
DELETE FROM usage_rollup_state;
```
