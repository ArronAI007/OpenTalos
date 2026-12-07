# Implementation Plan: 设置项清理与生效保证

**Branch**: `012-settings-hygiene` | **Date**: 2026-12-07 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/012-settings-hygiene/spec.md`

## Summary

把"设置"从一份从上游产品继承来的配置集合，收敛为**每个键都有人写、有人读**的最小集合：

1. 删除 37 个死键（无控件、无消费方）；
2. `allowance_display` 补上消费点（额度卡片显示已用/剩余）；
3. `colorblind` 二选一（补控件或删除样式与读取）；
4. 导入/导出/恢复默认围绕"现存键集合"工作，未知键忽略。

不改存储结构（配置仍是 `control_settings` 里的一段 JSON），不引入迁移脚本。

## Technical Context

**Language/Version**: Python 3.12 + TypeScript 5

**Primary Dependencies**: `model_platform.app_settings`（默认值 / 校验 / 白名单）、
`apps/api/settings_routes.py`（导入导出）、Next.js 设置页

**Storage**: `control_settings.app_settings`（JSON），无 schema 变更

**Testing**: pytest（`tests/model_platform/test_control_plane.py`、设置路由测试、新增
`tests/model_platform/test_app_settings.py`）；vitest（设置页/额度卡片）

**Target Platform**: 本地 Web + 桌面壳（同一份设置）

**Performance Goals**: 设置读取 < 50ms；导入 1MB JSON < 200ms（现有量级，不做额外优化）

**Constraints**: 不新增依赖；不删除仍被桌面壳或托盘使用的键（先逐个确认消费方）；导入对未知键必须宽容

**Scale/Scope**: 62 键 → 21 键（删除 41）；改动 1 个默认值模块、1 个校验规则、1 个 API、2 个前端组件、1 段文档

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| 门禁 | 满足方式 | 结果 |
|---|---|---|
| I. TDD | 先写失败测试：键集合快照、导入忽略未知键、导出不含死键、`allowance_display` 渲染 | PASS |
| II. 规范 | Web 跑 lint；Python 沿用既有风格 | PASS |
| III. 输入校验 | 导入逐键校验类型/范围；未知键忽略；非法值整体拒绝 | PASS |
| IV. 可读性 / YAGNI | 只维护一张 `SETTINGS_SPEC` 表（键 → 类型 → 默认值），不引入配置框架 | PASS |
| V. 接口文档 | `contracts/settings-api.md` 记录现存键集合与导入导出语义；009 §6 同步 | PASS |

无违规项。

## Project Structure

```text
specs/012-settings-hygiene/
├── plan.md
├── spec.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/settings-api.md
└── tasks.md            # /speckit.tasks

packages/model_platform/app_settings.py   # 默认值/校验/白名单收敛
apps/api/settings_routes.py               # 导入：忽略未知键；导出：只出现存键
apps/web/app/settings/page.tsx            # 删除死键类型与控件；补 colorblind 开关
apps/web/app/usage/page.tsx               # 额度卡片消费 allowance_display
apps/web/lib/settings-api.ts              # 类型收敛
apps/web/lib/allowance.ts                 # 新：额度展示纯函数（used/left/无上限回退）
specs/009-product-functional-reference/spec.md  # §6 清单同步
```

**Structure Decision**: 单表驱动——`app_settings.py` 里一张 `SETTINGS_SPEC`（键、类型、默认值、是否布尔/枚举）
同时服务默认值、校验与导出白名单；避免"默认值列表 + 校验分支 + 前端类型"三处各写一遍。

## Phase 0 摘要

见 [research.md](./research.md)：R1 死键判定与删除、R2 单表化、R3 allowance_display 消费点、R4 colorblind
取舍、R5 导入兼容、R6 文档同步。

## Phase 1 摘要

- 数据模型：[data-model.md](./data-model.md)（键注册表 + 导入导出语义）
- 契约：[contracts/settings-api.md](./contracts/settings-api.md)
- 验证：[quickstart.md](./quickstart.md)

## Post-Design Constitution Check

| 门禁 | 复核 | 结果 |
|---|---|---|
| I. TDD | 键集合快照测试会精确锁定 21 个键，删除/复活都会失败 | PASS |
| II. 规范 | 无 lint 例外 | PASS |
| III. 校验 | `SETTINGS_SPEC` 是唯一校验源 | PASS |
| IV. 可读性 | 一张表 + 一个 `normalize()`，无框架 | PASS |
| V. 文档 | 契约 + 009 §6 同步任务清单化 | PASS |
