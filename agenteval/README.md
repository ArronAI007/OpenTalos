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
- Per-run isolated workspaces with file, SQLite, and loopback-page final-state
  assertions.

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
GET  /targets
GET  /benchmarks
GET  /benchmarks/{benchmark_id}/tasks
PUT  /benchmarks/{benchmark_id}/tasks
POST /benchmarks/{benchmark_id}/import-dataset
POST /benchmarks/{benchmark_id}/runs
GET  /benchmarks/{benchmark_id}/leaderboard
POST /evaluation-tasks
GET  /evaluation-tasks
GET  /evaluation-tasks/{task_id}
DELETE /evaluation-tasks/{task_id}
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

## Standard benchmark catalog and targets

Twelve standard benchmark suites are built into the catalog:

- GAIA
- SWE-bench
- Terminal-Bench
- Berkeley Function Calling Leaderboard
- τ-bench
- WebArena
- VisualWebArena
- OSWorld
- AndroidWorld
- The AgentCompany
- AgentDojo
- MLE-bench

The catalog records official sources, variants, execution environments, scoring
methods and adapter metadata. Official corpora and containers are not copied
into the repository because their licenses, images and hardware requirements
differ. Convert the licensed official data to normalized `EvalTask` JSONL and
install it with:

```bash
uv run opentalos-eval benchmarks list
uv run opentalos-eval benchmarks install \
  --benchmark swe-bench \
  --dataset /data/swe-bench-verified/tasks.jsonl
```

`POST /benchmarks/{benchmark_id}/import-dataset` downloads the public dataset of
that one benchmark from its primary source into its task set:

| benchmark | source | tasks | mode |
| --- | --- | --- | --- |
| GAIA | HF `sayan1101/gaia_filtered_text_only` (public mirror; the official gated copy needs terms) | 357 | `scored` |
| SWE-bench | HF `SWE-bench/SWE-bench_Verified` (official test split) | 500 | `record` |
| Terminal-Bench | `laude-institute/terminal-bench` → `original-tasks/*/task.yaml` | 240 | `record` |
| BFCL | `ShishirPatil/gorilla` → `bfcl_eval/data/BFCL_v4_*.json` | 3741 | `record` |
| τ-bench | `sierra-research/tau-bench` → `tau_bench/envs/*/tasks.py` | 165 | `record` |
| WebArena | `web-arena-x/webarena` → `config_files/*.json` | 812 | `record` |
| VisualWebArena | `web-arena-x/visualwebarena` → `config_files/**/*.json` | 815 | `record` |
| OSWorld | `xlang-ai/OSWorld` → `evaluation_examples/examples/*/*.json` | 368 | `record` |
| AndroidWorld | `google-research/android_world` → `android_world/task_metadata.json` | 116 | `record` |
| TheAgentCompany | `TheAgentCompany/TheAgentCompany` → `workspaces/tasks/*/task.md` | 175 | `record` |
| AgentDojo | `ethz-spylab/agentdojo` → `default_suites/*/*/user_tasks.py` | 52 | `record` |
| MLE-bench | `openai/mle-bench` → `mlebench/competitions/*/description.md` | 82 | `record` |

Repository sources use a sparse `git` checkout with gitignore-style patterns, so
only the task files are fetched (no model weights, images or VM bundles). The
checkout is cached under `<data-dir>/datasets/<benchmark>` and reused on the next
import; a missing `git` binary produces an explicit error instead of a partial
task set.

`scored` tasks are graded by the deterministic reply scorer. `record` tasks (the
execution-type suites whose verdict needs the benchmark's own harness) are
imported and tracked, but they are reported as "recorded" and stay out of the
leaderboard pass rate instead of being guessed at. Catalogs with no public
machine-readable corpus answer 422 with the official URL and the import hint;
nothing else is downloaded.

The catalog exposes this per benchmark as `dataset_label`, `dataset_mode`,
`dataset_license` and `dataset_note`, so the UI can show where each task set
comes from and what a download would do.

A run only evaluates part of a task set. `POST /benchmarks/{benchmark_id}/runs`
takes `limit` (how many tasks of the selected benchmark, newest-first order of
the file) and the UI offers "前 N 条" or "全部 N 条"; the response reports the
`task_count` actually queued. Runs are capped at 2000 evaluations per request
(`task_count x targets`).

Installed task sets are stored below
`OPENTALOS_EVAL_DATA_DIR/benchmarks/<benchmark-id>/tasks.jsonl` and are synced
into the task library when the service starts, so restart a running service
after a CLI installation. `/eval` shows the benchmark leaderboard, complete
catalog and local installation status; custom tasks remain available at
`/eval?scope=custom`.

The leaderboard selects one benchmark, evaluates the same task set across one
or more `opentalos` and `external` targets, and uses only each target's latest
run for each task. Ranking is by pass rate, then average latency. The results
also expose task count, pass/fail count, token usage and the latest run time.

Every benchmark declares both supported target kinds:

```json
{
  "target": {
    "kind": "opentalos",
    "target_id": "opentalos",
    "agent_id": null
  }
}
```

```json
{
  "target": {
    "kind": "external",
    "target_id": "codex",
    "agent_id": "codex",
    "command": ["codex", "exec", "{prompt}"]
  }
}
```

Both targets enter the same Inspect AI run, isolated workspace, reply/tool
scoring and final-state assertions. An external command runs with the workspace
as its working directory. `{prompt}` and `{workspace}` placeholders are
substituted; when `{prompt}` is absent, the rendered prompt is sent on stdin.
External command presets can be configured with:

```text
AGENTEVAL_EXTERNAL_CODEX_COMMAND
AGENTEVAL_EXTERNAL_CLAUDE_COMMAND
AGENTEVAL_EXTERNAL_PI_COMMAND
AGENTEVAL_EXTERNAL_DSH_COMMAND
AGENTEVAL_EXTERNAL_AGENT_COMMAND
```

## Workspace and final-state assertions

Every run gets a disposable temporary workspace. `{workspace}` in a user turn is
replaced with its absolute path. If fixtures or assertions are present and the
placeholder is omitted, the path is appended to the final turn.

```json
{
  "workspace": {
    "files": [{"path": "input.txt", "content": "seed"}],
    "databases": [{
      "path": "state.db",
      "setup_sql": ["CREATE TABLE tasks (id TEXT, status TEXT)"]
    }]
  },
  "final_state": {
    "files": [{
      "path": "result.txt",
      "exists": true,
      "contains": ["DONE"],
      "not_contains": ["ERROR"]
    }],
    "databases": [{
      "path": "state.db",
      "query": "SELECT id, status FROM tasks ORDER BY id",
      "expected_rows": [{"id": "1", "status": "done"}]
    }],
    "pages": [{
      "url": "http://127.0.0.1:5173/",
      "status": 200,
      "title_contains": "Task complete",
      "contains": ["DONE"],
      "not_contains": ["ERROR"]
    }]
  }
}
```

Database queries are restricted to one read-only `SELECT` or `WITH` statement
and execute through SQLite `mode=ro`. Page URLs are restricted to `localhost`,
`127.0.0.1`, or `::1`. The built-in OpenTalos tools may not expose arbitrary
workspace paths unless an MCP or external agent with filesystem tools is used.

Evaluation is a headless process. Before importing Inspect AI it installs a
no-op `readline` compatibility module if no module is loaded yet; this avoids
interactive console dependencies in desktop and worker environments.

## Timeouts, answer verification and failure labels

Budget resolution order, applied on every run
(`agenteval/policy.py`):

1. `target.timeout_seconds` - per-target override (0 < s <= 3600),
2. the task's own `timeout_seconds`,
3. raised to the GAIA level floor when the imported task is behind it:
   level 1 = 300s, level 2 = 600s, level 3 = 900s.

So a GAIA task set imported with a flat 300s budget still gets 600/900s at run
time, and a slow target can be given more (or less) wall clock without patching
the task file:

```json
{
  "target": {
    "kind": "external",
    "target_id": "pi",
    "command": ["pi", "-p", "{prompt}"],
    "timeout_seconds": 900
  }
}
```

The resolved budget is stored in `manifest.timeout_seconds`, and a deadline hit
sets `result.timed_out = true` while keeping whatever the target had already
written to stdout (the process is killed, not the evidence). A timed-out run is
still a failed run, but its partial reply is preserved in the report and in the
failure list.

GAIA level 1 tasks additionally carry `answer_policy: verify-with-tools`: the
directive appended to the final turn requires a tool lookup and a cited value
before answering, because a single-fact question is exactly where a model is
tempted to guess. `tool_score.verification_missing` records whether the run
actually used a tool; it is diagnostic only unless hard enforcement is enabled
with:

```text
AGENTEVAL_REQUIRE_TOOL_EVIDENCE=1
```

Failure reporting separates the failure *mode* from the failure *reason*, both
in `/benchmarks/{id}/failures` and on the leaderboard:

| kind | meaning |
| --- | --- |
| `timeout` | killed at the deadline - more time might have passed it |
| `error` | crashed or could not start |
| `incorrect` | finished inside the budget with a wrong answer |

The leaderboard exposes `timeouts`, `incorrect`, `errors` and `timeout_rate`
next to `pass_rate`, so a slow agent is never scored as a wrong one.

## Benchmark adapter contract

Public benchmark adapters must emit normalized `EvalTask` JSONL as documented
in `ci/BENCHMARK_ADAPTER.md`. The adapter owns official repository, container,
emulator, browser and license setup. PR smoke and nightly entry points are
provided in `scripts/ci.sh`.
