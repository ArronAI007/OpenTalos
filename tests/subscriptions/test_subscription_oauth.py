from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from subscriptions.oauth import OAuthError, SubscriptionOAuth
from subscriptions.service import SubscriptionInventory
from subscriptions.store import SubscriptionStore


@pytest.mark.asyncio
async def test_google_oauth_paste_callback_saves_account(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            return httpx.Response(
                200,
                json={
                    "access_token": "access",
                    "refresh_token": "refresh",
                    "expires_in": 3600,
                },
            )
        if request.url.path == "/oauth2/v2/userinfo":
            return httpx.Response(200, json={"email": "user@example.com"})
        return httpx.Response(404)

    store = SubscriptionStore(tmp_path / "subs.db")
    inventory = SubscriptionInventory(store, home=tmp_path)
    oauth = SubscriptionOAuth(
        inventory,
        tmp_path / "credentials",
        transport=httpx.MockTransport(handler),
    )
    # Point the Google endpoints at the mock transport paths.
    import subscriptions.oauth as module

    old_token, old_info = module.GOOGLE_APPS["gemini"], None
    try:
        module.GOOGLE_APPS["gemini"] = {
            **old_token,
            "client_id": "cid",
            "client_secret": "secret",
        }
        # These URLs are absolute in production; rewrite them for this test.
        original_post = httpx.AsyncClient.post
        original_get = httpx.AsyncClient.get

        async def post(self, url, *args, **kwargs):
            return await original_post(self, "https://oauth2.googleapis.com/token", *args, **kwargs)

        async def get(self, url, *args, **kwargs):
            if "userinfo" in str(url):
                return await original_get(self, "https://www.googleapis.com/oauth2/v2/userinfo?alt=json", *args, **kwargs)
            return await original_get(self, url, *args, **kwargs)

        httpx.AsyncClient.post = post
        httpx.AsyncClient.get = get
        flow = await oauth.start("gemini")
        state = parse_qs(urlparse(flow["url"]).query)["state"][0]
        result = await oauth.complete(
            flow["id"], f"http://127.0.0.1:8765/oauth2callback?code=abc&state={state}"
        )
    finally:
        module.GOOGLE_APPS["gemini"] = old_token
        httpx.AsyncClient.post = original_post
        httpx.AsyncClient.get = original_get
    assert result["state"] == "done"
    assert result["user"] == "user@example.com"
    account = store.list_accounts()[0]
    assert account["provider"] == "gemini"
    assert account["signed_in"] is True


def _enable_google(monkeypatch: pytest.MonkeyPatch) -> None:
    import subscriptions.oauth as module

    monkeypatch.setitem(
        module.GOOGLE_APPS,
        "gemini",
        {**module.GOOGLE_APPS["gemini"], "client_id": "cid", "client_secret": "secret"},
    )


@pytest.mark.asyncio
async def test_oauth_rejects_wrong_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_google(monkeypatch)
    store = SubscriptionStore(tmp_path / "subs.db")
    inventory = SubscriptionInventory(store, home=tmp_path)
    oauth = SubscriptionOAuth(inventory, tmp_path / "credentials")
    flow = await oauth.start("gemini")
    with pytest.raises(OAuthError):
        await oauth.complete(
            flow["id"], "http://127.0.0.1:8765/oauth2callback?code=x&state=wrong"
        )


@pytest.mark.asyncio
async def test_oauth_flow_can_be_cancelled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_google(monkeypatch)
    store = SubscriptionStore(tmp_path / "subs.db")
    inventory = SubscriptionInventory(store, home=tmp_path)
    oauth = SubscriptionOAuth(inventory, tmp_path / "credentials")
    flow = await oauth.start("gemini")
    cancelled = oauth.cancel(flow["id"])
    assert cancelled["state"] == "cancelled"
