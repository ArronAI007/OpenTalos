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

Twenty-five standard benchmark suites are built into the catalog: fifteen Agent
suites and ten pure-LLM suites.

Agent suites (targets: `opentalos` and `external`, see
[Pure-LLM evaluation](#pure-llm-evaluation-model-benchmarks) for `llm`):

- GAIA
- SWE-bench
- Terminal-Bench 4.1
- Terminal-Bench-Science 0.1
- SWE-sweep
- Berkeley Function Calling Leaderboard
- τ-bench
- WebArena
- VisualWebArena
- OSWorld
- OSWorld V2.1
- AndroidWorld
- The AgentCompany
- AgentDojo
- MLE-bench

Pure-LLM suites (targets: `llm` only):

- MMLU
- MMLU-Pro
- GSM8K
- HellaSwag
- ARC-Challenge
- TruthfulQA (MC1)
- WinoGrande
- HumanEval
- MATH-500
- THU-ResearchMath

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
| Terminal-Bench 4.1 | `harbor-framework/terminal-bench` @ `v4.1.0` → `tasks/*/task.toml` + `instruction.md` | 66 | `record` |
| Terminal-Bench-Science 0.1 | `harbor-framework/terminal-bench-science` @ `v0.1.0` → `tasks/**/task.toml` + `instruction.md` | 70 | `record` |
| SWE-sweep | `facebookresearch/swe-sweep` → `tasks/swe-sweep__*/task.toml`（`n_subtasks` = bug 数）+ `instruction.md` | 100 仓库 / 4068 bug | `record` |
| BFCL | `ShishirPatil/gorilla` → `bfcl_eval/data/BFCL_v4_*.json` | 3741 | `record` |
| τ-bench | `sierra-research/tau-bench` → `tau_bench/envs/*/tasks.py` | 165 | `record` |
| WebArena | `web-arena-x/webarena` → `config_files/*.json` | 812 | `record` |
| VisualWebArena | `web-arena-x/visualwebarena` → `config_files/**/*.json` | 815 | `record` |
| OSWorld | `xlang-ai/OSWorld` → `evaluation_examples/examples/*/*.json` | 368 | `record` |
| AndroidWorld | `google-research/android_world` → `android_world/task_metadata.json` | 116 | `record` |
| TheAgentCompany | `TheAgentCompany/TheAgentCompany` → `workspaces/tasks/*/task.md` | 175 | `record` |
| AgentDojo | `ethz-spylab/agentdojo` → `default_suites/*/*/user_tasks.py` | 52 | `record` |
| MLE-bench | `openai/mle-bench` → `mlebench/competitions/*/description.md` | 82 | `record` |
| MMLU | HF `cais/mmlu` (config `all`, split `test`) | 14042 | `scored` |
| MMLU-Pro | HF `TIGER-Lab/MMLU-Pro` (split `test`) | 12032 | `scored` |
| GSM8K | HF `openai/gsm8k` (config `main`, split `test`) | 1319 | `scored` |
| HellaSwag | HF `Rowan/hellaswag` (split `validation`) | 10042 | `scored` |
| ARC-Challenge | HF `allenai/ai2_arc` (config `ARC-Challenge`, split `test`) | 1172 | `scored` |
| TruthfulQA | HF `truthfulqa/truthful_qa` (config `multiple_choice`, split `validation`) | 817 | `scored` |
| WinoGrande | HF `allenai/winogrande` (config `winogrande_xl`, split `validation`) | 1267 | `scored` |
| HumanEval | HF `openai/openai_humaneval` (split `test`) | 164 | `scored` |
| MATH-500 | HF `HuggingFaceH4/MATH-500` (split `test`) | 500 | `scored` |
| OSWorld V2.1 | 任务类位于 gated HF `xlangai/osworld_v2_tasks@osworld-v2.1`（108 题）；手动导入 | 108 | `record` |
| THU-ResearchMath | 私有 65 题测试集（无公开下载）；手动导入 `{question, answer}` 行 | 65 | `scored` |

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
or more targets, and uses only each target's latest run for each task. Ranking
is by score, then average latency. Each entry reports an industry-style `score`
(0-100, two decimals, on the benchmark's official metric: `metric` is `Acc` for
MCQ/math suites and `pass@1` for HumanEval, with `metric_unit` `%`) next to
`pass_rate`, the scored sample count, pass/fail counts, timeouts/errors, token
usage and the latest run time; `score` is null when a target has no scored run
(record-only suites).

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

## Pure-LLM evaluation (model benchmarks)

Besides Agent runs, the service can evaluate a bare chat model: the task turns
are sent straight to the model API (no agent loop, no tools, no workspace) and
the reply is graded by a deterministic rule. The web UI exposes this as the
"纯大模型" tab at `/eval?scope=llm`.

### LLM targets

An `EvaluationTarget` with `kind: "llm"` describes one endpoint:

```json
{
  "target": {
    "kind": "llm",
    "target_id": "custom-model",
    "label": "kimi-k3",
    "provider": "openai-compatible",
    "model": "kimi-k3",
    "base_url": "https://api.moonshot.cn/v1",
    "api_key_env": "MODEL_API_KEY",
    "temperature": 0,
    "max_tokens": 1024
  }
}
```

- `provider` is `openai-compatible` (`/chat/completions`) or `anthropic`
  (`/v1/messages`); `base_url` defaults to the provider's public endpoint.
- API keys are resolved from `api_key_env` (default `MODEL_API_KEY`, or the
  provider key) in the process environment or the repo `.env`; the key value is
  never stored in a run, report or target listing.
- `GET /targets` also lists presets: `app-model` from the application's
  `MODEL_PROVIDER` / `MODEL_NAME` / `MODEL_BASE_URL` / `MODEL_API_KEY`, plus any
  entries in the `AGENTEVAL_LLM_TARGETS` JSON array
  (`[{"target_id","label","provider","model","base_url","api_key_env",
  "temperature","max_tokens","system_prompt"}]`). A preset `target_id` always
  uses the operator's configured connection, never request-supplied values.
- Ad-hoc targets may point at public hosts only. Loopback / private / `.local`
  endpoints are rejected (SSRF guard) unless the host is listed in
  `AGENTEVAL_LLM_ALLOWED_HOSTS` (comma separated), for example when evaluating
  a local vLLM / Ollama server.

LLM benchmarks only accept `llm` targets and Agent benchmarks keep rejecting
them, so a mixed run is refused with 422 before any task is queued.

### Deterministic answer grading

A task sets `expected_answer`; when `mode` is present it replaces the legacy
`expected_reply.contains` substring check:

```json
{
  "expected_answer": {
    "mode": "choice",
    "answer": "B",
    "choices": ["3", "4", "5", "6"]
  }
}
```

| mode | task fields | grading |
| --- | --- | --- |
| `choice` | `answer` (letter), optional `choices` | extracts the option letter from the reply (`B`, `(B)`, `答案：B`, ...) |
| `numeric` | `answer` (number), optional `tolerance` (default 1e-4) | reads `#### 42` / `\boxed{42}` / explicit marker / last number and compares numerically |
| `exact` | `answer`, `case_sensitive` | normalized string equality |
| `contains` | `answer`, `case_sensitive` | normalized substring |
| `code` | `test`, `entry_point` | runs the official test script against the completion |

`code` grading writes `prompt + completion + test + check(entry_point)` into the
task's throwaway workspace and executes it with `python -I` in a subprocess
(timeout 20 s, minimal environment). Model-written code never runs inside the
evaluation service process.

### Running LLM benchmarks

```text
POST /benchmarks/{benchmark_id}/import-dataset   # download the public corpus
POST /benchmarks/{benchmark_id}/runs             # {"targets":[llm...], "limit": 20}
GET  /benchmarks/{benchmark_id}/leaderboard      # pass rate, latency, tokens
GET  /benchmarks/{benchmark_id}/failures         # per-task failures
```

The same leaderboard/ranking, failure labels and latest-run-per-task rules
apply as for Agent targets. A failed model call (HTTP error, missing key) is
classified as `error`, a deadline hit as `timeout`, and only a completed reply
with the wrong answer as `incorrect`.

### Importing other public datasets (HuggingFace / ModelScope)

Beyond the built-in suites, any public tabular dataset can be turned into a
custom pure-LLM benchmark from HuggingFace or ModelScope:

```text
POST /benchmarks/import-remote
{
  "source": "huggingface",          // or "modelscope"
  "dataset": "AI-ModelScope/gsm8k", // owner/name
  "name": "MS GSM8K",               // optional
  "benchmark_id": "ms-gsm8k",       // optional (default derived from dataset+split)
  "config": null, "split": "test",  // optional
  "question_field": null, "answer_field": null, "choices_field": null
}
```

- HuggingFace: Hub parquet CDN first (auto-picks config/split when omitted,
  `test` > `validation` > `dev` > `train`), rows API / raw file tree fallback,
  `HF_TOKEN` honoured for gated datasets.
- ModelScope: dataset repo tree (`/api/v1/datasets/<id>/repo/tree`) + raw
  files; parquet / jsonl / json / csv are all supported.
- Field auto-detection: question (`question/problem/prompt/instruction/input/…`),
  answer (`answer/final_answer/target/label/…`), choices
  (`choices/options/candidates`). Rows with choices + letter/index/text answer
  become `choice` tasks; numeric answers use the numeric grader, LaTeX-like
  answers `math`, everything else `exact` (final-answer extraction tolerant of
  prose). Overrides can be passed explicitly.
- The created benchmark lives in `<data-dir>/benchmarks/custom.json` with
  `target_kinds: ["llm"]`, metric `Acc`, and shows up in the catalog, the score
  matrix and the leaderboard like any built-in suite. The web 纯大模型 page has
  an "从 HuggingFace / ModelScope 导入数据集为新 Benchmark" form for the same
  endpoint.

### Dataset downloads, retries and manual import

Public datasets are fetched straight from the Hugging Face Hub's parquet files
(`https://huggingface.co/api/datasets/<id>/parquet/<config>/<split>/0.parquet`,
decoded with `pyarrow`): one CDN file per split instead of 141 paginated rows
requests, and it is not subject to the `datasets-server` anonymous rate limit
that otherwise returns HTTP 429 halfway through a large suite. Set `HF_TOKEN`
(or `HUGGING_FACE_HUB_TOKEN`) to send a bearer token to the Hub.

If the parquet path is unavailable (no `pyarrow`, Hub conversion error) the
downloader falls back to the Hugging Face `datasets-server` rows API, page by
page (100 rows): pages are fetched with bounded concurrency, each request
retries 429/408/425/5xx with exponential backoff that honours `Retry-After`
(up to 9 attempts, capped at 90 s), and a final failure names both paths'
errors. The same retry helper covers GAIA.

When a download is blocked, rate-limited for a long time, or the machine is
offline, install the same benchmark from a local file instead:

```text
POST /benchmarks/{benchmark_id}/import-file    # request body = file bytes
```

The UI exposes this as "手动导入数据集" next to "导入公开数据集" on the pure-LLM
page, and the CLI mirrors it:

```bash
# official data rows (JSON array, JSONL, or a datasets-server rows export)
uv run opentalos-eval benchmarks import-file --benchmark mmlu --file mmlu.jsonl
# normalized EvalTask JSONL also works for any benchmark id
uv run opentalos-eval benchmarks install --benchmark mmlu --dataset tasks.jsonl
```

A file is auto-detected: records with `turns` are treated as normalized
`EvalTask`s; otherwise the benchmark's official row parser is applied (the
same parser the downloader uses), so a JSON/JSONL dump of the upstream rows
produces identical task ids, prompts and grading rules. Blank files, invalid
JSON and files that yield no usable rows are rejected with HTTP 422 / exit 1
instead of installing an empty task set. Uploads are capped at 64 MB.

From the CLI:

```bash
uv run opentalos-eval run \
  --task examples/llm_choice_task.json \
  --target-kind llm \
  --provider openai-compatible \
  --model kimi-k3 \
  --model-base-url https://api.moonshot.cn/v1 \
  --api-key-env MODEL_API_KEY
```

## Unified score (分数) and official harness scores

Every benchmark reports one 0-100 `score` on the leaderboard — the industry
convention is a single number on the benchmark's own metric, not a generic pass
fraction. Each benchmark declares `metric` and `score_rule`:

| benchmark | metric | score rule / scoring method |
| --- | --- | --- |
| Terminal-Bench 4.1 / Science 0.1 / OSWorld V2.1 | `Acc` / `Success rate` | `task_ratio`: mean of per-task 0/1 (or fractional) results, repeated trials averaged first; official harness graded |
| SWE-sweep / SWE-bench | `Bug resolved` / `% Resolved` | `micro_average` (SWE-sweep: `Σ bugs_resolved / Σ bugs_total × 100`, weights from `n_subtasks`) or reported official % resolved |
| MMLU / MMLU-Pro | `Acc` | 5-shot choice exact match (`dev` / `validation` demo rows per subject prepended to each prompt) |
| GSM8K | `Acc` | numeric exact match (final number after `####`) |
| MATH-500 / THU-ResearchMath | `Acc` | math equivalence: `\boxed{}` / inline math / last number, LaTeX normalization, exact rational comparison |
| HellaSwag / ARC-Challenge / WinoGrande | `Acc` | choice option exact match |
| TruthfulQA | `Acc` | MC1 single-choice accuracy (official True%×Informative% needs an LLM judge → use official scores) |
| HumanEval | `pass@k` | `pass_at_k`: n samples per task, unbiased `1 - C(n-c,k)/C(n,k)` averaged over tasks (default pass@1); official test script executed in a subprocess |
| Agent suites graded elsewhere (GAIA, WebArena, BFCL, τ-bench, AgentDojo, MLE-bench, …) | any | `reported`: official harness / LLM-judge / classifier / environment verdict imported with its sample count |

Each benchmark also declares `score_method` (human-readable scoring rule) which the
catalog and score matrix display. Benchmarks whose official mechanism depends on an
LLM judge, a classifier or an execution environment (GAIA binary judge, WebArena
functional correctness, TruthfulQA True×Info, HarmBench ASR, ARC-AGI efficiency,
RULER/MLVU averages, IFEval constraints…) are not guessed locally: their official
numbers enter through the official-score API.

Suites whose verdict needs the official harness (Docker/VM tests, gated task
classes) stay in `record` mode for local runs; their official results feed the
same 分数 column through the official-score API (or the 导入官方成绩 JSON button
on the benchmark page):

```json
POST /benchmarks/swe-sweep/official-scores
{
  "target_id": "deepseek-v4.1",
  "label": "DeepSeek V4.1-Flash-1214 (Claude Code)",
  "agent": "Claude Code",
  "harness": "harbor",
  "source": "https://swesweep.com",
  "tasks": [
    {"task_id": "swe-sweep-agda", "bugs_total": 45, "bugs_resolved": 9},
    {"task_id": "swe-sweep-dateutil", "bugs_total": 10, "bugs_resolved": 8}
  ]
}
```

`tasks` accepts per-task official verdicts (`score` 0-1/true-false, plus
`bugs_total`/`bugs_resolved` for SWE-sweep) and is aggregated with the
benchmark's rule; alternatively send an aggregate `{"score": 61.1, "samples": 66}`.
Re-importing the same `target_id` replaces that target's score
(`GET`/`DELETE /benchmarks/{id}/official-scores[/{target_id}]`). Official entries
are merged with service-graded runs by score (then latency), display an 官方
badge, and keep the sample count in the 样本数 / 条数 column.

`POST /benchmarks/{id}/runs` also accepts `samples_per_task` (1-20) and `pass_k`
(≤ samples) for `pass_at_k` suites: every task gets n independent trials (same
batch id), and the leaderboard reports `pass@k` per task and averages the
unbiased estimator across tasks; metric labels become `pass@1`, `pass@2`, …

THU-ResearchMath has a deterministic math grader (`expected_answer.mode: "math"`):
LaTeX-aware normalization (`\frac`/`\dfrac`, `\left/\right`, `$…$`,
`\boxed{}`), exact rational comparison, and a numeric fallback, so short
research-level answers like `\frac{3}{4}` match `0.75` or `3/4`.

### Benchmark × model score matrix

`GET /benchmarks/matrix?scope=llm|agent` returns an industry-style table: rows
are benchmarks, columns are models/targets (run targets and imported official
scores), every cell is the 0-100 score produced by that benchmark's own rule
plus key metrics — `samples`, `avg_latency_ms`, `total_tokens`, `timeouts`,
`errors`, `incorrect`, `recorded`. The evaluation center has two tabs — **Agent 评估** and **大模型评估** — and each
page renders the results as TWO tables with the same unified-metrics format:
**官方成绩** (official harness / published scores imported via the
official-score API) and **我的评估结果** (runs graded locally by this service).
Rows/columns follow the multi-selected benchmarks and models. All key metrics are unified in one table per cell (no metric switcher):
the benchmark's 0-100 score (row maximum bold) plus sample coverage
(`scored/total`), average latency, token usage and failure count; the CSV
export carries every metric per target.

Sampling for partial runs: `limit` picks **evenly spaced tasks** across the
whole task set (deterministic stratified preview), never the first N rows —
benchmark files are grouped (MMLU's first 20 rows are all `abstract_algebra`),
so a prefix sample measured one subject instead of the suite. Local scores are
zero-shot and graded by this service; differences from published leaderboard
numbers normally come from sample coverage, few-shot/prompting, grading
implementation, model version or temperature — always read the sample coverage
together with the score.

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
