from pathlib import Path

from starlette.requests import Request

from apps.gateway.main import _correlation
from gateway.request_log import GatewayRequestLog


def _request(headers: dict[str, str]) -> Request:
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/v1/chat/completions",
            "headers": [(key.encode(), value.encode()) for key, value in headers.items()],
        }
    )


def test_correlation_headers_are_parsed_and_bounded() -> None:
    values = _correlation(
        _request(
            {
                "x-opentalos-session-id": "session-1",
                "x-opentalos-turn-id": "turn-1",
                "x-opentalos-agent-run-id": "run-1",
                "x-opentalos-parent-request-id": "parent-1",
                "x-opentalos-attempt": "2",
                "x-opentalos-session-id-extra": "ignored",
            }
        )
    )
    assert values == {
        "session_id": "session-1",
        "turn_id": "turn-1",
        "agent_run_id": "run-1",
        "parent_request_id": "parent-1",
        "attempt": "2",
    }
    assert _correlation(
        _request({"x-opentalos-session-id": "x" * 129})
    ) == {}
    assert _correlation(_request({"x-opentalos-attempt": "0"})) == {}


def test_standalone_request_records_no_session(tmp_path: Path) -> None:
    log = GatewayRequestLog(tmp_path / "gateway.db")
    row = log.start(model_requested="gpt", stream=False, client="external")
    log.finish(row["id"], status="ok")
    stored = log.get(row["id"])
    assert stored["session_id"] is None
    assert stored["turn_id"] is None
    assert stored["agent_run_id"] is None
    assert stored["attempt"] == 1
