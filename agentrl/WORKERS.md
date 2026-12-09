# AgentRL remote worker contract

The AgentRL control plane is deliberately lightweight. GPU training runs in a separate
`verl` or AReaL worker and is selected per job.

## Agent Lightning capture proxy

The built-in Agent Lightning adapter uses an OpenAI-compatible transparent proxy. Existing
harnesses only need to point their model base URL at the proxy; the proxy forwards requests
and streaming responses unchanged while grouping successful completions into canonical
episodes.

Install its optional client dependency and start one proxy per capture run:

```bash
uv sync --directory agentrl --extra capture-proxy

AGENTRL_CAPTURE_RUN_ID=<capture-run-id> \
AGENTRL_CONTROL_PLANE_URL=http://127.0.0.1:8420 \
AGENTRL_UPSTREAM_BASE_URL=http://127.0.0.1:8000/v1 \
AGENTRL_TOKENIZER_URL=http://127.0.0.1:8000 \
uv run --directory agentrl python -m capture_proxy
```

The harness should use `http://127.0.0.1:8423/v1` as its OpenAI base URL. Exact prompt token
IDs are taken from an `X-AgentRL-Prompt-Token-IDs` JSON header or upstream
`prompt_token_ids`; when absent, the proxy calls the vLLM-compatible `/tokenize` endpoint.
Completion token IDs come from an upstream `token_ids` extension or are tokenized once.

Useful correlation headers:

| Header | Purpose |
|---|---|
| `X-AgentRL-Session-ID` | Groups all model calls for one episode. |
| `X-AgentRL-Task-ID` | Canonical task identity. |
| `X-AgentRL-Agent-ID` | Harness or agent identity. |
| `X-AgentRL-Step-Index` | Explicit trace step ordering. |
| `X-AgentRL-Prompt-Token-IDs` | Exact prompt IDs as a JSON integer array. |
| `X-AgentRL-Tool-Name` | Tool associated with the step. |
| `X-AgentRL-Tool-Arguments` | Tool arguments retained with the step. |
| `X-AgentRL-Observation` | Tool result retained with the step. |

Finish and ingest the episode after the harness has computed its outcome:

```bash
curl -X POST http://127.0.0.1:8423/agentrl/sessions/finish \
  -H 'Content-Type: application/json' \
  -d '{
    "session_id": "my-session",
    "task_id": "task-1",
    "final_reward": 1.0,
    "status": "completed"
  }'
```

The control-plane adapter exposes the redacted start command and headers in each capture
run's manifest, so the desktop UI never needs provider credentials.

Configure workers in the control-plane environment:

```text
AGENTRL_VERL_WORKER_URL=http://127.0.0.1:8421
AGENTRL_AREAL_WORKER_URL=http://127.0.0.1:8422
```

Optional bearer tokens can be supplied through
`AGENTRL_VERL_WORKER_TOKEN` and `AGENTRL_AREAL_WORKER_TOKEN`.

## HTTP contract

### Submit

`POST /jobs`

```json
{
  "job_id": "opentalos-job-id",
  "dataset_path": "/shared/agentrl/datasets/<digest>.jsonl",
  "schema": "opentalos-agentrl-job-v1",
  "harness": "agent_lightning",
  "backend": "verl",
  "algorithm": "grpo",
  "model": "Qwen/Qwen3-0.6B",
  "dataset_id": "dataset-id",
  "dataset_digest": "sha256",
  "hyperparameters": {}
}
```

Response:

```json
{
  "id": "worker-job-id",
  "status": "queued"
}
```

### Status

`GET /jobs/{worker-job-id}`

```json
{
  "id": "worker-job-id",
  "status": "running",
  "metrics": {
    "reward": 0.72,
    "policy_lag": 0.03
  },
  "artifacts": []
}
```

Allowed statuses are `queued`, `running`, `completed`, `failed`, and `cancelled`.

### Cancel

`POST /jobs/{worker-job-id}/cancel`

The worker must stop the rollout/training process group and return the final status.

### Evaluation worker

Configure `AGENTRL_EVAL_WORKER_URL` and optional `AGENTRL_EVAL_WORKER_TOKEN`.

`POST /evals` receives the immutable dataset path/digest plus:

```json
{
  "schema": "opentalos-agentrl-eval-v1",
  "evaluation_id": "control-plane-eval-id",
  "dataset_path": "/shared/agentrl/datasets/<digest>.jsonl",
  "dataset_digest": "sha256",
  "harness": "agent_lightning",
  "training_job_id": "completed-training-job-id",
  "baseline_model": "Qwen/Qwen3-0.6B",
  "candidate_model": null,
  "artifacts": [
    {"name": "policy", "path": "/shared/models/policy", "sha256": "sha256"}
  ]
}
```

The response follows the same `id` and `status` shape as a training job, with
`metrics`, `cases`, and `artifacts`. Status and cancel use
`GET /evals/{id}` and `POST /evals/{id}/cancel`.

## Requirements

- Use the immutable dataset path from the job manifest.
- Record the exact model revision and backend container image in metrics or artifacts.
- Return token-level metrics without re-tokenizing the canonical episodes.
- Preserve `policy_lag`, stale rollout ratio, queue depth, and environment failures for AReaL.
- Publish artifacts as at least `{ "name", "path", "sha256" }`.
- Never expose worker credentials or environment variables in status responses.

The desktop control plane does not install `torch`, `verl`, Ray, or AReaL. Hardware-specific
workers can run on Linux CUDA hosts, Kubernetes, or a remote GPU service.

## Included minimal workers

The repository includes the HTTP worker skeletons used by the control plane:

```bash
# Real verl command: the worker appends --dataset-path, --output-dir and
# --job-manifest, then reads <output-dir>/result.json.
AGENTRL_VERL_COMMAND="/opt/opentalos/run-verl" \
AGENTRL_VERL_WORKER_TOKEN=change-me \
uv run --directory agentrl python -m workers.verl_worker

# Explicit simulation for an end-to-end local smoke test.
AGENTRL_VERL_ALLOW_SIMULATION=1 \
uv run --directory agentrl python -m workers.verl_worker

AGENTRL_EVAL_COMMAND="/opt/opentalos/run-eval" \
AGENTRL_EVAL_WORKER_TOKEN=change-me \
uv run --directory agentrl python -m workers.eval_worker

# Explicit evaluation simulation.
AGENTRL_EVAL_ALLOW_SIMULATION=1 \
uv run --directory agentrl python -m workers.eval_worker
```

The verl worker validates the JSONL digest and every canonical Episode before launch. A real
training command must copy policy/model artifacts to its output directory or report them in
`result.json`. The evaluation worker follows the same contract with `--evaluation-manifest`
and accepts `result.json` containing `metrics`, `cases`, and `artifacts`.

Simulation artifacts are explicitly marked with `"simulated": true`; they are never presented
as trained policy weights.
