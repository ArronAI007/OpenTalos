# Subscription Account Pool — ToS / Compliance Assessment

**English summary:** Decision: **conditional**. Subscription account pooling is optional and only for accounts you are legally entitled to use, subject to each provider's terms. OpenTalos does not bypass authentication, rate limits, or paywalls. For public v1 messaging, API keys / custom OpenAI-compatible endpoints are the primary narrative; subscription login is a secondary advanced feature. Re-assess this record before any public promotion that highlights subscription pooling.

## 1. 评估范围

OpenTalos 订阅账号池/会话登录能力涉及的主流 Provider（代码 `packages/subscriptions/` 与 Provider/账号中心）：

- Claude（Anthropic）订阅/CLI 登录
- ChatGPT / Codex（OpenAI）device flow
- GitHub Copilot
- Google Gemini / Code Assist（PKCE）
- Grok（xAI）
- 其他通过凭据导入/自定义凭据接入的账号

## 2. 服务条款与风险摘要

| 风险点 | 说明 | 处理要求 |
|---|---|---|
| 自动化/共享使用限制 | 部分 Provider 条款限制将个人订阅凭据用于自动化、共享或转售场景 | 不将订阅登录作为云 MaaS/团队共享卖点；仅限用户自己合法拥有的账号在本机使用 |
| 登录流程合规 | OAuth/device flow 需使用官方公开流程，不绕过验证码/风控/付费墙 | 不实现绕过机制；登录失败如实报错 |
| 凭据本地保存 | 订阅 Cookie/Token 存在本机凭据目录 | 文档明确本地保存/权限边界与迁移备份注意事项 |
| 公开宣传表述 | 将订阅账号池作为主卖点可能引发条款争议与品牌风险 | 开源 v1 首屏以 API Key/自定义端点为主叙事；订阅账号池作为可选高级能力，并附 ToS 提示 |
| 凭据泄露与撤销 | 用户 Token 泄露或账号失效 | 提供登录失效可读错误与重新登录/删除能力；不在日志/错误中输出凭据 |

## 3. 评估结论

**Decision: `conditional`**

- 允许保留代码与文档中的订阅账号池能力（用户使用自有合法账号、遵守各厂商条款）；
- **公开 v1.0 宣传不将订阅登录作为主下载卖点**，README/README.en 以 API Key/自定义 OpenAI 兼容端点为主叙事，订阅能力作为可选高级功能并链接本记录；
- 若未来要加大订阅能力宣传或用于团队/共享场景，需重新评估并记录新结论；
- 若某 Provider 明确不允许该类使用，应移除该 Provider 的公开示例/宣传，必要时禁用对应适配；
- 不提供任何绕过条款、配额或付费限制的能力。

## 4. 公开叙事规则

1. README/官网首屏核心卖点是：本地优先控制台、多 Provider/自定义端点、本地 Gateway、多 Agent 会话、Skills/MCP、评估观测、隐私本地。
2. 提及订阅账号池时必须带“请遵守各厂商服务条款/仅限自有合法账号”的提示，并链接本文件。
3. 不在 Release 说明或营销文案中使用“绕过/破解/无限量”等表述。
4. 若结论修订为 `fail`，从 README/README.en 主卖点中移除订阅登录并改为 API Key/自定义端点叙事。

## 5. 复核要求

- 每次新增订阅 Provider 适配或在公开宣传中强化订阅功能前，更新本记录并确认负责人/日期；
- 记录变更随文档提交（`docs/` 为 tracked 文件）。
