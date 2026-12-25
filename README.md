<div align="center">

# OpenTalos

**本地优先的 AI 控制台 — 把模型、订阅账号、Agent 与评估收进一个私有工作台**

[English](README.en.md) · [快速开始](docs/quickstart.md) · [核心能力](#核心能力) · [社区与贡献](#社区与贡献) · [详细文档](#详细文档)

</div>

> 一个桌面应用与本地控制台，统一管理你的模型 Provider、API Key、订阅账号、本地 OpenAI 兼容 Gateway、外部 Agent、Skills/MCP 与评估观测；数据、密钥、会话和用量记录留在本机。
> 不是云托管 SaaS；需要团队治理时，可按需启用自托管的租户/计费/配额/护栏等可选 Team Edition 能力。

> **Demo GIF 占位**：发布前替换为真实录制的 10 秒演示（Provider 切换 + 流式对话 + 外部 Agent 会话）。

## 为什么是 OpenTalos

- **一个入口管理所有模型**：Provider 预设、自定义 OpenAI/Anthropic 兼容端点、模型发现与本地路由。
- **把订阅账号也用起来**：集中管理 Claude / ChatGPT / Copilot / Gemini 等订阅登录账号池；请遵守各厂商服务条款（合规评估见 [docs/subscription-compliance.md](docs/subscription-compliance.md)）。
- **统一多 Agent 工作区**：在一个界面查看 Codex、Claude Code、Pi、DSH 等本机会话，复制原生恢复命令。
- **本地 Gateway**：暴露 OpenAI 兼容端点（`/v1/chat/completions`、`/v1/models` 等），让 IDE 和外部 Agent 直接复用平台的模型与用量统计。
- **可扩展工具链**：Skills 市场、MCP 连接、A2A、DeepResearch、Agent 评估与纯 LLM Benchmark。
- **本地优先与隐私**：数据、密钥、日志保留在本机；遥测默认关闭。

## 60 秒快速开始

### 桌面版（推荐）

1. 从 [Releases](https://github.com/ArronAI007/OpenTalos/releases) 下载 **macOS** 安装包（当前 v1 支持 macOS Intel/Apple Silicon；未签名预览需右键“打开”或在系统设置中放行；若暂无 Release，可按 [release/README.md](release/README.md) 本地构建）。
2. 启动 OpenTalos，按首次启动引导选择 Provider 与模型；没有 API Key 可点击 **Mock 模式立即体验**。
3. 新建任务，开始第一次对话。

### 从源码启动

```bash
uv sync
cp .env.example .env
./scripts/start.sh
# 打开 http://localhost:3010
```

### 一条命令自托管

```bash
docker compose up -d --build
# API: http://127.0.0.1:8400/health  Gateway: http://127.0.0.1:3421/healthz  Web: http://127.0.0.1:3010
```

更多步骤、Mock 模式与排障见 [docs/quickstart.md](docs/quickstart.md)。

## 核心能力

| 能力 | 你可以做什么 |
|---|---|
| 对话与工具调用 | 多模型流式对话、推理内容、工具审批、MCP / Skill / 联网搜索 |
| Provider 与订阅 | 统一保存 Provider、API Key、订阅账号与模型目录 |
| 本地 Gateway | 为外部 IDE/Agent 提供 OpenAI 兼容入口、路由与故障转移 |
| 多 Agent 会话 | 聚合本机 Codex / Claude Code / Pi 等会话，查看历史与恢复命令 |
| 评估与观测 | Agent 评估、LLM Benchmark、请求账本、用量、成本与 Trace |
| 本地知识库（Local RAG） | 项目文件与任务附件自动切片索引，默认离线关键词检索；配置默认 embedding 模型后自动升级关键词 + 向量混合检索，对话中按任务/项目范围检索并附来源引用；`/knowledge` 可查看来源、重建索引与测试检索 |
| 研究与人机协作 | DeepResearch、Skills、A2A、长程任务与会话恢复 |
| 可选 Team Edition | 自托管租户、计费、套餐、OIDC、护栏与 Embeddings（高级模块） |

与云端 MaaS、单点客户端、办公助手的定位差异见 [docs/comparison.md](docs/comparison.md)。

## 隐私与数据边界

- 本地数据目录、密钥存储、日志与 Trace 说明见 [docs/privacy.md](docs/privacy.md)；数据与密钥默认保留在本机。
- 遥测默认关闭；任何外部上报都需显式同意并支持关闭。
- 订阅账号池不绕过厂商认证/配额条款，公开宣传前需完成 [docs/subscription-compliance.md](docs/subscription-compliance.md) 评估。

## 社区与贡献

- 阅读 [CONTRIBUTING.md](CONTRIBUTING.md) 了解本地校验与 PR 流程；遵守 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。
- 安全漏洞请按 [SECURITY.md](SECURITY.md) 私下报告，不要在公开 Issue 中披露细节。
- 扩展 Provider 预设 / Skill / MCP 示例见 [docs/extensions.md](docs/extensions.md)。
- 使用 [Issues](https://github.com/ArronAI007/OpenTalos/issues) 报告问题，欢迎分享工作流与配置。

## 详细文档

- [Quickstart](docs/quickstart.md) · [隐私与数据边界](docs/privacy.md) · [定位对比](docs/comparison.md)
- [扩展示例与贡献](docs/extensions.md) · [Team Edition 与 022 缺口处置](docs/team-edition.md)
- [使用工作流](docs/workflows/)（多 Provider、本地 Gateway、外部 Agent、评估观测）
- [使用案例](docs/cases/) · [Demo 录制脚本](docs/demo-script.md)

## License

Apache License 2.0（见 [LICENSE](LICENSE)）。

---

## Screenshots

**Streaming chat** — a ReAct agent calling skill and web-search tools mid-reply, with live
tool-call bubbles and a rendered Markdown response.

![Chat conversation](assets/screenshots/chat.png)

**Skills marketplace** — a searchable, categorized card grid of built-in, GitHub-imported, and
uploaded skills.

![Skills marketplace](assets/screenshots/skills.png)

**Skill detail** — a file-explorer-style view of a skill's `SKILL.md`: the raw YAML frontmatter
in a copyable block, plus the rendered Markdown body.

![Skill detail view](assets/screenshots/skill-detail.png)

**Your skills** — the subset of skills actually available to the agent, managed independently
from the full marketplace.

![Added skills](assets/screenshots/my-skills.png)

**Agent evaluation** — LLM-as-judge scoring of self-authored test cases, with averages/pass
rates and a per-run detail table. (The screenshot predates the collapse to a single ReAct agent
type, so it still shows several agent types side by side.)

![Agent evaluation](assets/screenshots/eval.png)

<details>
<summary>Home page</summary>

![Home page](assets/screenshots/home.png)

</details>

## Features

- **ReAct agent** — step-budgeted reason+act loop with an explicit `finish` tool; the one
  agent type every task runs on.
- **Custom agents from one sentence** (`/agents`) — describe the agent you want in a sentence
  (e.g. "a strict code reviewer who only flags real problems") and the model designs it: a
  name, a short description, a persona (system prompt), and which of your added skills it
  should use (names the model invents are discarded). Agents are saved and shown as cards;
  "start a new task" opens a chat with that agent, and the composer shows an `@name` chip so
  you can see who you're talking to. The persona is *appended* to the default ReAct prompt
  rather than replacing it, so the `finish` contract still holds; deleting an agent makes its
  existing tasks fall back to the default agent. Generation failures (model error or unparsable
  output) are reported to you instead of saving an empty agent.
- **Unified resource library** (`/resources`) — manage Agents, instructions, memory, MCP,
  skills, hooks, environment entries, subagents, commands, Claude plugins, Pi packages, and
  Agent-specific resources discovered from local configuration directories. Environment
  resources and database copies of Agent configs are encrypted with a local AES-GCM key stored
  beside the database; keep that key together with the data directory when relocating the app.
- **Skills marketplace** (`/skills`) — browse built-in skills, add/remove them to your own
  toolbox (only added skills are ever advertised to the agent), import skills from any public
  GitHub repository, or upload a `.zip`/`.skill` package with a YAML-frontmatter `SKILL.md`.
- **Skill detail view** — click any card for its description, its full `SKILL.md` content, and
  2-3 AI-generated usage examples you can send straight to a new task.
- **Web search** — Tavily-backed `web_search`/`web_extractor` tools the agent can call
  mid-conversation, with per-source failure reporting instead of silent gaps.
- **Streaming chat** — SSE-driven replies with live tool-call bubbles, a reasoning trace,
  stop/resume, and model-generated follow-up question suggestions.
- **Local Agent sessions** (`/conversations`) — aggregate OpenTalos tasks with read-only
  histories from Codex, Claude Code, and Pi found on this computer. Filter by Agent, search
  titles and project paths, inspect the latest turns, and copy the native resume command.
- **Agent evaluation** (`/eval`) — author test cases (a task instruction plus an optional
  reference answer), and run them. Each reply is scored by an LLM judge (correctness/completeness/clarity, 1-5)
  with a written comment; the report shows averages and pass rates plus a full per-case
  breakdown.
  Evaluation runs execute real conversations under the hood but are archived immediately, so
  they never clutter your task history.
- **Pure-LLM evaluation** (`/eval?scope=llm`) — run standard language-model benchmarks
  (MMLU, MMLU-Pro, GSM8K, HellaSwag, ARC-Challenge, TruthfulQA, WinoGrande, HumanEval)
  directly against model endpoints with no agent, tools or workspace, import the official
  datasets from Hugging Face, and rank models by pass rate, latency and token usage. Answers
  are graded deterministically (option letter / final number / official test script); one
  model is the application's configured model and custom OpenAI-compatible or Anthropic
  endpoints can be added per run.
- **AgentRL** (`/agentrl`) — a lightweight control plane for capturing real Harness episodes,
  freezing token-aligned datasets, dispatching jobs to interchangeable verl/AReaL workers,
  running regression gates, and publishing signed immutable artifacts. Agent Lightning
  supports native RolloutHooks as well as a transparent OpenAI-compatible capture proxy; rLLM
  uses its native AgentFlow/Episode types. The included verl/AReaL workers accept real GPU
  commands or an explicitly marked simulation mode.
  The legacy local SFT→GRPO demo remains available through the optional `local-demo` extra.
  AgentRL has its own service, SQLite indexes and immutable dataset files; GPU dependencies do
  not ship in the desktop bundle.
- **DeepResearch** (`/deepresearch`) — give it a topic, it plans 3-5 sub-tasks, researches each
  one concurrently (reusing the same Tavily search integration as the chat agents), and
  synthesizes a cited markdown report. The research itself runs as a background task
  independent of any connection (closing the tab doesn't stop it), while an SSE stream pushes
  live TODO status and the report's text as it's generated; reconnecting mid-run resumes with
  a snapshot of current progress instead of starting over. Keeps a history of past research
  runs; requires `TAVILY_API_KEY` to be configured.
- **MCP** (`/mcp`) — connect external MCP (Model Context Protocol) servers (stdio subprocess
  or HTTP) and expose their tools to agents like any other tool. Connections are probed for
  real on add/refresh (tool list is cached for display) and opened fresh per call rather than
  held open, so a crashed or restarted server never leaves a stale connection behind.
- **A2A Peer** (`:8430`) — an independent, always-on service wrapping a real OpenTalos agent as
  a genuine A2A (Agent2Agent Protocol) peer, reachable at its `/.well-known/agent-card.json`
  discovery endpoint. Any chat agent gets an `ask_peer_agent` tool once `A2A_PEER_URL` is
  configured, letting it delegate a question to this separate agent instance over the real
  protocol — not a simulation.

## Architecture

`packages/tool`, `packages/context`, and `packages/observability` are
leaf packages — none of them import each other or anything else in this repo:

| Package | Responsibility |
|---|---|
| `packages/tool` | `Tool`/`ToolParameter` abstract interface, `ToolOutcome`, `ToolRegistry` (registration, function-schema export, per-tool `CircuitBreaker`). |
| `packages/context` | Context engineering: `TokenBudget` (cached token estimation), `TranscriptStore` (turn-based history with summary compression), `ContextAssembler` (Gather-Select-Structure-Compress pipeline, with MMR-based diverse selection), `OutputTrimmer` (head/tail truncation of large tool output). |
| `packages/observability` | `RunRecorder`: records a run's events as streaming JSONL plus an incrementally-rendered HTML report, with secret redaction and summary stats. |

`packages/core` imports *nothing* from the leaves above, or from any other `packages/*`
directory — its only external dependency is the LLM call itself. `core`'s `Agent`/`agent_loop`
instead declare a handful of `typing.Protocol`s (`HistoryStore`, `ToolExecutor`, `TraceRecorder`,
`MetricsSink`, `TokenEstimator`, `OutputTrimmerLike`, `SteerQueue`) describing the shape of
collaborator it needs; `packages/agents` constructs the real `WorkingMemory`/`ToolRegistry`/
`RunRecorder`/`metrics`/`TokenBudget`/`OutputTrimmer` instances and injects them — no explicit
inheritance required, Python's structural typing just checks the shape matches. `packages/skill`
builds on the tool/context leaves directly; its agent-facing tools implement the `tool.Tool`
interface:

| Package | Responsibility |
|---|---|
| `packages/core` | `Agent` (abstract base: history, context assembly, tracing, phase callbacks), `ModelClient` (async, provider-agnostic: Anthropic / OpenAI-compatible / mock), `ChatMessage`, `Completion`/`ToolCompletion` types. |
| `packages/skill` | pi-style skills: skills are plain filesystem directories (`skills/*/SKILL.md`), discovered in-process and advertised to the model by name + description + absolute `<location>`. The agent gets generic `read` (open the SKILL.md) and `bash` (run the skill's bundled scripts, approval-gated, cwd restricted to the skill tree) tools. Plus `discover_skills` / `list_skill_files` / frontmatter parsing, and the `my_skills`/tags/usage stores backing the marketplace. No separate service. |

`packages/agents` sits on top, and is where the Protocol-conforming instances above actually get
constructed and injected into `core.Agent` — so unlike `core` itself, it does depend on `tool`,
`context`, `memory`, and `observability`:

| Package | Responsibility |
|---|---|
| `packages/agents` | `ReActAgent` (step-budgeted reason+act loop with an explicit `finish` tool) and `build_agent`, which constructs it and can append extra text (skills list, a custom agent's persona) to its system prompt. |

### System Diagram

```mermaid
flowchart TB
    subgraph Leaves["leaf packages (no deps on each other)"]
        TOOL[tool]
        CTX[context]
        OBS[observability]
        MEM[memory]
    end

    CORE["core\n(zero packages/* deps — only the LLM call)"]
    AGENTS[agents]
    SKILL[skill]
    API["apps/api :8400"]
    WEB["apps/web :3010"]
    AGENTRL["agentrl :8420"]
    A2A["a2apeer :8430"]

    TOOL --> AGENTS
    CTX --> AGENTS
    OBS --> AGENTS
    MEM --> AGENTS
    CORE --> AGENTS
    TOOL --> SKILL
    CTX --> SKILL

    AGENTS --> API
    SKILL --> API
    API --> WEB

    AGENTRL -. "no import relationship, called over HTTP" .-> WEB
    A2A -. "no import relationship, called over HTTP" .-> API
```

`core` sits next to the leaves, not above them — it depends on none of them. `agents` is where
everything actually gets wired together: it constructs the real `WorkingMemory`/`ToolRegistry`/
`RunRecorder`/`metrics`/`TokenBudget`/`OutputTrimmer` instances and injects them into `core.Agent`
via the `typing.Protocol`s it declares (`HistoryStore`, `ToolExecutor`, `TraceRecorder`,
`MetricsSink`, `TokenEstimator`, `OutputTrimmerLike`, `SteerQueue`) — no inheritance required,
just a matching shape. `agentrl` and `a2apeer` are solid boxes with dotted arrows: real services
with their own process/port, reached over HTTP rather than imported.

And `apps/` is what you actually run:

| App | Responsibility |
|---|---|
| `apps/api` | FastAPI chat API: `config`/`tasks`/`messages`/`agents` REST endpoints (`agents/generate` builds a custom agent from one sentence) plus SSE streaming replies, with SQLite persistence (`.data/chat.db`) for tasks, messages and custom agents. This is the sole backend for the web frontend `apps/web`. |
| `apps/web` | Next.js frontend: two-pane shell with a sidebar (new task / Agent / skills / task history), a top bar with the model name, an Agent page for generating custom agents, and a streaming chat view driven by the API's SSE replies. |

`agentrl/` is a separate top-level project, not part of `apps/`: its own `pyproject.toml`,
FastAPI control plane (`:8420`), SQLite store, and optional capture/GPU workers. Its default
dependencies are lightweight; the legacy torch/TRL demo remains behind the `local-demo` extra.
No import relationship with `packages/*` or `apps/api` — the web frontend talks to it directly.

`packages/a2apeer` is a different kind of exception from `agentrl/`: it's a genuinely
independent always-on service (own port, managed by `scripts/start.sh`) but — unlike
`agentrl/` — it shares the root `pyproject.toml`/dependencies rather than needing its own,
since its dependencies (`a2a-sdk` and friends) don't conflict with anything already here.

## Repository Layout

```
opentalos/
├── packages/         # core, tool, context, observability, skill, agents
├── apps/             # api (FastAPI), web (Next.js)
├── agentrl/          # independent SFT→GRPO training service, own pyproject.toml/venv
├── skills/           # skill content as filesystem directories (SKILL.md + scripts), read in-process
├── tests/            # pytest, mirrors packages/ and apps/ (agentrl has its own tests/)
└── scripts/          # start.sh
```

## Quick Start

Requires Python ≥3.12, [`uv`](https://docs.astral.sh/uv/), and Node.js (with
[pnpm](https://pnpm.io/)) for the web frontend.

```bash
uv sync
cp .env.example .env   # fill in MODEL_PROVIDER/MODEL_API_KEY/MODEL_NAME, or leave
                        # MODEL_PROVIDER=mock to run without a real model

uv run pytest tests/

./scripts/start.sh   # chat API (:8400) + agentrl (:8420) + a2apeer (:8430) + web (:3010)
                     # all of them spawn in the background, logs go to .data/logs/,
                     # and the terminal is handed back once everything is healthy
                     # (skills are read from ./skills in-process — no skill service)
```

`start.sh` also syncs and starts `agentrl/`, a separate uv project with a lightweight control
plane. It is best-effort and platform-restricted — see
[Platform & environment notes](#platform--environment-notes) for the requirements and the
`SKIP_AGENTRL` / `AUTO_SYNC_AGENTRL` knobs.

Then open http://localhost:3010. A service already answering `{"status":"ok"}` on its port
(or, for the web frontend, already serving its homepage) is reused rather than restarted —
and isn't touched by `stop`/`restart` either. Nothing needs `--env-file` —
`packages/core/model.py` loads `.env` itself, see next section.

```bash
./scripts/start.sh stop      # stop everything this script started (reused external
                              # processes are left alone)
./scripts/start.sh restart   # stop + start
```

The web frontend runs under `next dev`, which compiles each page route the first time it is
requested — so the very first click on each sidebar entry can stall for a second or two.
`start.sh` pre-warms the known routes in the background right after startup (set
`WEB_PREWARM=0` to disable). For instant navigation, build once and serve the prebuilt output:
`NEXT_PUBLIC_API_URL=http://localhost:8400 pnpm -C apps/web build && pnpm -C apps/web start`
(`NEXT_PUBLIC_*` values are inlined into the client bundle at **build** time, so they must be set
for `build`, not `start`).

## Platform & environment notes

`scripts/start.sh` brings the whole stack up on one machine, but a few parts are
environment-dependent. This is what can bite you per platform.

| Component | Needs | Notes |
|---|---|---|
| chat API (`:8400`), a2apeer (`:8430`) | Python ≥3.12, `uv` | Cross-platform. |
| web (`:3010`) | Node.js ≥20.9, `pnpm` | Next.js 16 requires Node ≥20.9.0 (its `engines`). |
| skills | — | Read from `./skills` **in-process**; no service and no extra runtime. The scripts the agent runs through the `bash` tool still need their own interpreter on `PATH` (e.g. `python3`, `node`). |
| agentrl (`:8420`) | Python ≥3.12 + `uv` | The control plane is lightweight; GPU workers are separate. |

### Python / `uv`

- Python ≥3.12 and `uv` on `PATH`.
- The root project pins `cryptography<49` in `pyproject.toml`. From v49 on, `cryptography`
  ships **no macOS x86_64 wheel**, so `uv sync` falls back to a from-source Rust build (and
  tries to auto-install Rust), which hangs on an Intel Mac. The pin keeps every platform on a
  prebuilt wheel.
- The first `uv sync` downloads packages; if your network is slow, raise `SYNC_TIMEOUT`
  (default 1800s).

### Node / web

- Node.js ≥20.9 (`pnpm` on `PATH`).
- `start.sh` runs `pnpm install` on first start when `apps/web/node_modules/.bin/next` is
  missing/incomplete.

### AgentRL workers

The AgentRL control plane only installs FastAPI, Pydantic and Uvicorn, so it also runs on an
Intel Mac. Harness and training workers are separate services:

- The Agent Lightning adapter ships an OpenAI-compatible transparent capture proxy
  (`agentrl/capture_proxy.py`). Install its extra with
  `uv sync --directory agentrl --extra capture-proxy`.
- Native Agent Lightning v1 RolloutHooks and rLLM AgentFlow bridges are in
  `agentrl/integrations/`.
- `AGENTRL_CAPTURE_PROXY_URL` lets the generated capture manifest display the proxy's
  OpenAI base URL and finish endpoint.
- `AGENTRL_VERL_WORKER_URL` selects a remote verl worker.
- `AGENTRL_AREAL_WORKER_URL` selects a remote AReaL worker.
- `AGENTRL_EVAL_WORKER_URL` enables before/after evaluation and artifact release.
- `AGENTRL_AREAL_CONFIG` uses the shipped AReaL canonical-dataset entrypoint; alternatively
  `AGENTRL_AREAL_COMMAND` launches an existing AReaL experiment.
- Model publication supports a signed local content-addressed registry and Hugging Face model
  repositories. Regression gates block approval or publication when configured quality limits
  fail. See [`agentrl/RELEASES.md`](agentrl/RELEASES.md).
- Optional bearer tokens use `AGENTRL_VERL_WORKER_TOKEN` and `AGENTRL_AREAL_WORKER_TOKEN`.
- The included `workers.verl_worker` and `workers.eval_worker` skeletons validate the immutable
  dataset, launch a configured GPU/evaluation command, and explicitly mark local simulation
  output as simulated.
- The remote HTTP contract is documented in `agentrl/WORKERS.md`.
- Install `uv sync --directory agentrl --extra local-demo` only when the legacy local
  torch/TRL demonstration is required.

### Ports, network, tools

- Default ports `3010` / `8400` / `8420` / `8430` are overridable with `WEB_PORT` / `API_PORT`
  / `AGENTRL_PORT` / `A2APEER_PORT`.
- `start.sh` requires `curl`. It uses `lsof` for port-based cleanup on `stop`; without `lsof`
  it falls back to the recorded pids only (a warning is printed).
- Docker is **not** required to start anything. It matters only if you drive the library
  script runner with `SANDBOX_MODE=docker` — the agent-facing skills use the generic `bash`
  tool and run on the host.

## Key Environment Variables

Read by `packages/core/model.py` (`ModelClient()` with no constructor args), which
loads `.env` from the repo root automatically; values already in the process environment take
precedence over it.

| Variable | Default | Notes |
|---|---|---|
| `MODEL_PROVIDER` | *(required)* | `anthropic` \| `openai-compatible` \| `mock`. `mock` needs no key/network access. |
| `MODEL_API_KEY` | *(required except `mock`)* | |
| `MODEL_NAME` | *(required except `mock`)* | |
| `MODEL_BASE_URL` | provider default | Required for `openai-compatible` against a non-OpenAI endpoint (DeepSeek, Kimi/Moonshot, etc.). |
| `MODEL_TIMEOUT` | `60` | Request timeout, seconds. Always-on-thinking models (kimi-k3, etc.) can need well over 60s for long calls like DeepResearch's report synthesis — raise this if you see those fail with a timeout. |
| `MODEL_TEMPERATURE` | *(not sent)* | Left unset, the request carries no `temperature` and the provider's own default applies — required for models that only accept a fixed value (o-series, kimi-k3). Set a number to pin it. |

Read by the chat API (`apps/api/main.py`) and the web frontend (`apps/web`) directly:

| Variable | Default | Notes |
|---|---|---|
| `TAVILY_API_KEY` | *(none)* | Powers the chat agents' `web_search`/`web_extractor` tools and is a hard requirement for DeepResearch — without it, `/api/deepresearch/runs` returns 503. |
| `A2A_PEER_URL` | *(none)* | Points chat agents at the `a2apeer` service's A2A endpoint (e.g. `http://localhost:8430/`) so they get an `ask_peer_agent` tool. Leave empty to disable. |
| `NEXT_PUBLIC_API_URL` | `http://localhost:8400` | Chat API address the web frontend calls; `start.sh` injects it automatically, set it yourself only when running web standalone. |

By default the API only allows CORS from `http://localhost:3000`. If the web frontend runs on a
different port, set `CORS_ORIGINS` (comma-separated; setting it replaces the default) before
starting the API, e.g. `CORS_ORIGINS=http://localhost:3010 PORT=3010 ./scripts/start.sh`.

## Testing

```bash
uv run pytest tests/
uv run python scripts/check_readme_links.py
```

Every `packages/*` and `apps/*` directory has a matching `tests/` counterpart. Skill
execution tests run real subprocesses, not mocks — same principle applies wherever it's
practical (`ModelClient` tests use a scripted fake backend since real LLM calls aren't
reproducible, but nothing here mocks its own package's collaborators).
