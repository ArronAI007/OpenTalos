import json
from pathlib import Path

from agent_platform.session_usage import SessionUsageScanner
from gateway.request_log import GatewayRequestLog


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n",
        encoding="utf-8",
    )


def _scanner_home(tmp_path: Path) -> Path:
    codex_id = "11111111-1111-1111-1111-111111111111"
    _write_jsonl(
        tmp_path / ".codex" / "sessions" / "2026" / "11" / "17" / f"rollout-2026-11-17T09-00-00-{codex_id}.jsonl",
        [
            {"type": "turn_context", "payload": {"turn_id": "turn-1", "model": "gpt-5"}},
            {
                "type": "event_msg",
                "timestamp": "2026-11-17T01:00:01Z",
                "payload": {
                    "type": "token_count",
                    "info": {
                        "last_token_usage": {
                            "input_tokens": 100,
                            "cached_input_tokens": 20,
                            "cache_write_input_tokens": 5,
                            "output_tokens": 10,
                            "reasoning_output_tokens": 2,
                        }
                    },
                },
            },
            {
                "type": "event_msg",
                "timestamp": "2026-11-17T01:00:02Z",
                "payload": {
                    "type": "token_count",
                    "info": {
                        "last_token_usage": {
                            "input_tokens": 200,
                            "cached_input_tokens": 50,
                            "cache_write_input_tokens": 0,
                            "output_tokens": 20,
                            "reasoning_output_tokens": 3,
                        }
                    },
                },
            },
        ],
    )
    claude_id = "22222222-2222-2222-2222-222222222222"
    _write_jsonl(
        tmp_path / ".claude" / "projects" / "-work" / f"{claude_id}.jsonl",
        [
            {
                "type": "assistant",
                "timestamp": "2026-11-17T02:00:00Z",
                "message": {
                    "id": "msg-1",
                    "model": "claude-sonnet-4",
                    "usage": {
                        "input_tokens": 10,
                        "cache_read_input_tokens": 20,
                        "cache_creation_input_tokens": 5,
                        "output_tokens": 30,
                        "output_tokens_details": {"thinking_tokens": 3},
                    },
                },
            },
            {
                "type": "assistant",
                "timestamp": "2026-11-17T02:00:00Z",
                "message": {
                    "id": "msg-1",
                    "model": "claude-sonnet-4",
                    "usage": {
                        "input_tokens": 10,
                        "cache_read_input_tokens": 20,
                        "cache_creation_input_tokens": 5,
                        "output_tokens": 30,
                    },
                },
            },
        ],
    )
    pi_id = "33333333-3333-3333-3333-333333333333"
    _write_jsonl(
        tmp_path / ".pi" / "agent" / "sessions" / "project" / f"2026-11-17T03-00-00_{pi_id}.jsonl",
        [
            {
                "type": "message",
                "id": "pi-msg-1",
                "timestamp": "2026-11-17T03:00:00Z",
                "message": {
                    "role": "assistant",
                    "model": "deepseek-chat",
                    "usage": {
                        "input": 10,
                        "output": 20,
                        "cacheRead": 5,
                        "cacheWrite": 2,
                        "reasoning": 1,
                        "cost": {"total": 0.5},
                    },
                },
            }
        ],
    )
    return tmp_path


def test_scanner_reads_codex_claude_and_pi(tmp_path: Path) -> None:
    rows = SessionUsageScanner(home=_scanner_home(tmp_path)).scan()

    assert len(rows) == 4
    assert {row["client_name"] for row in rows} == {"Codex", "Claude Code", "Pi"}
    codex = [row for row in rows if row["client_name"] == "Codex"]
    assert [row["input_tokens"] for row in codex] == [100, 200]
    assert codex[0]["cached_tokens"] == 20
    assert codex[0]["cache_write_tokens"] == 5
    claude = next(row for row in rows if row["client_name"] == "Claude Code")
    assert claude["input_tokens"] == 35
    assert claude["cached_tokens"] == 20
    assert claude["cache_write_tokens"] == 5
    pi = next(row for row in rows if row["client_name"] == "Pi")
    assert pi["input_tokens"] == 17
    assert pi["cost_usd"] == 0.5


def test_scanner_rows_import_idempotently(tmp_path: Path) -> None:
    rows = SessionUsageScanner(home=_scanner_home(tmp_path)).scan()
    log = GatewayRequestLog(tmp_path / "gateway.db")

    assert log.import_session_usage(rows) == 4
    assert log.import_session_usage(rows) == 0

    report = log.usage_report()
    assert report["summary"]["requests"] == 4
    assert report["summary"]["session_requests"] == 4
    assert report["summary"]["gateway_requests"] == 0
    listed = log.query_requests(limit=10)
    assert listed["total"] == 4
    assert {row["source"] for row in listed["requests"]} == {"session"}
