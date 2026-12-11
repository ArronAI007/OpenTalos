# Public Benchmark Adapter Contract

Public benchmark projects own their datasets, repositories, containers, and
licenses. The evaluation workflow therefore runs a small caller-selected
adapter rather than downloading or executing benchmark code implicitly.

The service ships a built-in catalog for GAIA, SWE-bench, Terminal-Bench,
BFCL, τ-bench, WebArena, VisualWebArena, OSWorld, AndroidWorld,
The AgentCompany, AgentDojo and MLE-bench. "Built in" means the source,
environment, scoring and adapter contract are available without a download;
official data and heavyweight environments remain owned by their projects.

The adapter command receives:

```text
--dataset <path>
--output-dir <directory>
--limit <count>
```

It must write `<directory>/tasks.jsonl`, one normalized `EvalTask` JSON object
per line. Task IDs must be unique. Workspace fixtures and final-state checks use
the same schema accepted by the local service.

`ci/normalized_adapter.py` is a reference adapter for a dataset that has already
been converted to `EvalTask` JSONL.

Install a normalized task set:

```bash
uv run opentalos-eval benchmarks install \
  --benchmark gaia \
  --dataset /data/gaia/validation.tasks.jsonl
```

Every catalog entry supports both `opentalos` and `external` evaluation targets.
The public evaluation service applies the target to the same Inspect AI
evaluation engine, workspace lifecycle, deterministic score and report schema.

## Workflow variables

Set these repository Actions variables before using the manual
`public-benchmark` job:

- `AGENTEVAL_BENCHMARK_COMMAND`: trusted adapter command
- `AGENTEVAL_BENCHMARK_DATA`: dataset path available on the runner
- `AGENTEVAL_BENCHMARK_LIMIT`: optional task limit
- `OPENTALOS_EVAL_BASE_URL`: reachable OpenTalos API used for evaluation

## Suggested public suites

- SWE-bench / Terminal-Bench adapters should preserve repository or container
  setup in `workspace` and expose test outcomes through deterministic file and
  SQLite checks where possible.
- WebArena adapters should seed a local WebArena instance and use loopback URL,
  title and body assertions.
- τ-bench adapters should expand scripted user turns into `turns` and encode
  required tools and policy outcomes in `expected_tools` and `final_state`.

Benchmark data is intentionally not vendored. This avoids license drift,
dataset contamination, and silent network downloads in CI. The built-in catalog
is always complete; installation status and task counts are reported separately
for each benchmark.
