import httpx
import pytest

from packages.model_platform.quota_readers import ProviderQuotaReader


def _reader(handler):
    return ProviderQuotaReader(transport=httpx.MockTransport(handler))


@pytest.mark.asyncio
async def test_reads_deepseek_balance():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/user/balance"
        assert request.headers["authorization"] == "Bearer sk-test"
        return httpx.Response(
            200,
            json={
                "is_available": True,
                "balance_infos": [
                    {"currency": "CNY", "total_balance": "12.50"},
                    {"currency": "USD", "total_balance": "2.00"},
                ],
            },
        )

    readings = await _reader(handler).read(
        {"provider": "deepseek", "base_url": "https://api.deepseek.com/v1", "api_key": "sk-test"}
    )
    assert [(item.window_name, item.remaining, item.unit) for item in readings] == [
        ("balance:CNY", 12.5, "CNY"),
        ("balance:USD", 2.0, "USD"),
    ]


@pytest.mark.asyncio
async def test_reads_openrouter_credits():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/credits"
        return httpx.Response(
            200,
            json={"data": {"total_credits": 20, "total_usage": 4.5}},
        )

    readings = await _reader(handler).read(
        {"provider": "openrouter", "base_url": "https://openrouter.ai/api/v1", "api_key": "sk-test"}
    )
    assert len(readings) == 1
    assert readings[0].remaining == 15.5
    assert readings[0].limit_value == 20
    assert readings[0].unit == "USD"


@pytest.mark.asyncio
async def test_unknown_provider_without_base_url_is_skipped():
    readings = await _reader(lambda request: httpx.Response(404)).read(
        {"provider": "custom", "base_url": "", "api_key": "sk-test"}
    )
    assert readings == []
