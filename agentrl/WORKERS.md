# AgentRL remote worker contract

The AgentRL control plane is deliberately lightweight. GPU training runs in a separate
`verl` or AReaL worker and is selected per job.

## Native Agent Lightning SDK

Agent Lightning v1 uses a Gateway, Rollout Controller and verl Trainer. Install the native
package into the harness/control-plane environment:

```bash
uv sync --directory agentrl --extra native-harness
```

The adapter ships `integrations/agentlightning_hooks.py`, a real
`agentlightning.hooks.RolloutHooks` implementation. Configure its path in the native Trainer:

```yaml
agentlightning:
  hooks: /absolute/path/to/agentrl/integrations/agentlightning_hooks.py
  agl_base_url: http://127.0.0.1:8080
```

Set these variables where the native trainer/controller runs:

```text
AGENTRL_EPISODE_ENDPOINT=http://control-plane:8420/capture-runs/<id>/episodes
AGENTRL_AGENT_ID=opentalos
```

`on_succeeded` converts native `model_request` and `reward` events into canonical token-aligned
episodes. No re-tokenization is performed. `AGENTRL_AGENTLIGHTNING_NATIVE=1` tells a lightweight
desktop control plane that the native SDK is available on a remote harness host.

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

## Native rLLM SDK

rLLM exposes `AgentFlow -> Episode/Trajectory/Step`. The shipped
`OpenTalosRLLMFlow` wraps an existing AgentFlow and reports its native Episode without
changing the flow's model gateway or tool behavior:

```python
from integrations.rllm_bridge import OpenTalosRLLMFlow

agent_flow = OpenTalosRLLMFlow(MyProductionFlow())
```

Install rLLM using its official repository and put `agentrl/` on `PYTHONPATH`:

```bash
uv pip install "rllm[verl] @ git+https://github.com/rllm-org/rllm.git"
export PYTHONPATH=/path/to/OpenTalos/agentrl:$PYTHONPATH
export AGENTRL_EPISODE_ENDPOINT=http://control-plane:8420/capture-runs/<id>/episodes
export AGENTRL_AGENT_ID=opentalos
```

The wrapper supports both `run` and `arun`, delegates `needs_env`/sandbox setup, and converts
rLLM `prompt_ids`, `response_ids`, logprobs, rewards, trajectories and termination metadata.
Use `AGENTRL_RLLM_NATIVE=1` when the SDK is installed only on a remote harness host.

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

Before launching GPU work, run the backend preflight:

```bash
uv run --directory agentrl python -m workers.preflight --backend verl
uv run --directory agentrl python -m workers.preflight --backend areal
```

The command exits non-zero unless an accelerator, PyTorch CUDA support and the selected backend
package are present.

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

# AReaL: use the shipped canonical-dataset entrypoint with an operator-supplied
# AReaL GRPO config. It converts task messages/answers, launches PPOTrainer,
# writes result.json and exposes a checkpoint directory as an artifact.
AGENTRL_AREAL_CONFIG=/shared/areal/grpo.yaml \
AGENTRL_AREAL_WORKER_TOKEN=change-me \
uv run --directory agentrl python -m workers.areal_worker

# Or launch any existing AReaL experiment script through the same worker API.
AGENTRL_AREAL_COMMAND="/opt/opentalos/run-areal" \
AGENTRL_AREAL_WORKER_TOKEN=change-me \
uv run --directory agentrl python -m workers.areal_worker
```

The verl worker validates the JSONL digest and every canonical Episode before launch. A real
training command must copy policy/model artifacts to its output directory or report them in
`result.json`. The evaluation worker follows the same contract with `--evaluation-manifest`
and accepts `result.json` containing `metrics`, `cases`, and `artifacts`.

The AReaL worker uses the same contract. Its built-in entrypoint requires canonical episodes
to retain task messages and answer/ground-truth metadata, which the native Agent Lightning and
rLLM bridges preserve. It reports `policy_lag`, stale rollout ratio, queue depth and
environment failures alongside the policy checkpoint.

Simulation artifacts are explicitly marked with `"simulated": true`; they are never presented
as trained policy weights.

## Quality gates and model publication

Release policy is implemented after regression evaluation: minimum delta, minimum pass rate,
maximum regression cases, minimum case count and an explicit simulated-result opt-in. A
completed evaluation receives a persisted gate result. Approval/publication is refused unless
that gate passes.

Successful publication requires a non-simulated training artifact with a path and SHA-256, or a
checkpoint directory that the registry can package deterministically. See
[`RELEASES.md`](RELEASES.md) for the local/Hugging Face registry, Ed25519 signatures, immutable
release directories, channel pointers and rollback behavior.
