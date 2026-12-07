# Implementation Plan: 用量小时级聚合（rollup）

**Branch**: `014-usage-hourly-rollup` | **Date**: 2026-12-07 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/014-usage-hourly-rollup/spec.md`

## Summary

在 `chat.db` 里增加两张按小时分桶的聚合表（全量 + 会话级），由账本增量重建；报表与会话查询改为读聚合，
无法表达的条件（全文搜索、"重试后成功"、具体状态）回退到现有逐行查询。对外响应字段完全不变。

预估：5.5 万行密集数据下报表与会话聚合从 1.1–1.5s 降到 <150ms（聚合表约 4k / 3k 行）。

## Technical Context

**Language/Version**: Python 3.12（账本层 `packages/gateway/request_log.py`）

**Storage**: SQLite `chat.db`，新增 `usage_hourly`、`usage_session_hourly`、`usage_rollup_state`（`CREATE TABLE IF NOT EXISTS`，无迁移脚本）

**Testing**: pytest（`tests/gateway/test_usage_rollup.py`、复用现有 010 口径测试）；`scripts/bench_usage.py` 做前后对比

**Performance Goals**: 报表 p95 < 1000ms、会话 p95 < 1000ms（5.5 万行）；聚合查询目标 <150ms

**Constraints**: 不改对外 API/页面/CSV；不引入外部缓存；重建不得在请求路径做全量扫描（首次回填除外）；
写路径（finish/import/reprice）不增加超过 ~5ms

**Scale/Scope**: 5.5 万行账本、数千会话、最长 53 周热力图

## Constitution Check

| 门禁 | 满足方式 | 结果 |
|---|---|---|
| I. TDD | 先写"聚合 == 逐行"的等价测试与刷新测试，再实现 | PASS |
| II. 规范 | 沿用账本模块风格；无新依赖 | PASS |
| III. 输入校验 | 无新增外部输入；内部状态表字段有约束 | PASS |
| IV. 可读性 / YAGNI | 只做两张表 + 一个刷新函数，不做通用物化视图框架 | PASS |
| V. 接口文档 | 契约不变；`contracts/rollup-tables.md` 记录表结构与刷新语义 | PASS |

无违规项。

## Project Structure

```text
specs/014-usage-hourly-rollup/
├── plan.md
├── spec.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/rollup-tables.md
└── tasks.md

packages/gateway/request_log.py      # 表结构、刷新、报表/会话查询切换
tests/gateway/test_usage_rollup.py   # 等价性、增量刷新、损坏恢复、价格重算
scripts/bench_usage.py               # 追加 rollup 前后对比输出
```

**Structure Decision**: 聚合逻辑全部放在账本模块内（同一 SQLite 连接契约），API 层零改动。

## Phase 0 摘要

见 [research.md](./research.md)：R1 表结构、R2 增量刷新、R3 会话活跃跨小时、R4 回退条件、R5 事务与并发、
R6 首次回填。

## Phase 1 摘要

- 数据模型：[data-model.md](./data-model.md)
- 契约：[contracts/rollup-tables.md](./contracts/rollup-tables.md)
- 验证：[quickstart.md](./quickstart.md)
