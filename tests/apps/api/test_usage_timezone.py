"""Timezone bucketing for the usage report (015 T063)."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from model_platform.timezone_buckets import shift_report, validate_timezone


def test_buckets_shift_and_merge() -> None:
    report = {
        "hourly": [
            {"bucket": "2026-12-07T23", "requests": 1, "total_tokens": 10},
            {"bucket": "2026-12-08T00", "requests": 2, "total_tokens": 20},
        ],
        "daily": [{"bucket": "2026-12-07", "requests": 3, "total_tokens": 30}],
        "heatmap": [{"bucket": "2026-12-07", "requests": 3, "total_tokens": 30}],
    }
    shifted = shift_report(report, "Asia/Tokyo")
    assert shifted["hourly"][0]["bucket"] == "2026-12-08T08"
    assert [row["requests"] for row in shifted["hourly"]] == [1, 2]
    assert shifted["daily"][0]["bucket"] == "2026-12-07"
    assert shifted["heatmap"][0]["bucket"] == "2026-12-07"


def test_invalid_timezone_raises() -> None:
    with pytest.raises(Exception):
        validate_timezone("Mars/Olympus")


async def test_route_rejects_invalid_timezone(tmp_path) -> None:
    import httpx
    from fastapi import FastAPI

    from model_control import create_model_control_router
    from model_platform.control_plane import ControlPlaneStore

    app = FastAPI()
    app.include_router(create_model_control_router(ControlPlaneStore(tmp_path / "chat.db")))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/model-control/usage/report?timezone=Mars/Olympus")
    assert response.status_code == 400
