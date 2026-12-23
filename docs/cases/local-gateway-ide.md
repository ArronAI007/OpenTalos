# 使用案例：把本地 Gateway 接入 IDE / 外部 Agent

## 背景 / 问题

很多 IDE、CLI Agent 和脚本只认 OpenAI 兼容端点。若分别填不同 Provider 的 Key/Base URL，会带来：

- 每个工具重复配置 Key 与模型名；
- 无法统一限流、路由或统计成本；
- 上游故障时没有统一故障转移/追溯入口。

## 方案

用 OpenTalos 的**本地 OpenAI 兼容 Gateway（默认 `:3421/v1`）**作为统一入口：外部客户端只需配置一个 Base URL/Key，由控制器统一管理模型、路由和用量账本。

## 操作步骤

1. 启动本地服务（桌面版或 `./scripts/start.sh`），确认 Gateway 健康：
   ```bash
   curl -s http://127.0.0.1:3421/healthz
   ```
2. 在 `/providers` 配置至少一个可用模型；在 `/routing-groups` 可选配置候选与故障转移。
3. 在 `/gateway` 查看网关状态；如启用访问控制，按页面提示创建/配置 Gateway Key/允许范围。
4. 在外部 IDE/Agent 中设置：
   - Base URL：`http://127.0.0.1:3421/v1`
   - API Key：按 `/gateway` 页面配置的值（或本地 loopback 允许时按提示）
   - Model：模型名或路由组名
5. 用 curl 验证（把 `<model-or-group>` 换成实际模型/组名）：
   ```bash
   curl -s http://127.0.0.1:3421/v1/models
   curl -s http://127.0.0.1:3421/v1/chat/completions \
     -H 'Content-Type: application/json' \
     -d '{"model":"<model-or-group>","messages":[{"role":"user","content":"ping"}],"stream":false}'
   ```
6. 打开 `/usage` 与 `/gateway` 查看请求记录、Token、成本与失败分类。

## 预期结果

- 外部客户端只需一个本地端点即可调用多个模型/路由组；
- 请求进入平台账本，成本/用量可追踪；
- 配置故障转移时，上游失败按策略切换候选，错误体可读。

## 安全提示

- Gateway 默认面向本机使用；如需暴露到局域网/远程，请先加认证、反向代理与 TLS，详见 [../privacy.md](../privacy.md)。
- 不要把 Gateway Key 或上游 API Key 提交到仓库/脚本；用环境变量或界面配置。

## 延伸阅读

- [../workflows/local-gateway.md](../workflows/local-gateway.md)
- [../quickstart.md](../quickstart.md)
