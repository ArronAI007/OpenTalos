# Implementation Plan: 用量指标契约与回归防护

**Branch**: `010-usage-metrics-contract` | **Date**: 2026-12-07 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/010-usage-metrics-contract/spec.md`
（口径契约 + 审计确认的六项口径缺陷修复：D1/D2/D3/D5/D6/D7，规划期又发现 D15/D16，见 research.md）

## Summary

把用量模块分散在网关账本、API 聚合、前端展示三层的 Token / 缓存 / 费用 / 活跃 / 筛选 / 导出口径，收敛为
**一份可测试的契约**，并修复审计中确认的六项口径缺陷：

1. 53 周热力图忽略筛选、日期键按 UTC 生成（D1/D2）。
2. 会话页「含缓存」漏 `cache_write_tokens`（D3）。
3. 未计价模型显示为 `USD 0.0000`、删价后旧费用不清零（D5/D6）。
4. 会话元数据缓存不区分数据目录，真实用户数据串入任意实例（D7）。
5. 概览「总请求 / Gateway Token」与 CSV 行集合不符合根请求与合计口径（D15/D16，规划期发现）。

技术路径：**在数据访问层建立唯一的过滤/合计构建器**，让列表、汇总、图表、热力图与 CSV 共用同一组 WHERE
条件与同一套 token 合计表达式；前端增加共享的时间范围与日期键工具；费用重算支持"回到未计价"；元数据缓存
按数据目录隔离。不新增依赖、不改表结构（全部为派生值），API 变更为向后兼容的增量字段。

## Technical Context

**Language/Version**: Python 3.12（后端 / 网关 / 桌面壳）、TypeScript 5 + React 19（Web）

**Primary Dependencies**: FastAPI 0.115、SQLite（WAL）、Pydantic 2.9、Next.js 16、Tailwind 4、pytest 8 +
pytest-asyncio、Vitest 5 + Testing Library、pywebview（桌面导出）

**Storage**: `<data>/chat.db`（`gateway_requests` 账本、`control_*` 设置/价格、`quota_snapshots`），
`<data>/cache/session-metadata.json`（本次改为数据目录内），外部会话日志只读（`~/.codex`、`~/.claude`、
`~/.pi`、`~/.dsh`、`~/.workbuddy`）

**Testing**: `.venv/bin/pytest`（后端/网关/API，含 `tests/gateway/test_request_log.py`、
`tests/apps/api/test_model_control_routes.py`）；`apps/web` 下 `pnpm test`（Vitest）、`pnpm lint`（ESLint 9）

**Target Platform**: macOS / Windows / Linux 本地优先桌面应用 + 本地 Web（127.0.0.1:3010），API 8400，
Gateway 3421；单机单用户

**Project Type**: 桌面应用 + 本地 Web + Python 服务（多包 monorepo）

**Performance Goals**: 5 万条账本下请求明细 p95 < 200ms；报表聚合 p95 < 1s；会话列表从元数据缓存返回
< 500ms；筛选切换后 1s 内看到更新（SC-004）

**Constraints**: 不新增运行时依赖；不改现有表结构与列语义（`cost_usd` 允许置 NULL 表示未计价）；API 仅做
向后兼容的增量字段；提示词正文不落盘（FR-023）；桌面导出继续走 `pywebview.api.save_usage_csv`

**Scale/Scope**: 5 万条 `gateway_requests`、数千会话、53 周热力图；改动面 1 个账本模块、1 个会话元数据模块、
1 个 API 路由文件、4 个前端文件（page.tsx / SessionsPanel / ContextPanel / model-control-api.ts）+ 1 个新共享工具

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| 门禁 | 本计划如何满足 | 结果 |
|---|---|---|
| I. TDD（不可协商） | 每个口径缺陷先写失败测试：账本层 `tests/gateway/test_request_log.py`、API 层 `tests/apps/api/test_model_control_routes.py`、会话缓存 `tests/agent_platform/test_local_sessions.py`、前端 `apps/web/lib/*.test.ts`；红→绿→重构 | PASS（计划即按此顺序排任务） |
| II. 代码规范（ESLint / 统一风格） | Web 改动跑 `pnpm lint`；Python 沿用现有风格与既有模块分层，不引入新包 | PASS |
| III. 输入必须校验 | 新增 `day_start` 读取沿用 `AppSettingsStore` 校验；查询参数继续走 FastAPI 类型校验；CSV 参数白名单不变 | PASS |
| IV. 可读性优先 / YAGNI | 只抽出一个 `FilterSpec` + 一个 `token_total()` 工具，不做通用查询框架；不新增抽象层与配置项 | PASS |
| V. 接口文档完整性 | `contracts/usage-api.md` 更新受影响的 6 个端点；docstring 说明新增字段与"未计价"语义；同步 009 文档漂移（D13 留待独立 spec，本次只更新本 spec 涉及的 §5.1.3/§5.1.4/§10.3） | PASS |

无违规项，`Complexity Tracking` 留空。

## Project Structure

### Documentation (this feature)

```text
specs/010-usage-metrics-contract/
├── plan.md                 # 本文件
├── spec.md                 # 需求（含 Clarifications）
├── audit-implementation-vs-reference.md
├── research.md             # Phase 0
├── data-model.md           # Phase 1
├── quickstart.md           # Phase 1
├── contracts/
│   ├── usage-api.md        # 6 个用量端点 + CSV
│   └── session-metadata-cache.md
└── tasks.md                # Phase 2（/speckit.tasks 生成）
```

### Source Code (repository root)

```text
packages/gateway/
├── request_log.py          # 唯一账本访问层：FilterSpec、token_total、heatmap 过滤、reprice 清零、CSV 根请求
└── ...

packages/model_platform/
├── pricing.py              # 已存在：estimate_cost（无价格返回 0，需区分"未计价"）
└── app_settings.py         # day_start 读取（已有）

packages/agent_platform/
├── session_metadata.py     # 缓存路径参数化 + home 校验（D7）
└── sessions.py             # list_sessions_fast 使用同一缓存契约

apps/api/
├── model_control.py        # /usage、/usage/report、/usage/requests、/usage/sessions、/usage/context、/usage.csv
└── main.py                 # 后台扫描传入数据目录内的 cache_path

apps/web/
├── lib/usage-range.ts      # 新增：day_start 时间范围 + 本地日期键（纯函数，含单测）
├── lib/model-control-api.ts # 会话响应新增 cache_write_tokens / 未计价字段类型
├── app/usage/page.tsx      # 热力图改用本地键；未计价列；文案
└── components/usage/SessionsPanel.tsx # 含缓存口径四元组 + 趋势同步

tests/
├── gateway/test_request_log.py
├── apps/api/test_model_control_routes.py
├── agent_platform/test_local_sessions.py
└── conftest.py
```

**Structure Decision**: 沿用现有 monorepo 分层（`packages/*` 业务能力、`apps/api` HTTP 边界、
`apps/web` 展示）。所有口径计算下沉到 `packages/gateway/request_log.py` 一处，API 只做参数透传与响应组装，
前端只做展示与本地日期/日界线换算，避免出现第二个"真相源"。

## Phase 0 摘要

详见 [research.md](./research.md)：R1 统一过滤构建器、R2 根请求口径、R3 单一 token 合计、R4 会话聚合补齐
cache_write、R5 未计价可逆、R6 日界线、R7 CSV 行集合、R8 缓存隔离、R9 本地日期键、R10 拒绝请求口径。

## Phase 1 摘要

- 数据模型：[data-model.md](./data-model.md)（无表结构变更；新增派生字段与状态语义）
- 接口契约：[contracts/usage-api.md](./contracts/usage-api.md)、
  [contracts/session-metadata-cache.md](./contracts/session-metadata-cache.md)
- 验证指南：[quickstart.md](./quickstart.md)

## Post-Design Constitution Check

| 门禁 | 设计后复核 | 结果 |
|---|---|---|
| I. TDD | 每个 R 决策都对应一个可先写的断言（固定样例 100/50/1000/20 → 1170） | PASS |
| II. 规范 | 仅新增 1 个前端纯函数模块 + 1 组后端私有类型；无 lint 例外 | PASS |
| III. 校验 | `day_start` 0–23 已有校验；`get_session` 等未改输入面 | PASS |
| IV. 可读性 | `FilterSpec` 只有 6 个字段与 1 个 `where()`；`token_total()` 3 行 | PASS |
| V. 文档 | 契约文件覆盖新增字段、错误码与空状态语义 | PASS |
