# Implementation Plan: 需求基线文档与实现对齐

**Branch**: `013-reference-doc-alignment` | **Date**: 2026-12-07 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/013-reference-doc-alignment/spec.md`

## Summary

修正 009 基线中 4 处"文档 ↔ 实现"漂移，并新增一个**静态校验脚本**防止复发：

1. Provider 导入路径 → `/api/model-control/import/apply`；
2. 安全与共享 API → `/api/m7/sharing/keys`、`/api/m7/tools/search-keys/*`；
3. 插件 API → `/api/m7/plugins`；
4. 表 `plugins` → `plugin_records`。

校验脚本解析 009 §10.1 的 API 列与 §7.4 的表清单，对照 `apps/api` 路由装饰器与
`CREATE TABLE IF NOT EXISTS` 声明，逐条报告不一致并返回非 0 退出码。纯静态、无网络、无依赖。

## Technical Context

**Language/Version**: Python 3.12

**Primary Dependencies**: 仅标准库（`re`、`pathlib`、`argparse`、`json`）；pytest 用于自身测试

**Storage**: N/A（静态扫描源码与 Markdown；不连接数据库）

**Testing**: `tests/test_check_doc_mappings.py`（正例文档通过、反例文档逐条报错、退出码正确）

**Target Platform**: 开发机 / CI（Linux、macOS 均可）

**Performance Goals**: 校验 < 10s（SC-005），实际应在 < 1s（纯文本扫描）

**Constraints**: 不新增依赖；不启动服务；不改 API 前缀；不为旧路径加兼容别名；脚本自身可单独运行

**Scale/Scope**: 009 §10.1 共 19 行表格、§7.4 共 40 张表；被校验的 API 路径 32 条（`apps/api` 全部路由约 160 条）

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| 门禁 | 满足方式 | 结果 |
|---|---|---|
| I. TDD | 先写 `tests/test_check_doc_mappings.py` 的失败用例（错误文档必须报错），再实现脚本 | PASS |
| II. 规范 | Python 标准库、沿用仓库脚本风格（参考 `scripts/check_readme_links.py`） | PASS |
| III. 输入校验 | 脚本对缺失文件/空章节/编码异常给出明确错误信息与非 0 退出码 | PASS |
| IV. 可读性 / YAGNI | 单文件脚本 + 两个解析函数；不引入 Markdown 解析库、不做 AST | PASS |
| V. 接口文档 | 本特性本身就是文档修正；契约记录"文档映射条目"的格式约束 | PASS |

无违规项。

## Project Structure

```text
specs/013-reference-doc-alignment/
├── plan.md
├── spec.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/doc-mapping.md
└── tasks.md            # /speckit.tasks

scripts/
└── check_doc_mappings.py      # 新：静态校验（可独立运行，也可被测试调用）

tests/
└── test_check_doc_mappings.py # 新：脚本自身测试

specs/009-product-functional-reference/spec.md   # §7.4 表名、§10.1 API 列
```

**Structure Decision**: 校验逻辑放 `scripts/`（与 `check_readme_links.py`、`check_core_boundary.py` 同层），
测试直接 import 脚本内的纯函数，避免 subprocess 依赖。

## Phase 0 摘要

见 [research.md](./research.md)：R1 路由提取方式、R2 通配匹配规则、R3 表名提取、R4 退出码与输出格式、
R5 与 009 文档的耦合边界、R6 CI 接入方式。

## Phase 1 摘要

- 文档条目模型：[data-model.md](./data-model.md)
- 契约：[contracts/doc-mapping.md](./contracts/doc-mapping.md)
- 验证：[quickstart.md](./quickstart.md)

## Post-Design Constitution Check

| 门禁 | 复核 | 结果 |
|---|---|---|
| I. TDD | 脚本测试覆盖"错误文档 → 非 0 + 行号" | PASS |
| II. 规范 | 无新依赖 | PASS |
| III. 校验 | 输入缺失/格式异常显式报错 | PASS |
| IV. 可读性 | 两个解析函数 + 一个 `main()`，<200 行 | PASS |
| V. 文档 | 契约固定"映射条目"格式，改格式会失败 | PASS |
