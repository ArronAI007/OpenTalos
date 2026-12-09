from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from agenteval.domain import EvalTask


_SCRIPT = Path(__file__).parents[1] / "scripts" / "run_benchmark_suite.py"
_SPEC = importlib.util.spec_from_file_location("run_benchmark_suite", _SCRIPT)
assert _SPEC and _SPEC.loader
_MODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MODULE)


def _line(task_id: str) -> str:
    return EvalTask.model_validate(
        {
            "id": task_id,
            "name": task_id,
            "turns": [{"content": "hello"}],
        }
    ).model_dump_json()


def test_benchmark_loader_limits_and_preserves_order(tmp_path: Path) -> None:
    path = tmp_path / "tasks.jsonl"
    path.write_text(
        "\n".join((_line("one"), "", _line("two"), _line("three"))) + "\n",
        encoding="utf-8",
    )

    tasks = _MODULE._load_tasks(path, limit=2)

    assert [task.id for task in tasks] == ["one", "two"]


def test_benchmark_loader_rejects_duplicate_ids(tmp_path: Path) -> None:
    path = tmp_path / "tasks.jsonl"
    path.write_text(_line("same") + "\n" + _line("same") + "\n", encoding="utf-8")

    with pytest.raises(SystemExit, match="duplicate task id"):
        _MODULE._load_tasks(path, limit=2)
