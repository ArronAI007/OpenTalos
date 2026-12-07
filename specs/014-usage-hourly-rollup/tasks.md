---
description: "Task list for 用量小时级聚合（rollup）"
---

# Tasks: 用量小时级聚合（rollup）

**Input**: `specs/014-usage-hourly-rollup/`
**Tests**: 必要（宪法 I）；先写等价性测试再实现。

## Phase 1: Foundational

- [x] T001 `packages/gateway/request_log.py`：新增 `usage_hourly`、`usage_session_hourly`、`usage_session_model_daily`、`usage_rollup_state`、`usage_meta`（`CREATE TABLE IF NOT EXISTS` + 索引）
- [x] T002 `packages/gateway/request_log.py`：`_bump_revision()` 在 `finish` / `import_session_usage` / `reprice_usage` 打版本号
- [x] T003 `packages/gateway/request_log.py`：`ensure_rollups()` / `_refresh_rollups()` / `_rebuild_scope()`（按小时增量、价格变更全量）

## Phase 2: User Story 1 - 大数据量下切换筛选即时（P1）

- [x] T004 [US1] `packages/gateway/request_log.py`：`usage_report()` 走聚合（无 search、status ∈ {None, failed}、时间范围按小时对齐）
- [x] T005 [US1] `packages/gateway/request_log.py`：`session_usage_report()` 走会话聚合（时间范围按天对齐）
- [x] T006 [US1] `scripts/bench_usage.py`：滚动前后对比（预热、对齐 30 天窗口、建表耗时）

## Phase 3: User Story 2 - 与逐行统计一致（P1）

- [x] T007 [P] [US2] `tests/gateway/test_usage_rollup.py`：报表聚合 vs 逐行（无筛选 + failed/agent/model/时间范围）逐字段比较
- [x] T008 [P] [US2] `tests/gateway/test_usage_rollup.py`：会话聚合 vs 逐行（session_rows/daily/hourly/active）
- [x] T009 [US2] `tests/gateway/test_usage_rollup.py`：跨小时活跃时长（09:58 + 10:01 → 180s）
- [x] T010 [US2] `tests/gateway/test_usage_rollup.py`：改价后费用与未计价数一致

## Phase 4: User Story 3 - 回退可选（P2）

- [x] T011 [US3] `packages/gateway/request_log.py`：search / retry_success / 具体状态 / 非对齐时间范围回退逐行
- [x] T012 [P] [US3] `tests/gateway/test_usage_rollup.py`：search 回退结果等于逐行

## Phase 5: User Story 4 - 自愈与增量（P3）

- [x] T013 [US4] `tests/gateway/test_usage_rollup.py`：新增一行后聚合追平（增量刷新）
- [x] T014 [US4] `tests/gateway/test_usage_rollup.py`：清空状态/聚合表后自动重建且结果一致

## Phase 6: Polish

- [x] T015 `specs/009-product-functional-reference/spec.md` §7.4：补聚合表名（文档校验通过）
- [x] T016 `specs/010-usage-metrics-contract/quickstart.md` §4.7：更新 rollup 后的实测数字与一次性建表耗时
- [x] T017 全量回归：pytest / vitest / eslint / `check_doc_mappings.py`
- [x] T018 `packages/gateway/request_log.py`：`usage_summary()` 接 rollup（totals/accounts/providers/clients），`contexts` 仍读明细
- [x] T019 [P] `tests/gateway/test_usage_rollup.py`：`usage_summary` 与逐行一致 + 新增行后追平
- [x] T020 `packages/gateway/request_log.py`：CSV 改为 SQL 端格式化 + 分批流式输出（`export_csv_chunks`），`export_csv` 保留阻塞封装
- [x] T021 `apps/api/model_control.py`：`/usage.csv` 改为 `StreamingResponse`，截断标记改用 `count_export_rows()`
- [x] T022 [P] `tests/gateway/test_usage_filters.py`：CSV 与 `csv` 模块在逗号/引号/换行/NULL 上完全一致
