# Contributing to OpenTalos

**English summary:** Thanks for helping! Run `pnpm -C apps/web install --frozen-lockfile`, `cd apps/web && npx tsc --noEmit && npx eslint app lib components && npx vitest run`, and `uv run pytest tests -q` (or `.venv/bin/pytest tests -q`) before opening a PR. Use Conventional Commits (`feat:`, `fix:`, `docs:`, `chore:` ...). See `docs/extensions.md` for adding Provider presets, Skills, or MCP examples. Report issues via `.github/ISSUE_TEMPLATE/` and keep PRs focused.

## 开发环境

```bash
# Python（≥3.12 + uv）
uv sync

# Web（Node.js ≥20.9 + pnpm）
pnpm -C apps/web install --frozen-lockfile
```

## 本地校验命令

```bash
# Web 类型检查 / ESLint / Vitest
cd apps/web && npx tsc --noEmit && npx eslint app lib components && npx vitest run

# Python 测试（不要导出 PYTHONPATH=packages，避免遮蔽 PyPI 的 mcp 包）
cd ../.. && .venv/bin/pytest tests -q

# README 本地链接检查
python3 scripts/check_readme_links.py --readme README.md --offline
python3 scripts/check_readme_links.py --readme README.en.md --offline
```

提交前请跑通受影响范围的测试与校验；涉及前端交互的改动请补充 Vitest + Testing Library 测试。

## 提交与 PR 规范

- Commit message 使用 Conventional Commits：`feat: ...`、`fix: ...`、`docs: ...`、`test: ...`、`chore: ...`。
- 一个 PR 聚焦单一逻辑变更；不要混入无关重构。
- PR 请填写 `.github/PULL_REQUEST_TEMPLATE.md`，写明变更摘要、本地校验命令与结果、文档影响。
- 不提交硬编码密钥、API Key、订阅 Token 或私钥；敏感信息通过环境变量或本机配置管理。
- 企业级 MaaS 扩张（租户/计费/新模型 API 等）默认不在开源 v1 范围；如涉及请先开 Issue 讨论并对照 `docs/team-edition.md`。

## 参与方向

- **Provider 预设**：在现有 Provider 预设机制中新增/修正配置，参考 `packages/model_platform/presets.py` 与 `docs/extensions.md`。
- **Skill / MCP 示例**：在 `skills/` 或 `docs/extensions.md` 提供可复制的示例与校验命令，不新增独立插件运行时。
- **文档与翻译**：修正 Quickstart/隐私说明/使用案例；Quickstart 与贡献指南顶部保持 English summary/关键命令。
- **平台适配与 Bug 修复**：macOS/Windows/Linux 桌面与 Web 控制台问题；修复 bug 请先写复现测试。
- **评估与观测**：补充可复现的模型对比/评估用例与说明。

扩展贡献的详细步骤、示例路径与本地校验方法见 [`docs/extensions.md`](docs/extensions.md)。

## Issue 与社区

- Bug 报告请使用 `.github/ISSUE_TEMPLATE/bug_report.yml`，附复现步骤、环境与脱敏后的日志。
- 功能建议请使用 `.github/ISSUE_TEMPLATE/feature_request.yml`，说明使用场景与预期行为。
- 使用问题请使用 `.github/ISSUE_TEMPLATE/usage_help.yml`；也欢迎在 Discussions/社区群组交流工作流与配置。
- 响应目标：社区 Issue 首次响应中位 ≤48 小时（个人维护，模板与自动标签会帮助加速）。

## 许可与行为

- 提交代码即表示同意以仓库 [`LICENSE`](LICENSE)（Apache License 2.0）发布。
- 请遵守 [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md)；保持尊重、建设性的讨论，不发布他人隐私、凭据或未脱敏日志。
- 发现安全漏洞请按 [`SECURITY.md`](SECURITY.md) 私下报告，不要创建公开 Issue。
- PR 会由 `.github/workflows/ci.yml` 自动执行 Web 类型检查/lint/测试、Python 测试、README 链接检查与 Compose 配置校验。
