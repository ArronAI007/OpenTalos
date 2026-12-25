# Demo 录制脚本（README GIF / 发布视频）

目标：用一段 **10 秒 GIF** 与一段 **60–90 秒视频** 讲清 OpenTalos 的定位：本地优先的 AI 控制台。先用 Mock 模式或你已有的 Provider，避免在录制中暴露真实 API Key。

## 1. 10 秒 README GIF 分镜

| 时间 | 画面 | 操作 |
|---|---|---|
| 0–2s | 首页首次启动引导 | 展示“开始使用 OpenTalos”卡片与 Provider 预设 |
| 2–4s | Mock 一键体验 | 点击“Mock 模式立即体验” → 显示“已完成” → 按 Esc 关闭 |
| 4–7s | 流式对话 | 在首页输入 “用一个表格对比 React 与 Vue 的适用场景” → 展示流式输出/工具调用气泡 |
| 7–9s | Provider/Gateway 切换 | 快速切到 `/providers` 或 `/gateway`，展示统一控制面与状态 |
| 9–10s | 收尾定格 | 回到首页/品牌标题（OpenTalos — Local-first AI Control Plane） |

建议：分辨率 1280×800（或 1440×900），浏览器/桌面窗口主题与截图一致；录制前清空测试会话与敏感数据，确保无真实 Key/路径。

### 补充镜头：项目文件与本地知识库（可选 5–8 秒）

| 时间 | 画面 | 操作 |
|---|---|---|
| 0–2s | 项目与文件 | 打开 `/projects`，展示已上传资料与文件卡片 |
| 2–5s | 知识库管理 | 打开 `/knowledge`，展示已索引来源、片段数与检索范围切换 |
| 5–8s | 测试检索 | 输入关键词执行测试检索，展示命中的文件来源与片段内容 |

## 2. 60–90 秒视频脚本

1. **0–10s 痛点与定位**
   - 旁白/字幕：“模型越来越多，Key、订阅账号、本地 Agent 散落在各处。”
   - 画面：README 首屏或桌面应用启动。
2. **10–30s 首次成功与 Mock**
   - 展示安装/启动 → 首次引导 → 没有 Key 用 Mock 完成第一次对话（刻意展示 ≤3 分钟路径）。
3. **30–50s 多模型/本地 Gateway**
   - 打开 `/providers` 展示多 Provider/账号；打开 `/gateway` 或终端 curl 本地 `/v1/chat/completions`，展示 `/usage` 用量与成本。
4. **50–70s 多 Agent 与本地知识库**
   - 打开 `/conversations` 展示外部 Agent 会话筛选/恢复命令；简要展示 `/skills` 或 `/mcp`；可快速切到 `/knowledge` 展示本地索引与来源引用。
5. **70–90s 评估与开源邀请**
   - 打开 `/eval` 展示评估/benchmark 报告；收尾展示 “Local-first · Open source (Apache 2.0) · Contributing / Issues”。

## 3. 录制前准备

```bash
# 使用隔离数据目录，避免展示真实账号/密钥/会话
export OPENTALOS_DATA_DIR=/tmp/ot-demo/data
export OPENTALOS_DB_PATH=/tmp/ot-demo/data/chat.db
./scripts/start.sh
# 或使用桌面版并确认使用测试 Profile
```

- 用 Mock 模式录制 GIF；需要展示真实模型时使用测试 Key 并打码；
- 准备一个示例项目/会话用于 `/conversations` 展示（或用 mock 数据）；
- 录制工具：macOS QuickTime / LICEcap / Screen Studio / OBS；GIF 建议 10–15fps、<5MB；
- 录完检查：无 API Key、无真实邮箱/路径、无个人聊天内容。

## 4. 产出物放置

- `README.md` / `README.en.md` 首屏替换 Demo 占位为新 GIF/视频链接；
- 发布说明/Release notes 附视频链接与 3 个使用案例：
  - [docs/cases/multi-model-hub.md](cases/multi-model-hub.md)
  - [docs/cases/local-gateway-ide.md](cases/local-gateway-ide.md)
  - [docs/cases/external-agent-workspace.md](cases/external-agent-workspace.md)
- 发布前清理 README 中的“Demo GIF 占位”文字与 `[v1 规划]` 标记。
