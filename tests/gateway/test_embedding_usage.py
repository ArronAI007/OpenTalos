"""Embedding ledger schema/filter/report/CSV tests (021 US5)."""

from __future__ import annotations

import csv
import io
from pathlib import Path

from gateway.request_log import GatewayRequestLog


def _row(log: GatewayRequestLog, *, rid: str, model: str, protocol: str, tenant: str,
         key: str, estimated: bool = False, input_tokens: int = 5, status: str = "ok"):
    log.start(
        model_requested=model, stream=False, client="127.0.0.1", client_name="api",
        request_id=rid, protocol=protocol, tenant_id=tenant, key_id=key,
    )
    log.finish(
        rid, status=status, model_resolved=model, provider="openai", account_name="Primary",
        http_status=200 if status == "ok" else 502, duration_ms=10,
        input_tokens=input_tokens, output_tokens=0, cost_usd=0.00001, cost_currency="USD",
        usage_estimated=estimated, billable=1 if status == "ok" else 0,
    )


def test_embedding_ledger_fields_filters_reports_and_csv(tmp_path: Path) -> None:
    log = GatewayRequestLog(tmp_path / "ledger.db")
    _row(log, rid="e1", model="text-embedding-3-small", protocol="openai-embeddings",
         tenant="t1", key="k1", estimated=True, input_tokens=7)
    _row(log, rid="e2", model="text-embedding-3-small", protocol="openai-embeddings",
         tenant="t2", key="k2", input_tokens=3, status="error")
    _row(log, rid="c1", model="gpt-4o", protocol="openai-chat", tenant="t1", key="k1",
         input_tokens=11)
    row = log.get("e1")
    assert row["protocol"] == "openai-embeddings"
    assert row["tenant_id"] == "t1" and row["key_id"] == "k1"
    assert row["usage_estimated"] is True and row["output_tokens"] == 0
    assert row["total_tokens"] == 7
    page = log.query_requests(protocol="openai-embeddings", tenant_id="t1", key_id="k1")
    assert page["total"] == 1 and page["requests"][0]["id"] == "e1"
    report = log.usage_report(
        status=None, protocol="openai-embeddings", tenant_id="t1", key_id="k1",
    )
    assert report["summary"]["requests"] == 1
    assert report["summary"]["input_tokens"] == 7
    assert report["summary"]["output_tokens"] == 0
    assert report["summary"]["unpriced_requests"] == 0
    # protocol/tenant/key filters bypass old rollup and return consistent results
    full = log.usage_report(protocol="openai-chat")
    assert full["summary"]["requests"] == 1
    text = log.export_csv(protocol="openai-embeddings", tenant_id="t2")
    lines = text.strip().splitlines()
    assert len(lines) == 2
    rows = list(csv.DictReader(io.StringIO(text)))
    assert rows[0]["id"] == "e2" and rows[0]["protocol"] == "openai-embeddings"
    assert rows[0]["usage_estimated"] == "0" and rows[0]["tenant_id"] == "t2"
    assert rows[0]["key_id"] == "k2"
    assert "e1" not in text
