from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import httpx
import pytest

from agenteval.domain import (
    DatabaseExpectation,
    EvalTask,
    FileExpectation,
    FinalStateExpectation,
    PageExpectation,
)
from agenteval.workspace import Workspace


def _task() -> EvalTask:
    return EvalTask.model_validate(
        {
            "id": "workspace-smoke",
            "name": "workspace smoke",
            "turns": [{"content": "Work in {workspace} and create result.txt"}],
            "workspace": {
                "files": [{"path": "input.txt", "content": "seed"}],
                "databases": [
                    {
                        "path": "state.db",
                        "setup_sql": [
                            "CREATE TABLE tasks (id TEXT PRIMARY KEY, status TEXT NOT NULL)",
                            "INSERT INTO tasks VALUES ('t1', 'pending')",
                        ],
                    }
                ],
            },
            "final_state": {
                "files": [{"path": "input.txt", "contains": ["seed"]}],
                "databases": [
                    {
                        "path": "state.db",
                        "query": "SELECT id, status FROM tasks ORDER BY id",
                        "expected_rows": [{"id": "t1", "status": "pending"}],
                    }
                ],
                "pages": [
                    {
                        "url": "http://127.0.0.1:9999/",
                        "title_contains": "OpenTalos",
                        "contains": ["ready"],
                        "not_contains": ["error"],
                    }
                ],
            },
        }
    )


async def test_workspace_seeds_and_checks_files_database_and_page(tmp_path: Path) -> None:
    task = _task()
    with Workspace(task, root=tmp_path / "workspace") as workspace:
        rendered = workspace.render_turns()
        assert str(workspace.root) in rendered[0]
        assert (workspace.root / "input.txt").read_text() == "seed"
        with sqlite3.connect(workspace.root / "state.db") as connection:
            assert connection.execute("SELECT status FROM tasks").fetchone() == ("pending",)

        page_client = httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda _request: httpx.Response(
                    200,
                    text="<html><head><title>OpenTalos</title></head><body>ready</body></html>",
                )
            )
        )
        score = await workspace.evaluate(task.final_state, page_client=page_client)
        await page_client.aclose()

    assert score.passed is True
    assert [check.kind for check in score.checks] == ["file", "database", "page"]


async def test_workspace_reports_missing_file_and_mismatched_rows(tmp_path: Path) -> None:
    task = _task()
    expectation = FinalStateExpectation(
        files=[FileExpectation(path="missing.txt")],
        databases=[
            DatabaseExpectation(
                path="state.db",
                query="SELECT id FROM tasks ORDER BY id",
                expected_rows=[{"id": "other"}],
            )
        ],
    )
    with Workspace(task, root=tmp_path / "workspace") as workspace:
        score = await workspace.evaluate(expectation)

    assert score.passed is False
    assert all(check.passed is False for check in score.checks)


def test_workspace_auto_adds_path_when_fixture_has_no_placeholder(tmp_path: Path) -> None:
    task = EvalTask.model_validate(
        {
            "id": "auto-path",
            "name": "auto path",
            "turns": [{"content": "Create output"}],
            "workspace": {"files": [{"path": "input.txt", "content": "seed"}]},
            "final_state": {"files": [{"path": "input.txt"}]},
        }
    )
    with Workspace(task, root=tmp_path / "workspace") as workspace:
        rendered = workspace.render_turns()

    assert str(workspace.root) in rendered[-1]


def test_workspace_rejects_path_traversal_and_remote_pages() -> None:
    with pytest.raises(ValueError):
        FileExpectation(path="../secret.txt")
    with pytest.raises(ValueError):
        PageExpectation(url="https://example.com/")
    with pytest.raises(ValueError):
        DatabaseExpectation(path="state.db", query="DELETE FROM tasks")


async def test_file_expectation_sha256(tmp_path: Path) -> None:
    content = "expected"
    digest = hashlib.sha256(content.encode()).hexdigest()
    task = EvalTask.model_validate(
        {
            "id": "hash",
            "name": "hash",
            "turns": [{"content": "noop"}],
            "workspace": {"files": [{"path": "out.txt", "content": content}]},
            "final_state": {"files": [{"path": "out.txt", "sha256": digest}]},
        }
    )
    with Workspace(task, root=tmp_path / "workspace") as workspace:
        score = await workspace.evaluate(task.final_state)

    assert score.passed is True
