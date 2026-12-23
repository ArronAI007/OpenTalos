"""External moderation provider validation, HTTP/plugin clients and health (020 US4)."""

from __future__ import annotations

import ipaddress
import json
import socket
from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse

import httpx

from guardrail_platform.bounds import PROVIDER_CATEGORIES


class ProviderError(RuntimeError):
    def __init__(self, code: str, detail: str = "", *, status_code: int | None = None) -> None:
        super().__init__(detail or code)
        self.code = code
        self.detail = detail or code
        self.status_code = status_code


def _ip_is_forbidden(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    return bool(
        address.is_private or address.is_loopback or address.is_link_local
        or address.is_reserved or address.is_multicast or address.is_unspecified
    )


def _default_resolver(host: str, port: int) -> list[str]:
    results = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    addresses: list[str] = []
    for item in results:
        sockaddr = item[4]
        if sockaddr:
            addresses.append(str(sockaddr[0]))
    return addresses


def _resolve(host: str, port: int, resolver: Callable[[str, int], Any] | None) -> list[str]:
    if resolver is not None:
        try:
            values = resolver(host, port)
        except Exception as error:
            raise ProviderError("blocked_url", "provider host could not be resolved") from error
    else:
        try:
            values = _default_resolver(host, port)
        except OSError as error:
            raise ProviderError("blocked_url", "provider host could not be resolved") from error
    addresses: list[str] = []
    for item in values or []:
        if isinstance(item, str):
            addresses.append(item)
        elif isinstance(item, (tuple, list)) and len(item) >= 5:
            addresses.append(str(item[4][0]))
        elif isinstance(item, (tuple, list)) and item:
            addresses.append(str(item[0]))
        else:
            addresses.append(str(item))
    if not addresses:
        raise ProviderError("blocked_url", "provider host resolved to no address")
    return addresses


def validate_public_url(url: str, resolver: Callable[[str, int], Any] | None = None) -> str:
    if not isinstance(url, str) or not url.strip() or len(url) > 500:
        raise ProviderError("blocked_url", "provider endpoint must be a 1-500 character URL")
    clean = url.strip()
    parsed = urlparse(clean)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ProviderError("blocked_url", "provider endpoint must be a public http(s) URL")
    if parsed.username or parsed.password:
        raise ProviderError("blocked_url", "provider endpoint must not contain credentials")
    try:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError as error:
        raise ProviderError("blocked_url", "invalid provider URL port") from error
    if not 1 <= port <= 65535:
        raise ProviderError("blocked_url", "invalid provider URL port")
    host = parsed.hostname.rstrip(".")
    if host.lower() in {"localhost", "localhost.localdomain"} or host.lower().endswith(".localhost"):
        raise ProviderError("blocked_url", "provider endpoint must not target localhost")
    try:
        ipaddress.ip_address(host)
        addresses = [host]
    except ValueError:
        addresses = _resolve(host, port, resolver)
    for address in addresses:
        if _ip_is_forbidden(address):
            raise ProviderError("blocked_url", "provider endpoint resolves to a private or reserved address")
    return clean


def validate_provider_response(raw: Any, text_count: int) -> dict[str, Any]:
    if not isinstance(raw, dict) or set(raw) != {"results"}:
        raise ProviderError("invalid_response", "provider response must contain only results")
    results = raw["results"]
    if not isinstance(results, list) or len(results) > max(0, text_count):
        raise ProviderError("invalid_response", "provider results are invalid")
    seen_indexes: set[int] = set()
    clean_results: list[dict[str, Any]] = []
    for item in results:
        if not isinstance(item, dict) or set(item) != {"index", "categories"}:
            raise ProviderError("invalid_response", "provider result item is invalid")
        index = item["index"]
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < text_count:
            raise ProviderError("invalid_response", "provider result index is invalid")
        if index in seen_indexes:
            raise ProviderError("invalid_response", "duplicate provider result index")
        seen_indexes.add(index)
        categories = item["categories"]
        if not isinstance(categories, list) or len(categories) > 50:
            raise ProviderError("invalid_response", "provider categories are invalid")
        clean_categories: list[dict[str, Any]] = []
        for category_item in categories:
            if not isinstance(category_item, dict) or set(category_item) != {"category", "confidence"}:
                raise ProviderError("invalid_response", "provider category item is invalid")
            name = category_item["category"]
            if not isinstance(name, str) or name not in PROVIDER_CATEGORIES:
                raise ProviderError("invalid_response", "provider returned an unknown category")
            confidence = category_item["confidence"]
            if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= float(confidence) <= 1:
                raise ProviderError("invalid_response", "provider confidence is invalid")
            clean_categories.append({"category": name, "confidence": float(confidence)})
        clean_results.append({"index": index, "categories": clean_categories})
    return {"results": clean_results}


class ModerationProviderClient:
    def __init__(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        resolver: Callable[[str, int], Any] | None = None,
        vault=None,
        plugin_loader: Callable[[str], tuple[dict[str, Any], Any] | None] | None = None,
        response_max_bytes: int = 65536,
    ) -> None:
        self.transport = transport
        self.resolver = resolver
        self.vault = vault
        self.plugin_loader = plugin_loader
        self.response_max_bytes = int(response_max_bytes)

    def encrypt_credential(self, tenant_id: str, credential: str) -> str:
        if self.vault is None:
            raise ProviderError("credential_error", "credential vault unavailable")
        try:
            return self.vault.encrypt_text(f"guardrail-provider:{tenant_id}", credential)
        except Exception as error:
            raise ProviderError("credential_error", "credential encryption failed") from error

    def decrypt_credential(self, tenant_id: str, encrypted: str | None) -> str | None:
        if not encrypted:
            return None
        if self.vault is None:
            raise ProviderError("credential_error", "credential vault unavailable")
        try:
            return self.vault.decrypt_text(f"guardrail-provider:{tenant_id}", encrypted)
        except Exception as error:
            raise ProviderError("credential_error", "credential decryption failed") from error

    async def moderate(
        self, config: dict[str, Any], payload: dict[str, Any], *,
        max_response_bytes: int | None = None,
    ) -> dict[str, Any]:
        provider_type = config.get("provider_type") or "http"
        if provider_type == "plugin":
            return await self._moderate_plugin(config, payload)
        endpoint = validate_public_url(str(config.get("endpoint") or ""), self.resolver)
        credential = self.decrypt_credential(config["tenant_id"], config.get("credential_encrypted"))
        headers = {"Content-Type": "application/json", "Accept": "application/json",
                   "User-Agent": "OpenTalos-Guardrail/1"}
        if credential:
            headers["Authorization"] = f"Bearer {credential}"
        timeout = float(config.get("timeout_seconds") or 5)
        max_bytes = int(max_response_bytes or self.response_max_bytes)
        try:
            async with httpx.AsyncClient(
                transport=self.transport, timeout=timeout, trust_env=False, follow_redirects=False
            ) as client:
                response = await client.post(endpoint, json=payload, headers=headers)
        except httpx.TimeoutException as error:
            raise ProviderError("timeout", "provider request timed out") from error
        except httpx.HTTPError as error:
            raise ProviderError("unreachable", "provider request failed") from error
        if response.status_code < 200 or response.status_code >= 300:
            raise ProviderError(f"http_{response.status_code}", "provider returned non-success status")
        if len(response.content) > max_bytes:
            raise ProviderError("response_too_large", "provider response too large")
        try:
            raw = json.loads(response.content.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ProviderError("invalid_response", "provider returned invalid JSON") from error
        return validate_provider_response(raw, len(payload.get("texts") or []))

    async def _moderate_plugin(self, config: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
        if self.plugin_loader is None:
            raise ProviderError("plugin_unavailable", "plugin adapter unavailable")
        plugin_id = str(config.get("plugin_id") or "")
        try:
            loaded = self.plugin_loader(plugin_id)
        except Exception as error:
            raise ProviderError("plugin_unavailable", "plugin unavailable") from error
        if not loaded:
            raise ProviderError("plugin_unavailable", "plugin unavailable")
        manifest, runner = loaded
        try:
            result = await runner.run(manifest, {"action": "moderate", "payload": payload})
        except Exception as error:
            raise ProviderError("plugin_unavailable", "plugin execution failed") from error
        try:
            return validate_provider_response(result, len(payload.get("texts") or []))
        except ProviderError as error:
            raise ProviderError("plugin_invalid_output", str(error)) from error
