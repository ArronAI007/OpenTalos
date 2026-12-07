# Contract — 聚合表与刷新

## 1. 表（`chat.db`）

见 `data-model.md`。所有表由 `GatewayRequestLog.__init__` 的 `_SCHEMA` 创建（`IF NOT EXISTS`）。

## 2. 刷新入口

```python
log.ensure_rollups() -> None      # 幂等；稳态 ~40ms；增量重建受影响小时
log.rebuild_rollups() -> None     # 强制全量重建（价格变更/自愈/测试）
```

**不变式**

1. 只能在根请求上聚合（`parent_request_id IS NULL`）。
2. Token 合计使用 `input+output+cached+cache_write`。
3. 每小时的 `DELETE` 与 `INSERT` 在同一事务内完成。
4. 状态行与聚合数据同事务更新；任何异常回滚，旧聚合保持可用。
5. `ensure_rollups()` 可被并发调用；后到者看到已更新状态后直接返回。
6. 响应中的费用按 `1e-6` 取整（显示精度 4 位小数）：预聚合按桶相加与逐行相加的浮点顺序不同，
   取整后两条路径逐字段完全相等。

## 3. 查询切换

| 条件 | 路径 |
|---|---|
| 无 `search`，`status ∈ {None, "failed"}` | 聚合 |
| `status == "retry_success"` 或其他具体状态 | 逐行 |
| 有 `search` | 逐行 |
| 聚合状态缺失/损坏 | 自动全量重建后走聚合 |

响应字段与 010 的 `contracts/usage-api.md` 完全一致。

## 4. 失败与自愈

| 场景 | 行为 |
|---|---|
| 聚合表不存在（旧库） | 建表 + 首次 `ensure_rollups()` 全量回填 |
| 状态行为空/被删 | 同上（自愈） |
| 聚合表被清空但状态行存在 | `rows` 校验不通过 → 全量重建 |
| 重建中途异常 | 事务回滚；下次调用重试 |
| 价格/币种变更 | `reprice` 递增 `cost_revision` → 下次查询全量重建 |

## 5. 验收

```bash
.venv/bin/pytest -q tests/gateway/test_usage_rollup.py
.venv/bin/python scripts/bench_usage.py --rows 55000 --runs 5
```

期望：聚合与逐行在固定样例上 27 个字段相等；报表与会话 p95 < 1000ms。
