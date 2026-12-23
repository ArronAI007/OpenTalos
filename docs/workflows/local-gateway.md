# Workflow: 本地 OpenAI 兼容 Gateway 接入外部客户端

目标：用本地 Gateway 统一对外提供 OpenAI 兼容端点，让 IDE/外部 Agent 复用平台的账号、路由与用量统计。

## 步骤

1. 启动本地服务（桌面版或 `./scripts/start.sh`），确认 Gateway 健康：
   ```bash
   curl -s http://127.0.0.1:3421/healthz
   ```
2. 打开 `/gateway` 页面，确认网关状态并配置允许的模型/路由组/客户端（如使用 Gateway Key/访问控制，按页面提示创建）。
3. 在 `/providers` 配置至少一个可用模型并设置默认 Chat 或路由组。
4. 在外部客户端（如 IDE / Agent / curl）配置：
   - Base URL：`http://127.0.0.1:3421/v1`
   - API Key：按 `/gateway` 页面配置的 Key（或本地 loopback 允许时按页面提示）
   - Model：平台模型名或路由组名
5. 发起请求并检查：
   ```bash
   curl -s http://127.0.0.1:3421/v1/models
   curl -s http://127.0.0.1:3421/v1/chat/completions \
     -H 'Content-Type: application/json' \
     -d '{"model":"<model-or-group>","messages":[{"role":"user","content":"hello"}],"stream":false}'
   ```
6. 打开 `/usage` 与 `/gateway` 查看该请求的用量/成本与失败记录。

## 预期结果

- `/v1/models` 返回平台可用模型；
- `/v1/chat/completions`（及支持的协议端点）按默认模型/路由组转发并计入账本；
- 候选失败/重试/故障转移按路由配置执行，错误体可读。

## 失败排查

- 连接失败：确认 Gateway 进程在 3421 端口、防火墙/代理未拦截；
- 401/403：核对 API Key 权限与 `/gateway` 配置；
- 404 模型不存在：检查模型是否已登记/启用或路由组名是否正确；
- 上游错误：在 `/gateway` 请求详情查看 failure class 与脱敏后的上游错误。
