# Quickstart

**English quickstart summary:** Install from [Releases](https://github.com/ArronAI007/OpenTalos/releases) (or build with `release/README.md`), or run from source with `uv sync && cp .env.example .env && ./scripts/start.sh` (open `http://localhost:3010`). Without an API key, choose **Mock mode** in the first-run guide. Self-host with `docker compose up -d --build` (API `:8400`, Gateway `:3421`, Web `:3010`). Local knowledge base (Local RAG): upload text files under `/projects` or as task attachments, then chat retrieves relevant chunks automatically and cites `[来源：文件名]`; manage sources, rebuild, and test scoped retrieval at `/knowledge`.

## 1. 桌面版（推荐，当前支持 macOS）

> 当前 v1 桌面发布目标为 **macOS**（Intel `x86_64` / Apple Silicon `arm64`）。Linux 与 Windows 桌面安装包暂不支持，可先用源码启动或 Docker Compose 自托管。

1. 从 [Releases](https://github.com/ArronAI007/OpenTalos/releases) 下载 macOS 安装包（`.dmg`）与 `.sha256`。若 Releases 暂无二进制资产，可按 [`release/README.md`](../release/README.md) 在本机构建。
2. 打开 `.dmg` 将 OpenTalos 拖入 Applications。当前预览版**未做 Apple Developer ID 签名与公证**：首次启动若被 Gatekeeper 拦截，请右键应用选择“打开”，或到“系统设置 → 隐私与安全性”点击“仍要打开”；也可先执行：
   ```bash
   shasum -a 256 -c OpenTalos-macos-<arch>.dmg.sha256
   ```
3. 启动应用，按首次启动引导选择 Provider：
   - **有 API Key**：选择预设（OpenAI/Anthropic/DeepSeek/Qwen/OpenRouter/Ollama 等）→ 填账号名与 API Key → 保存并开始；
   - **没有 API Key**：点击 **Mock 模式立即体验**，无需外部网络即可体验对话与 UI 主链路；
   - 也可以点 **稍后配置** 进入 `/providers` 手工管理。
4. 回到首页输入任务，开始第一次对话。

安装/升级说明见 [`release/README.md`](../release/README.md)；未签名预览会带 `UNSIGNED_NOTICE` 与 `.sha256` 校验和，不会冒充正式签名。

## 2. 从源码启动

```bash
uv sync
cp .env.example .env   # 可选：不配置真实 Key 也可用 Mock 模式
./scripts/start.sh
# 打开 http://localhost:3010
```

`start.sh` 会拉起 API（:8400）、本地 Gateway（:3421）、AgentRL（:8420）、AgentEval（:8440）、DeepResearch（:8441）、A2A peer（:8430）与 Web（:3010）；日志在 `.data/logs/`。详细环境变量见根 README 的 Environment Variables 段。

## 3. 一条命令自托管（Docker Compose）

```bash
docker compose config
docker compose up -d --build
# 健康检查
curl -sf http://127.0.0.1:8400/health
curl -sf http://127.0.0.1:3421/healthz
curl -sf -o /dev/null http://127.0.0.1:3010/
```

- 三服务：`api`（8400）、`gateway`（3421）、`web`（3010）；共享数据卷 `opentalos-data` 挂载 `/data`（`OPENTALOS_DATA_DIR=/data`、`OPENTALOS_DB_PATH=/data/chat.db`）。
- 默认面向单机/本机访问（连接到 `localhost`/`127.0.0.1`）。如需局域网/远程访问：调整 `docker-compose.yml` 的端口暴露与 `CORS_ORIGINS`，并在构建 `web` 时传入 `NEXT_PUBLIC_API_URL`/`NEXT_PUBLIC_GATEWAY_URL`（注意浏览器端可达地址）；公网暴露请自行加认证/反向代理/TLS。
- 停止：`docker compose down`；**`docker compose down -v` 会删除数据卷与所有本地配置/数据**，请先备份（详见 [privacy.md](privacy.md)）。
- 无真实 API Key 也能启动并通过健康检查；可在界面使用 Mock 模式体验。
- 若所在网络访问 PyPI / npm 较慢，可在构建时覆盖镜像：`UV_DEFAULT_INDEX=https://mirrors.aliyun.com/pypi/simple/ NPM_REGISTRY=https://registry.npmmirror.com docker compose up -d --build`。

## 4. 本地知识库（Local RAG）

1. 打开 `/projects` 新建项目并上传纯文本文件（`.md` / `.txt` / 常见代码文件等，单文件 ≤512KB），或在任务对话中直接添加附件；上传后会自动进入本地 SQLite 索引（`knowledge_chunks`）。
2. 在任务对话中发送消息时，会自动检索「当前任务附件 + 当前任务所属项目文件」并向模型注入参考片段，提示按 `[来源：文件名]` 标注引用；输入框上方会显示本次「知识库引用」来源。
3. 打开 `/knowledge` 可查看已索引来源与片段数、手动「重建索引」，并在「全部范围 / 按项目 / 按任务」下测试检索结果。
4. 默认检索为本地离线关键词/字符 bigram 匹配；如果在模型控制面配置了默认 embedding 模型（或 `EMBED_*` 环境变量），会自动升级为关键词 + 向量的混合检索，并在 `/knowledge` 检索结果中显示检索模式；未配置或 embedding 不可用时自动降级为本地关键词检索。删除项目文件或任务附件会同步移除对应索引片段。

## 5. 常见问题与排障

| 现象 | 排查 |
|---|---|
| 首页一直提示配置 | 确认 `GET /api/model-control/accounts` 有启用账号，且 `GET /api/model-control/default-models` 有 `purpose=chat` 的默认模型 |
| Mock 模式不可用 | 确认 `/api/model-control/presets` 中存在 `mock` 预设，且后端 API 可访问 |
| Web 打不开/API 502 | 检查 `./scripts/start.sh` 日志 `.data/logs/*.log` 或 `docker compose logs`；确认端口未被占用 |
| 模型请求失败 | 在 `/providers` 检查 API Key/Base URL，在 `/gateway` 或用量页查看请求记录与错误；检查网络/代理设置 |
| 导入/升级后配置异常 | 检查本地数据目录与 `chat.db` 权限；升级前备份数据目录；密钥文件需与数据一起保留 |

## 6. 漏斗指标与测量方法（默认无外部遥测）

以下指标采用**本地/人工记录 + 显式 opt-in 反馈**采集，默认不上报外部遥测；任何外部埋点需显式告知、可关闭：

| 指标 | 目标 | 测量方法 |
|---|---|---|
| 首次成功对话耗时 | 中位 ≤5 分钟（Mock ≤3 分钟） | 发布前/种子用户按 README 从零走查并记录开始到首个流式回复的耗时 |
| 安装成功率 | ≥90%（至少 1 个平台完成端到端安装/升级/回退验证） | Release 下载/Issue 反馈统计 + 本地 smoke 记录 |
| Compose 自托管成功率 | ≥80% | 干净环境文档走查记录 / Issue 模板反馈 |
| Issue 首次响应 | 中位 ≤48h | GitHub Issue 时间戳人工统计 |
| 外部贡献者/扩展示例 | 60 天内 ≥5 人或 ≥10 个社区扩展示例 | GitHub PR/Issues 计数 |
| 隐私默认状态 | 无外部遥测上报 | 文档与代码检查确认默认关闭/opt-in |

## 7. 下一步

- 多模型与订阅账号：见 [workflows/multi-provider.md](workflows/multi-provider.md)。
- 本地 Gateway 接入外部 Agent：见 [workflows/local-gateway.md](workflows/local-gateway.md)。
- 外部 Agent 会话聚合：见 [workflows/external-agent.md](workflows/external-agent.md)。
- 评估与观测演示：见 [workflows/eval-observability.md](workflows/eval-observability.md)。
- 使用案例：见 [cases/](cases/) 与 [demo-script.md](demo-script.md)。
- 扩展贡献：见 [extensions.md](extensions.md) 与 [CONTRIBUTING.md](../CONTRIBUTING.md)。
