# OpenTalos Agent Evaluation MVP

This directory is the first slice of OpenTalos' evaluation service. It is
intentionally independent from `packages/*` and `apps/api`, mirroring the
process boundary already used by `agentrl/`.

## What this PR implements

- A versioned `EvalTask`, run manifest, result, and deterministic reply score.
- A public-HTTP adapter that creates a real OpenTalos task, consumes its SSE
  stream, records session ID, usage, tool calls, latency, and the final reply.
- Atomic JSON reports with a stable run ID plus `latest.json`.
- A CLI and a one-turn smoke task.

The adapter uses `/api/tasks`, `/api/tasks/{id}/messages`, `/api/sessions`, and
the task archive endpoint. It does not import OpenTalos runtime internals.

## Install and validate

From this directory:

```bash
uv sync
uv run opentalos-eval validate --task examples/smoke_task.json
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

## Deliberate follow-up

Inspect AI is the selected execution and scoring engine, but this PR does not
pretend to integrate it yet. The optional `inspect` dependency group reserves
that boundary. The next PR adds:

1. Inspect AI `Task`, `Solver`, and `Scorer` adapters.
2. Multi-turn Session reuse.
3. Final-state and tool-trajectory assertions.
4. Evaluation service routes and the UI integration.
