"""Local session list joins ledger usage (011 FR-001..FR-005)."""

from __future__ import annotations

from conftest import write_codex_session

from agent_platform.sessions import LocalSessionService
from gateway.request_log import GatewayRequestLog

SESSION_ID = "11111111-1111-1111-1111-111111111111"


def _ledger_row(row_id: str, *, client_name: str, session_id: str, tokens: int) -> dict:
    return {
        "id": row_id,
        "created_at": "2026-12-07T10:00:00.000000",
        "model_requested": "gpt-4o",
        "model_resolved": "gpt-4o",
        "provider": "openai",
        "account_name": client_name,
        "client_name": client_name,
        "session_id": session_id,
        "duration_ms": 1000,
        "input_tokens": tokens,
        "output_tokens": 0,
        "cached_tokens": 500,
        "cache_write_tokens": 0,
        "cost_usd": 0.01,
    }


async def _list(api) -> dict:
    response = await api.client.get("/api/local-sessions")
    assert response.status_code == 200
    return response.json()


async def test_session_token_is_joined_from_the_ledger(local_sessions_api) -> None:
    write_codex_session(local_sessions_api.home, SESSION_ID)
    local_sessions_api.log.import_session_usage(
        [_ledger_row("r1", client_name="Codex", session_id=SESSION_ID, tokens=150)]
    )

    payload = await _list(local_sessions_api)

    session = payload["sessions"][0]
    assert session["tokens"] == 150  # cache reads are excluded
    assert session["tokens_missing"] is False


async def test_session_without_usage_reports_unknown(local_sessions_api) -> None:
    write_codex_session(local_sessions_api.home, SESSION_ID)

    payload = await _list(local_sessions_api)

    session = payload["sessions"][0]
    assert session["tokens"] is None
    assert session["tokens_missing"] is True


async def test_other_agents_usage_does_not_leak(local_sessions_api) -> None:
    write_codex_session(local_sessions_api.home, SESSION_ID)
    local_sessions_api.log.import_session_usage(
        [
            _ledger_row("r1", client_name="Pi", session_id=SESSION_ID, tokens=999),
            _ledger_row("r2", client_name="Codex", session_id=SESSION_ID, tokens=150),
        ]
    )

    payload = await _list(local_sessions_api)

    assert payload["sessions"][0]["tokens"] == 150


async def test_source_filter_keeps_tokens(local_sessions_api) -> None:
    write_codex_session(local_sessions_api.home, SESSION_ID)
    local_sessions_api.log.import_session_usage(
        [_ledger_row("r1", client_name="Codex", session_id=SESSION_ID, tokens=42)]
    )

    response = await local_sessions_api.client.get("/api/local-sessions", params={"source": "codex"})

    assert response.json()["sessions"][0]["tokens"] == 42


async def test_create_app_wires_the_ledger_into_local_sessions(tmp_path, scripted_client, monkeypatch) -> None:
    """Regression: main.py must hand the usage ledger to the router."""
    import httpx
    from db import ChatStore
    from main import create_app
    from runtime import ChatRuntime

    monkeypatch.setenv("OPENTALOS_DATA_DIR", str(tmp_path / "data"))
    home = tmp_path / "home"
    home.mkdir()
    write_codex_session(home, SESSION_ID)

    db_path = tmp_path / "chat.db"
    GatewayRequestLog(db_path).import_session_usage(
        [_ledger_row("r1", client_name="Codex", session_id=SESSION_ID, tokens=150)]
    )
    runtime = ChatRuntime(ChatStore(db_path), trace_dir=tmp_path / "traces")
    app = create_app(
        runtime,
        eval_cases_path=tmp_path / "eval_cases.json",
        local_session_service=LocalSessionService(
            home, cache_path=tmp_path / "session-metadata.json"
        ),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        payload = (await client.get("/api/local-sessions")).json()

    assert payload["sessions"][0]["tokens"] == 150
