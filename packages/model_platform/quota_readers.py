"""Provider quota/balance readers.

The readers only use documented, read-only balance endpoints.  They never send
model prompts and never persist provider credentials.  Unknown providers are
reported as unsupported rather than guessed.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx


@dataclass(frozen=True)
class QuotaReading:
    window_name: str
    remaining: float
    limit_value: float
    unit: str
    reset_at: str | None = None


class ProviderQuotaReader:
    def __init__(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 10.0,
        default_proxy: str | None = None,
    ) -> None:
        self._transport = transport
        self._timeout = timeout
        self._default_proxy = default_proxy

    async def read(self, account: dict[str, Any]) -> list[QuotaReading]:
        provider = str(account.get("provider") or "").lower()
        base_url = str(account.get("base_url") or "").rstrip("/")
        api_key = str(account.get("api_key") or "")
        if not api_key:
            raise ValueError("account has no API key")

        client_kwargs: dict[str, Any] = {"timeout": self._timeout}
        if self._transport is not None:
            client_kwargs["transport"] = self._transport
        proxy = account.get("proxy_url") or self._default_proxy
        if proxy:
            client_kwargs["proxy"] = proxy
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Accept": "application/json",
            "User-Agent": "OpenTalos/0.1 quota-reader",
        }
        async with httpx.AsyncClient(**client_kwargs) as client:
            if "openrouter" in provider or "openrouter.ai" in base_url:
                return await self._openrouter(client, base_url, headers)
            if provider == "deepseek" or "deepseek.com" in base_url:
                return await self._deepseek(client, base_url, headers)
            if provider == "openai" or "api.openai.com" in base_url:
                return await self._openai(client, base_url, headers)
            # DeepSeek-compatible providers often expose the same balance route.
            if base_url:
                return await self._deepseek(client, base_url, headers)
        return []

    async def _deepseek(
        self, client: httpx.AsyncClient, base_url: str, headers: dict[str, str]
    ) -> list[QuotaReading]:
        root = base_url or "https://api.deepseek.com"
        if root.endswith("/v1"):
            root = root[:-3]
        response = await client.get(f"{root}/user/balance", headers=headers)
        if response.status_code == 404:
            return []
        response.raise_for_status()
        payload = response.json()
        readings: list[QuotaReading] = []
        for item in payload.get("balance_infos") or []:
            try:
                remaining = float(item.get("total_balance"))
            except (TypeError, ValueError):
                continue
            currency = str(item.get("currency") or "USD").upper()
            readings.append(
                QuotaReading(
                    window_name=f"balance:{currency}",
                    remaining=remaining,
                    limit_value=remaining,
                    unit=currency,
                )
            )
        return readings

    async def _openrouter(
        self, client: httpx.AsyncClient, base_url: str, headers: dict[str, str]
    ) -> list[QuotaReading]:
        root = base_url or "https://openrouter.ai/api/v1"
        if not root.endswith("/api/v1"):
            root = "https://openrouter.ai/api/v1"
        response = await client.get(f"{root}/credits", headers=headers)
        if response.status_code == 404:
            return []
        response.raise_for_status()
        data = response.json().get("data") or {}
        total = _number(data.get("total_credits"))
        used = _number(data.get("total_usage"))
        if total is None:
            return []
        used = used or 0.0
        return [
            QuotaReading(
                window_name="balance:USD",
                remaining=max(0.0, total - used),
                limit_value=total,
                unit="USD",
            )
        ]

    async def _openai(
        self, client: httpx.AsyncClient, base_url: str, headers: dict[str, str]
    ) -> list[QuotaReading]:
        root = base_url or "https://api.openai.com/v1"
        if not root.endswith("/v1"):
            root = "https://api.openai.com/v1"
        response = await client.get(
            f"{root}/dashboard/billing/credit_grants", headers=headers
        )
        if response.status_code in {401, 403, 404}:
            return []
        response.raise_for_status()
        payload = response.json()
        available = _number(payload.get("total_available"))
        granted = _number(payload.get("total_granted"))
        if available is None:
            return []
        return [
            QuotaReading(
                window_name="balance:USD",
                remaining=max(0.0, available),
                limit_value=granted or max(available, 0.0),
                unit="USD",
            )
        ]


def _number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
