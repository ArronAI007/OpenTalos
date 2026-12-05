from pathlib import Path

from agent_runtime.schema import ensure_schema
from storage.sqlite import connect


def test_session_schema_creates_required_tables(tmp_path: Path) -> None:
    path = tmp_path / "runtime.db"
    ensure_schema(path)
    connection = connect(path)
    try:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
    finally:
        connection.close()
    assert {
        "agent_sessions",
        "session_turns",
        "session_events",
        "session_usage",
        "session_capability_policies",
        "agent_runs",
    } <= tables


def test_session_schema_is_idempotent(tmp_path: Path) -> None:
    path = tmp_path / "runtime.db"
    ensure_schema(path)
    ensure_schema(path)
    connection = connect(path)
    try:
        assert connection.execute(
            "SELECT COUNT(*) FROM session_events"
        ).fetchone()[0] == 0
    finally:
        connection.close()
