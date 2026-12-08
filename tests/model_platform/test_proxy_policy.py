"""Proxy selection rules (015 T047)."""

from __future__ import annotations

import json

import pytest

from model_platform.proxy_policy import proxy_for


def _settings(**overrides):
    base = {
        "proxy": "http://global:8080",
        "update_proxy": "",
        "named_proxies": "[]",
        "active_named_proxy": "",
    }
    base.update(overrides)
    return base


def test_global_uses_active_named_proxy_before_raw_url() -> None:
    settings = _settings(
        named_proxies=json.dumps([{"name": "work", "url": "socks5://127.0.0.1:1080"}]),
        active_named_proxy="work",
    )
    assert proxy_for("global", settings) == "socks5://127.0.0.1:1080"
    assert proxy_for("global", _settings()) == "http://global:8080"


def test_update_proxy_overrides_and_falls_back() -> None:
    settings = _settings(update_proxy="http://update:9090")
    assert proxy_for("update", settings) == "http://update:9090"
    assert proxy_for("update", _settings()) == "http://global:8080"


def test_direct_means_no_proxy() -> None:
    assert proxy_for("global", _settings(proxy="direct")) is None
    assert proxy_for("update", _settings(proxy="direct", update_proxy="direct")) is None


def test_unknown_kind_is_rejected() -> None:
    with pytest.raises(ValueError):
        proxy_for("plugin", _settings())  # type: ignore[arg-type]
