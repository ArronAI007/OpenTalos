# Workflow: 多 Provider / 多模型与订阅账号

目标：在一个本地入口配置多个 Provider/API Key/订阅账号，设置默认 Chat/路由，并在本地查看用量与成本。

> 订阅账号池仅限自有合法账号并遵守各厂商条款，见 [../subscription-compliance.md](../subscription-compliance.md)。

## 步骤

1. 启动应用（桌面版或 `./scripts/start.sh`），打开 `/providers`。
2. 添加第一个 Provider：
   - 选择预设（如 OpenAI / Anthropic / DeepSeek / Qwen / OpenRouter / Ollama）；
   - 填写名称、API Key 与 Base URL（预设默认值可修改）；
   - 创建后点击发现模型（不支持发现的端点可手动添加 `model_id`，用途选 `chat`）。
3. 添加第二个 Provider/账号（或订阅登录入口 `/subscriptions`），重复上述步骤。
4. 打开 `/routing-groups` 或默认模型设置：
   - 设置默认 Chat 模型（仅 `purpose=chat` 的启用账号模型）；
   - 如需多候选/故障转移，创建路由组并添加多个模型目标（顺序/权重/轮换等模式）。
5. 打开 `/` 发起对话；在 `/usage` 与 `/gateway` 查看请求账本、Token、估算成本与失败记录。

## 预期结果

- 多 Provider/模型在 `/providers` 可见且可切换；
- 默认 Chat 或路由组生效，请求按配置转发；
- `/usage` 中出现按模型/账号聚合的请求数、Token 与成本；未定价模型显示 unpriced 而非假 0。

## 失败排查

- 模型发现失败：检查 Base URL/Key/网络；改用手动添加模型 ID；
- 请求 401/403/404：核对账号 Key、模型 ID 与路由目标；
- 未定价：在模型价格设置补充价格后重新查看用量；
- 订阅登录失效/条款风险：见 [../subscription-compliance.md](../subscription-compliance.md)，改用 API Key/自定义端点。
