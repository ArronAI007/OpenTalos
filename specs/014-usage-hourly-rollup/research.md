# Phase 0 Research — 用量小时级聚合

## R1 — 两张聚合表，不引入通用物化视图

**Decision**: `usage_hourly`（报表维度）与 `usage_session_hourly`（会话维度）。
报表表维度：`(bucket_hour, model_resolved, provider, account_name, client_name, source, ok)`；
会话表维度：`(bucket_hour, session_id, client_name, model_resolved, provider, account_name)`。

**Rationale**: 两个视图的聚合粒度不同；强行合一会让报表多一层分组。行数估算：5.5 万行 → 报表表约
4k 行、会话表约 3k 行（密集数据）。

**Alternatives**: 通用 rollup 框架（维度可配）→ 过度设计，被拒。

## R2 — 增量刷新按"受影响小时"重建，写入路径不背成本

**Decision**: 状态表记录 `last_rowid`、`rows`、`cost_revision`、`built_at`。查询入口调用
`_ensure_rollups()`：
- 若 `last_rowid`/`rows`/`cost_revision` 与账本当前值一致 → 直接读聚合（~40ms 校验）。
- 否则找出 `rowid > last_rowid` 的 `created_at` 小时集合，逐个 `DELETE + INSERT ... SELECT` 重建
  （单小时通常几十~几百行，毫秒级）。
- `cost_revision` 变化（改价/删价/币种）→ 全量重建（5.5 万行约 1–2s，仅价格变更时一次）。

**Rationale**: 写请求（聊天每轮）只改账本，不碰聚合；下一次查询用 ≤50ms 的增量重建追平，满足
FR-005/FR-010。没有异步任务，也就不存在"聚合落后"的窗口。

**Alternatives**: 后台定时重建 → 存在最多 30s 的数据陈旧窗口，且测试不稳定；被拒。

## R3 — 会话活跃时长跨小时

**Decision**: 会话小时表存 `first_at`、`last_at`、`active_within`（该小时内相邻请求间隔 ≤300s 的秒数）。
查询时按会话、按 `bucket_hour` 排序，跨小时的 `first_at - prev.last_at ≤ 300` 时累加。
实现上用一条 `LAG` 窗口查询聚合小时行（约 3k 行），而不是逐请求（5.5 万行）。

**Rationale**: 保留口径（010 的 5 分钟阈值）且把窗口函数的输入从 5.5 万降到 3k。

**Alternatives**: 在小时表里预计算跨小时贡献 → 依赖相邻小时是否已重建，顺序脆弱；被拒。

## R4 — 回退到逐行路径的条件

**Decision**: `status == "retry_success"`、任意具体状态（除 `None`/`failed`）、存在 `search` 时使用逐行实现；
其余走聚合。响应结构不变。

**Rationale**: 这些条件依赖子行存在性/自由文本，小时聚合无法等价表达。回退只影响速度。

**Alternatives**: 把 `status` 与 `retries` 也做成维度 → 组合爆炸且搜索仍无解；被拒。

## R5 — 事务与并发

**Decision**: 每次增量重建在一个 `BEGIN IMMEDIATE` 事务内完成（SQLite WAL）。读请求遇到忙等走
`busy_timeout=5000`，最多等 5s，不读到半成品。

**Rationale**: `DELETE + INSERT` 对单小时数据量很小，写锁时间毫秒级；避免查询读到"删了还没插"的空档。

**Alternatives**: 读写分离/影子表切换 → 复杂度高，收益小；被拒。

## R6 — 首次回填与自愈

**Decision**: 状态行不存在即视为"未建立"→ 全量重建（新库/旧库升级/表被清空都会走这条路）。
聚合表用 `CREATE TABLE IF NOT EXISTS` 在既有 schema 初始化处建，无需迁移脚本。

**Rationale**: 满足 FR-008/FR-011；损坏自愈只需 `DELETE FROM usage_rollup_state`。

## R7 — 等价性测试策略

**Decision**: 同一份混合数据（gateway + session 导入、失败行、attempt、未计价、跨小时会话）上，
分别调用"聚合路径"与"逐行路径"（测试内用 `_usage_report_raw`/`_session_report_raw` 或
`status/search` 回退），逐字段比较；再测增量刷新（追加一行后数字变化）、价格变更（费用变化）、
清空状态后的自愈。
