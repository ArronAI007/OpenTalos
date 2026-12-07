#!/usr/bin/env python3
"""Reproducible usage-report benchmark (55k ledger rows, dense one-hour window).

    .venv/bin/python scripts/bench_usage.py [--rows 55000] [--runs 5]

Prints p50/p95 for the ledger-level reports the usage page depends on. Use it
before/after changing aggregation queries; it is not part of the test suite.
"""

from __future__ import annotations

import argparse
import datetime
import random
import sys
import tempfile
import time
import uuid
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "packages"))

from gateway.request_log import GatewayRequestLog  # noqa: E402

MODELS = ["gpt-4o", "claude-sonnet-5", "deepseek-flash", "qwen3.8-max"]


def seed(log: GatewayRequestLog, rows: int) -> None:
    now = datetime.datetime.now().replace(microsecond=0)
    values = []
    for index in range(rows):
        created = (now - datetime.timedelta(minutes=55 - index * 55 / rows)).strftime(
            "%Y-%m-%dT%H:%M:%S.%f"
        )
        # One agent per session, like real logs (a session does not hop agents).
        values.append(
            (
                uuid.uuid4().hex, created, created, MODELS[index % 4], MODELS[index % 4],
                "openai", "primary", 1, "bench", f"client{(index // 20) % 5}", f"s-{index // 20}",
                None, None, None, 1, 1, "ok", 200, 1200, 300,
                random.randint(1, 500), random.randint(1, 200), random.randint(0, 1000),
                random.randint(0, 50), 0, None, 0.001, "USD",
                "session" if index % 2 else "gateway", None,
            )
        )
    with log._connect() as connection:
        connection.executemany(
            "INSERT INTO gateway_requests (id, created_at, finished_at, model_requested,"
            " model_resolved, provider, account_name, stream, client, client_name, session_id,"
            " turn_id, agent_run_id, parent_request_id, attempt, billable, status, http_status,"
            " duration_ms, ttft_ms, input_tokens, output_tokens, cached_tokens,"
            " cache_write_tokens, reasoning_tokens, context_window, cost_usd, cost_currency,"
            " source, reasoning_effort) VALUES (" + ",".join("?" * 30) + ")",
            values,
        )


def bench(label: str, call, runs: int, *, warmup: bool = True) -> None:
    if warmup:
        call()  # first call may build the rollups; measure steady state
    timings = []
    for _ in range(runs):
        started = time.perf_counter()
        call()
        timings.append((time.perf_counter() - started) * 1000)
    timings.sort()
    p50 = timings[len(timings) // 2]
    p95 = timings[min(len(timings) - 1, int(len(timings) * 0.95))]
    print(f"{label}: p50={p50:.0f}ms p95={p95:.0f}ms")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=55000)
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="opentalos-bench-") as temporary:
        log = GatewayRequestLog(Path(temporary) / "gateway.db")
        seed(log, args.rows)
        print(f"rows={args.rows}")
        started = time.perf_counter()
        log.ensure_rollups()
        print(f"rollup build: {(time.perf_counter() - started) * 1000:.0f}ms")
        bench("usage_report(all)", log.usage_report, args.runs)
        aligned_30d = (datetime.datetime.now() - datetime.timedelta(days=30)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        bench("usage_report(30d)", lambda: log.usage_report(
            start=aligned_30d.strftime("%Y-%m-%dT%H:%M:%S")
        ), args.runs)
        bench("query_requests(100)", lambda: log.query_requests(limit=100), args.runs)
        bench("session_usage_report(all)", log.session_usage_report, args.runs)
        bench("usage_summary", log.usage_summary, args.runs)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
