# 扩展 OpenTalos：Provider 预设 / Skill / MCP 示例

目标：让贡献者在本地用可重复的校验命令新增 Provider 预设、Skill 或 MCP 示例，无需修改核心运行时或引入新插件框架。

## 1. Provider 预设（`provider_preset`）

- 路径：`packages/model_platform/presets.py`（内置 Provider 预设单一来源，含 OpenAI/Anthropic/DeepSeek/Qwen/OpenRouter/Ollama/自定义/mock 等）。
- 添加/修改步骤：
  1. 在 `packages/model_platform/presets.py` 的 `_PRESETS` 中增加/修正 `ProviderPreset`（`id`、`label`、`backend`、`default_base_url`、`api_key_label`、`supports_model_discovery`、`category`）。
  2. 不提交真实 Key；示例只保留公开 Base URL 与标签。
  3. 如需要，前端 `apps/web/lib/model-control-api.ts` 的 `ProviderPreset` 类型已覆盖字段，无需新增类型（如新增枚举值需同步后端校验）。
- 校验命令：
  ```bash
  .venv/bin/pytest tests/model_platform -q
  cd apps/web && npx vitest run lib/model-control-api.test.ts
  ```
- 验证：启动 `./scripts/start.sh` 或桌面版，在 `/providers` 中能看到新预设并按默认 Base URL 创建账号。

## 2. Skill（`skill`）

- 路径：`skills/<skill-name>/SKILL.md`（以及同目录脚本，示例参考 `skills/date/`、`skills/csv-to-json/`）。
- 添加步骤：
  1. 创建 `skills/<name>/SKILL.md`，YAML frontmatter 包含 `name`、`description` 等字段，正文写清触发条件、步骤与示例。
  2. 如果附带脚本，放在同一目录并在 `SKILL.md` 中给出可执行命令；脚本依赖用现有 Python/Node 环境，不依赖未声明工具。
  3. 在 `/skills` 添加/刷新后在对话中验证可用。
- 校验命令：
  ```bash
  .venv/bin/pytest tests/skill -q
  ```
- 说明：仅“添加到我的 Skills”的技能会被广告给 Agent；不要在脚本中写入密钥或外部未说明副作用。

## 3. MCP 示例（`mcp`）

- 路径：`packages/mcp/` 是客户端实现，连接示例/文档可放在 `docs/workflows/` 或 Issue 模板示例；不改动协议实现时无需新增依赖。
- 添加步骤：
  1. 准备一个可本地运行的 MCP server（stdio 或 HTTP），并在 `/mcp` 页面添加（配置 name/command/args/env 或 URL）。
  2. 若提供示例仓库/配置，请在文档中写明前置依赖、启动命令、工具列表与脱敏后的配置示例。
  3. 确认连接探测与工具刷新成功，再在 `packages/mcp` 相关测试覆盖变更（如改动连接实现）。
- 校验命令：
  ```bash
  .venv/bin/pytest tests/mcp -q
  ```

## 提交要求

- 按 [CONTRIBUTING.md](../CONTRIBUTING.md) 运行本地校验并填写 PR 模板；
- 新增示例需包含：类型（Provider/Skill/MCP）、路径、校验命令、预期结果；
- 不提交 API Key/Token/私钥、不绕过各厂商认证；订阅相关能力遵循 [subscription-compliance.md](subscription-compliance.md)。
