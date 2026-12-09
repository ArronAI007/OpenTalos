# OpenTalos Agent Evaluation MVP

This directory is the first slice of OpenTalos' evaluation service. It is
intentionally independent from `packages/*` and `apps/api`, mirroring the
process boundary already used by `agentrl/`.

## What this PR implements

- A versioned `EvalTask`, run manifest, result, and deterministic reply/tool
  scores.
- A public-HTTP adapter that creates a real OpenTalos task, consumes its SSE
  stream, records session ID, usage, tool calls, latency, and the final reply.
  Multi-turn tasks reuse one OpenTalos task and session.
- Atomic JSON reports with a stable run ID plus `latest.json`.
- A CLI, one-turn smoke task, and multi-turn smoke task.
- Inspect AI `Task`, `Solver`, and `Scorer` adapters with the same deterministic
  scoring logic.
- A local FastAPI service with persisted run state and report retrieval.

The adapter uses `/api/tasks`, `/api/tasks/{id}/messages`, `/api/sessions`, and
the task archive endpoint. It does not import OpenTalos runtime internals.

## Install and validate

From this directory:

```bash
uv sync
uv run opentalos-eval validate --task examples/smoke_task.json
```

Install the Inspect AI engine boundary with:

```bash
uv sync --extra inspect
```

The dependency is currently compatible with the root development environment:

```bash
../.venv/bin/python -m pytest
PYTHONPATH=. ../.venv/bin/python -m agenteval validate \
  --task examples/smoke_task.json
```

## Run the smoke task

Start the OpenTalos API on its normal port, then:

```bash
uv run opentalos-eval run \
  --task examples/smoke_task.json \
  --base-url http://127.0.0.1:8400 \
  --output-dir .data/reports
```

The command exits 0 only when the turn completed and all deterministic reply
expectations passed. Reports are also written to `latest.json`.

For a multi-turn run:

```bash
uv run opentalos-eval run \
  --task examples/multi_turn_smoke.json \
  --base-url http://127.0.0.1:8400
```

Run the same task through Inspect AI:

```bash
uv run opentalos-eval inspect-run \
  --task examples/smoke_task.json \
  --base-url http://127.0.0.1:8400 \
  --log-dir .data/inspect-logs
```

The adapter emits an Inspect `MemoryDataset` sample, runs OpenTalos in a custom
solver, records the complete run in sample metadata, and scores reply plus tool
trajectory evidence in `opentalos_deterministic`.

## Run the local evaluation service

```bash
OPENTALOS_BASE_URL=http://127.0.0.1:8400 \
OPENTALOS_EVAL_DATA_DIR=.data/agent-eval \
uv run opentalos-eval-service
```

The service listens on `127.0.0.1:8440` by default:

```text
GET  /health
GET  /capabilities
POST /evaluation-runs
GET  /evaluation-runs
GET  /evaluation-runs/{run_id}
GET  /evaluation-runs/{run_id}/report
```

The request body contains the complete `EvalTask`:

```json
{
  "task": {
    "schema_version": 1,
    "id": "service-smoke",
    "name": "service smoke",
    "turns": [{"content": "Reply with hello"}]
  }
}
```

The OpenTalos upstream URL is fixed by service configuration rather than
accepted from each request, preventing arbitrary request-time SSRF targets.
Queued or running records left behind by a service restart are marked failed
with an explicit reason.

Evaluation is a headless process. Before importing Inspect AI it installs a
no-op `readline` compatibility module if no module is loaded yet; this avoids
interactive console dependencies in desktop and worker environments.

## Deliberate follow-up

The next slice adds isolated workspace setup/final-state assertions and the
OpenTalos web UI integration.
