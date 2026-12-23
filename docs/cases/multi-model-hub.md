# 使用案例：一个入口管理多家模型与订阅账号

## 背景 / 问题

同时使用 OpenAI、Anthropic、DeepSeek、Qwen、OpenRouter、Ollama 等多个 Provider，或者用订阅账号访问 Claude/ChatGPT 等，常见问题是：

- Key 分散在 IDE、终端、脚本和浏览器书签里；
- 无法统一看到各模型的用量、延迟和成本；
- 切换默认模型或配置路由需要改多处配置。

## 方案

用 OpenTalos 的 **Provider 与账号中心 + 本地路由 + 用量账本**：在 `/providers` 集中添加预设/自定义端点，在 `/routing-groups` 或默认模型中选择 Chat 模型，然后从首页或本地 Gateway 使用；所有请求进入本地账本。

> 订阅账号池仅用于你自己合法拥有的账号，须遵守各厂商条款，详见 [../subscription-compliance.md](../subscription-compliance.md)。

## 操作步骤

1. 启动 OpenTalos（桌面版或 `./scripts/start.sh`），打开 `/providers`。
2. 添加至少两个 Provider（例如 DeepSeek 与 OpenAI）：
   - 选择预设 → 填账号名称、API Key、Base URL → 创建；
   - 点击发现模型，或手动添加 `model_id`（`purpose=chat`）。
3. 打开 `/routing-groups`（可选）：创建一个路由组，加入多个模型目标并配置顺序/权重/故障转移。
4. 在首页（或默认模型设置）选择默认 Chat 模型/路由组，发起一次对话。
5. 打开 `/usage` 与 `/gateway` 查看按模型/账号聚合的请求数、Token、成本与失败记录；未定价模型会显示 `unpriced`。
6. 如需对比模型质量：打开 `/eval?scope=llm` 选择 benchmark 运行，查看正确率/延迟/Token 对比。

## 预期结果

- 多个 Provider/模型在同一控制面可见并可切换；
- 对话请求按默认模型/路由组转发，失败候选按配置故障转移；
- `/usage` 能按模型/账号/时间对账，无需依赖外部托管服务；
- 数据、Key 与用量记录留在本机。

## 延伸阅读

- [../workflows/multi-provider.md](../workflows/multi-provider.md)
- [../privacy.md](../privacy.md)
- [../quickstart.md](../quickstart.md)
