# Implementation Plan: 会话与用量界面一致性修复

**Branch**: `011-ui-consistency-fixes` | **Date**: 2026-12-07 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/011-ui-consistency-fixes/spec.md`

## Summary

修四处用户可见的不一致：会话列表 Token 恒为 0、DSH/WorkBuddy 会话复制出 Pi 的继续命令、
请求明细表两个模型列渲染同一字段、外观设置只有在访问设置页后才生效。

技术路径：只做"接线"与"去重"，不引入新数据源——

1. `/api/local-sessions` 在 API 层把账本（`source='session'`）的会话 Token 合并进列表响应；
2. 继续命令收敛为一份纯函数映射，未知来源返回"不支持"而不是猜命令；
3. 请求明细删除无独立数据源的"发送模型"列；
4. 外观应用从设置页抽成共享模块，由应用外壳在启动时用本地缓存 + 服务端设置应用。

## Technical Context

**Language/Version**: Python 3.12（API）、TypeScript 5 + React 19（Web）

**Primary Dependencies**: FastAPI、SQLite（`gateway_requests` 账本）、Next.js 16、Vitest 5 + Testing Library

**Storage**: 无 schema 变更。读取 `<data>/chat.db` 的 `gateway_requests`；新增浏览器 localStorage 键
`opentalos.appearance.v1`（外观缓存，纯前端）

**Testing**: `.venv/bin/pytest`（`tests/apps/api/test_local_session_routes.py` 等）；
`apps/web` 的 `pnpm test`（纯函数 + 组件）、`pnpm lint`

**Target Platform**: 本地 Web（127.0.0.1:3010）+ pywebview 桌面壳

**Performance Goals**: 会话列表 P95 < 500ms（沿用 009 §11.3）；外观应用 ≤ 200ms（SC-005）；不新增全量解析

**Constraints**: 不新增运行时依赖；不新增会话日志解析规则；Token 口径必须与 010 一致（输入 + 输出）；
桌面与浏览器共用同一套继续命令映射

**Scale/Scope**: 单机数千会话、5 万条账本；改动 1 个 API 路由文件、1 个服务类、4 个前端文件 + 2 个新工具模块

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| 门禁 | 满足方式 | 结果 |
|---|---|---|
| I. TDD | 每个 FR 先写失败测试：API 层 `tests/apps/api/test_local_sessions_usage.py`、纯函数 `apps/web/lib/session-resume.test.ts`、`apps/web/lib/appearance.test.ts`、组件 `SessionsPanel.test.tsx` | PASS |
| II. 规范 | Web 改动跑 `pnpm lint`；Python 沿用既有模块分层 | PASS |
| III. 输入校验 | 新查询参数无新增暴露面；localStorage 解析做 schema 校验（非法缓存回退默认） | PASS |
| IV. 可读性 / YAGNI | 只抽两个纯函数模块；不引入全局状态库，不做外观插件化 | PASS |
| V. 接口文档 | `contracts/local-sessions-api.md` 记录新增字段；`contracts/appearance-cache.md` 记录本地缓存格式 | PASS |

无违规项，`Complexity Tracking` 留空。

## Project Structure

### Documentation (this feature)

```text
specs/011-ui-consistency-fixes/
├── plan.md
├── spec.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── local-sessions-api.md
│   └── appearance-cache.md
└── tasks.md            # /speckit.tasks 生成
```

### Source Code (repository root)

```text
apps/api/
├── local_session_routes.py      # 合并账本 Token 到列表响应
└── model_control.py             # 提供按 (client_name, session_id) 聚合的用量查询

packages/gateway/
└── request_log.py               # 新增 session_tokens_by_session()（只读聚合，复用 token 口径）

packages/agent_platform/
└── sessions.py                  # list_sessions_fast 返回 tokens=null + tokens_missing

apps/web/
├── lib/session-resume.ts        # 新：来源 → 继续命令（含 unsupported 原因）
├── lib/appearance.ts            # 新：外观应用 + 本地缓存（含校验）
├── lib/local-sessions-api.ts    # 复用 session-resume，删掉本文件内的重复映射
├── components/shell/AppShell.tsx        # 启动时应用外观
├── components/usage/SessionsPanel.tsx   # 复用 session-resume，去掉 pi 兜底
├── components/conversations/LocalSessionDetailDialog.tsx  # 复用同一映射
├── app/conversations/page.tsx            # 列表展示 Token / 未知
├── app/usage/page.tsx                    # 删除重复模型列
└── app/settings/page.tsx                 # 复用 appearance 模块

tests/
├── apps/api/test_local_sessions_usage.py
└── gateway/test_request_log.py  # 会话 Token 聚合断言（可加到既有文件）
```

**Structure Decision**: 账本聚合留在 `packages/gateway/request_log.py`（唯一数据源），
会话文件读取留在 `packages/agent_platform/sessions.py`，两者在 `apps/api` 边界合并。
前端把"继续命令"和"外观应用"各收敛到一个纯函数模块，供多处复用。

## Phase 0 摘要

见 [research.md](./research.md)：R1 Token 合并位置、R2 来源→账本 client_name 映射、R3 继续命令映射与
未知来源策略、R4 明细列取舍、R5 外观启动策略、R6 缓存与失败降级、R7 测试策略。

## Phase 1 摘要

- 数据模型：[data-model.md](./data-model.md)（无表变更；响应字段与本地缓存结构）
- 契约：[contracts/local-sessions-api.md](./contracts/local-sessions-api.md)、
  [contracts/appearance-cache.md](./contracts/appearance-cache.md)
- 验证：[quickstart.md](./quickstart.md)

## Post-Design Constitution Check

| 门禁 | 设计后复核 | 结果 |
|---|---|---|
| I. TDD | 每个 R 决策都有对应失败测试路径 | PASS |
| II. 规范 | 新增 2 个前端模块，无 lint 例外 | PASS |
| III. 校验 | 缓存解析校验 + 非法回退 | PASS |
| IV. 可读性 | 两个模块各 <80 行；不做状态库 | PASS |
| V. 文档 | 两份契约覆盖新增字段与缓存格式 | PASS |
