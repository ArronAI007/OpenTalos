from __future__ import annotations

from pathlib import Path

import pytest

from agenteval.domain import EvalTask, load_task


def test_smoke_task_parses() -> None:
    task = load_task(Path(__file__).parents[1] / "examples" / "smoke_task.json")

    assert task.id == "opentalos-smoke-answer"
    assert task.turns[0].content.startswith("请原样回复")
    assert task.expected_reply.contains == ["OPEN-TALOS-EVAL-OK"]


def test_task_rejects_blank_expectation() -> None:
    with pytest.raises(ValueError):
        EvalTask.model_validate(
            {
                "id": "bad",
                "name": "bad",
                "turns": [{"content": "hello"}],
                "expected_reply": {"contains": [" "]},
            }
        )


def test_task_rejects_unknown_schema_version() -> None:
    with pytest.raises(ValueError):
        EvalTask.model_validate(
            {
                "schema_version": 2,
                "id": "future",
                "name": "future",
                "turns": [{"content": "hello"}],
            }
        )
