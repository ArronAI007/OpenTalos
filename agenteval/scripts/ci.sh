#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

MODE="${1:-pr}"
case "$MODE" in
  pr | nightly | benchmark) ;;
  *)
    echo "usage: $0 [pr|nightly|benchmark]" >&2
    exit 2
    ;;
esac

export UV_CACHE_DIR="${UV_CACHE_DIR:-/tmp/opentalos-agent-eval-uv-cache}"

run_agent_eval_tests() {
  uv run --directory agenteval --extra inspect \
    pytest -p no:capture -q
}

run_smoke() {
  uv run --directory agenteval --extra inspect \
    python scripts/run_pr_smoke.py
}

run_nightly_checks() {
  .venv/bin/python -m pytest -p no:capture -q \
    tests/apps/desktop/test_config.py \
    tests/apps/desktop/test_supervisor.py \
    tests/apps/desktop/test_controller.py
  agentrl/.venv/bin/python -m pytest -p no:capture -q \
    --rootdir agentrl agentrl/tests
  apps/web/node_modules/.bin/tsc --noEmit -p apps/web/tsconfig.json
  .venv/bin/python scripts/check_i18n_coverage.py
}

run_benchmarks() {
  if [[ -z "${AGENTEVAL_BENCHMARK_COMMAND:-}" ]]; then
    echo "AGENTEVAL_BENCHMARK_COMMAND is not set; no public benchmark adapter configured"
    return 0
  fi
  benchmark_args=(
    --suite "${AGENTEVAL_BENCHMARK_SUITE:-public}"
    --base-url "${OPENTALOS_EVAL_BASE_URL:-http://127.0.0.1:8400}"
    --output-dir .data/benchmarks
    --limit "${AGENTEVAL_BENCHMARK_LIMIT:-20}"
  )
  if [[ -n "${AGENTEVAL_BENCHMARK_DATA:-}" ]]; then
    benchmark_args+=(--dataset "$AGENTEVAL_BENCHMARK_DATA")
  fi
  uv run --directory agenteval --extra inspect \
    python scripts/run_benchmark_suite.py \
    "${benchmark_args[@]}"
}

run_agent_eval_tests
run_smoke

if [[ "$MODE" = "nightly" ]]; then
  run_nightly_checks
  run_benchmarks
elif [[ "$MODE" = "benchmark" ]]; then
  run_benchmarks
fi
