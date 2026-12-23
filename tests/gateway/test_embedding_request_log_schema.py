"""Gateway request ledger migration and new field tests (021 T005)."""

from __future__ import annotations

from pathlib import Path

from gateway.request_log import GatewayRequestLog


def test_ledger_new_columns_migration_and_legacy_rows(tmp_path: Path) -> None:
    db = tmp_path / "legacy.db"
    log = GatewayRequestLog(db)
    row = log.start(
        model_requested="m", stream=False, client="127.0.0.1", client_name="api",
        request_id="legacy", protocol="openai-embeddings", tenant_id="t1", key_id="k1",
    )
    assert row["protocol"] == "openai-embeddings"
    assert row["usage_estimated"] is False
    log.finish("legacy", status="ok", model_resolved="m", input_tokens=4, output_tokens=0,
               usage_estimated=True)
    stored = log.get("legacy")
    assert stored["protocol"] == "openai-embeddings"
    assert stored["tenant_id"] == "t1" and stored["key_id"] == "k1"
    assert stored["usage_estimated"] is True
    assert stored["output_tokens"] == 0 and stored["total_tokens"] == 4
    # reopen is idempotent and old rows keep defaults
    again = GatewayRequestLog(db)
    with again._connect() as connection:
        connection.execute(
            "INSERT INTO gateway_requests (id, created_at, model_requested, stream, status)"
            " VALUES ('old', '2026-01-01T00:00:00', 'old-model', 0, 'ok')"
        )
    old = again.get("old")
    assert old["protocol"] is None and old["tenant_id"] is None and old["usage_estimated"] is False
