<div align="center">

# OpenTalos

**Local-first AI Workbench & Control Plane — bring your models, agents, knowledge, and usage together on your machine**

[中文文档](README.md) · [Quickstart](#quickstart) · [Features](#features) · [Community](#community)

</div>

> A desktop app and local workbench/control plane that unifies model providers, API keys, a local OpenAI-compatible gateway, agent tasks, skills/MCP, project files, local knowledge, and usage observability — while keeping data, keys, sessions, and usage on your machine.
> The default experience focuses on **Workbench + Console**; enterprise governance, subscription pooling, plugin platform, and cloud sync have been removed from the core codebase, with only planning docs retained.

> **Demo GIF placeholder**: replace with a real 10-second recording (provider switch + streaming chat + external agent sessions) before release.

## Why OpenTalos

- **One entry for every model**: provider presets, custom OpenAI/Anthropic-compatible endpoints, model discovery, and local routing.
- **Local AI workbench**: complete real tasks with tasks, project files, local knowledge, skills/MCP, and ephemeral subagents, then export results as Markdown / CSV / Word.
- **One workspace for local agents**: browse and search sessions from Codex, Claude Code, Pi, and others, with one-click native resume commands.
- **Local gateway**: expose OpenAI-compatible endpoints (`/v1/chat/completions`, `/v1/models`, ...) so IDEs and external agents reuse your models, routing, and usage accounting.
- **Extensible toolchain**: Skills marketplace, MCP connections, DeepResearch, and agent evals; A2A is an optional extension (not started by default).
- **Local-first privacy**: data, keys, and logs stay local; telemetry is off by default.

## Quickstart

### Desktop (recommended)

1. Download the **macOS** installer (`.dmg`) from [Releases](https://github.com/ArronAI007/OpenTalos/releases) — v1 desktop releases currently target macOS only (Intel/Apple Silicon). Unsigned previews require right-click **Open** or System Settings approval. If no release is published yet, build locally per [release/README.md](release/README.md).
2. Launch OpenTalos and follow the first-run guide to pick a provider and model — or click **Try Mock mode** if you have no API key yet.
3. Start your first task.

### From source

```bash
uv sync
cp .env.example .env
./scripts/start.sh
# open http://localhost:3010
```

### Self-host with one command

```bash
docker compose up -d --build
# API: http://127.0.0.1:8400/health  Gateway: http://127.0.0.1:3421/healthz  Web: http://127.0.0.1:3010
```

See [docs/quickstart.md](docs/quickstart.md) for detailed steps, Mock mode, and troubleshooting.

## Features

| Capability | What you can do |
|---|---|
| Chat & tools | Streaming multi-model chat, reasoning, tool approvals, MCP / Skills / web search |
| Models & providers | Keep provider presets, API keys, custom endpoints, and model catalog in one place; local gateway and routing share the same configuration |
| Local gateway | OpenAI-compatible endpoint for external IDEs/agents with routing and failover |
| Multi-agent sessions | Aggregate local Codex / Claude Code / Pi sessions with history and resume commands |
| Eval & observability | Agent evals, request ledger, usage, cost, and traces |
| Local knowledge base (Local RAG) | Project files and task attachments are chunked/indexed locally with offline keyword retrieval by default, upgraded to hybrid keyword + vector retrieval when a default embedding model is configured; chat retrieves within task/project scope with source citations, and `/knowledge` manages sources, rebuild, and scoped retrieval tests |
| Research & collaboration | DeepResearch, Skills, long-running tasks, and session recovery; optional A2A |

OpenTalos is positioned as a **local-first AI workbench and control plane**: not a cloud MaaS platform, consumer assistant, or content ecosystem. See [docs/comparison.md](docs/comparison.md).

## Privacy & data boundary

- Local data directories, key storage, logs, and traces are documented in [docs/privacy.md](docs/privacy.md); data and keys stay local by default.
- Telemetry is off by default; any external reporting requires explicit opt-in and can be disabled.
- Subscription account pooling has been removed from the core product; the compliance note is retained only as historical context in [docs/subscription-compliance.md](docs/subscription-compliance.md).

## Community

- Read [CONTRIBUTING.md](CONTRIBUTING.md) for local checks and the PR flow, and follow [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
- Report security vulnerabilities privately per [SECURITY.md](SECURITY.md); do not disclose details in public issues.
- Provider preset / Skill / MCP examples live in [docs/extensions.md](docs/extensions.md).
- Report issues at [Issues](https://github.com/ArronAI007/OpenTalos/issues) and share workflows.

## Detailed docs

- [Quickstart](docs/quickstart.md) · [Privacy & data boundary](docs/privacy.md) · [Comparison](docs/comparison.md)
- [Extensions](docs/extensions.md) · [Team Edition & 022 backlog disposition](docs/team-edition.md)
- [Workflows](docs/workflows/) (multi-provider, local gateway, external agents, eval/observability)
- [Use cases](docs/cases/) · [Demo recording script](docs/demo-script.md)

## License

Apache License 2.0 (see [LICENSE](LICENSE)).
