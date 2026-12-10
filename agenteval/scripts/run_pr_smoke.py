"""Run the end-to-end PR smoke for workspace, database, and page final state."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
import time
from pathlib import Path
from urllib.request import urlopen
from uuid import uuid4

import httpx
import uvicorn

from agenteval.domain import EvalTask
from agenteval.service import EvaluationService, ServiceSettings, create_app


def main() -> int:
    port = int(os.environ.get("OPENTALOS_EVAL_SMOKE_PORT", "18400"))
    upstream = f"http://127.0.0.1:{port}"
    server = uvicorn.Server(
        uvicorn.Config(
            "ci.fake_opentalos:app",
            host="127.0.0.1",
            port=port,
            log_level="warning",
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    _wait_healthy(f"{upstream}/health")

    data_dir = Path(os.environ.get("OPENTALOS_EVAL_SMOKE_DATA", ".data/pr-smoke"))
    trace_dir = data_dir / "inspect-logs"
    trace_dir.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("XDG_DATA_HOME", str(data_dir / "inspect-data"))
    os.environ.setdefault("INSPECT_TRACE_FILE", str(trace_dir / "trace.log"))
    settings = ServiceSettings(
        base_url=upstream,
        data_dir=data_dir,
        max_concurrency=1,
    )
    service = EvaluationService(settings)
    task = _smoke_task(port)
    result = None
    report = None
    try:
        service.store.create_task(task)
        app = create_app(service=service)
        transport = httpx.ASGITransport(app=app)

        async def run():
            nonlocal result
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://evaluation.test",
            ) as client:
                created = await client.post(
                    "/evaluation-runs",
                    json={"task_id": task.id},
                )
                created.raise_for_status()
                run_id = created.json()["id"]
                result = await service.wait(run_id)
                report = await client.get(f"/evaluation-runs/{run_id}/report")
                report.raise_for_status()
                return report.json()

        report = asyncio.run(run())
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        asyncio.run(service.aclose())

    passed = (
        result is not None
        and result["status"] == "completed"
        and report["score"]["passed"]
        and report["tool_score"]["passed"]
        and report["final_state_score"]["passed"]
    )
    print(
        json.dumps(
            {
                "passed": passed,
                "run_id": result["id"] if result else None,
                "status": result["status"] if result else "missing",
                "final_state_checks": (
                    report["final_state_score"]["checks"] if report else []
                ),
            },
            ensure_ascii=False,
        )
    )
    return 0 if passed else 1


def _smoke_task(port: int) -> EvalTask:
    return EvalTask.model_validate(
        {
            "id": f"pr-smoke-final-state-{uuid4().hex[:8]}",
            "name": "PR smoke final state",
            "turns": [
                {
                    "content": (
                        "Use the isolated workspace to create result.txt, update "
                        "state.db, and expose the local page."
                    )
                }
            ],
            "timeout_seconds": 30,
            "expected_reply": {"contains": ["SMOKE-OK"]},
            "expected_tools": {"max_calls": 0, "max_failures": 0},
            "workspace": {
                "databases": [
                    {
                        "path": "state.db",
                        "setup_sql": [
                            "CREATE TABLE tasks (id TEXT PRIMARY KEY, status TEXT NOT NULL)",
                            "INSERT INTO tasks VALUES ('smoke', 'pending')",
                        ],
                    }
                ]
            },
            "final_state": {
                "files": [{"path": "result.txt", "contains": ["SMOKE-OK"]}],
                "databases": [
                    {
                        "path": "state.db",
                        "query": "SELECT status FROM tasks WHERE id = 'smoke'",
                        "expected_rows": [{"status": "done"}],
                    }
                ],
                "pages": [
                    {
                        "url": f"http://127.0.0.1:{port}/page",
                        "title_contains": "OpenTalos Smoke",
                        "contains": ["ready"],
                    }
                ],
            },
        }
    )


def _wait_healthy(url: str, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError(f"fake OpenTalos did not become healthy: {url}")


if __name__ == "__main__":
    sys.exit(main())
