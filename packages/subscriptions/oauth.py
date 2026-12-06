"""OAuth device/PKCE flows for subscription accounts."""

from __future__ import annotations

import asyncio
import base64
import datetime
import hashlib
import json
import http.server
import os
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from subscriptions.service import SubscriptionInventory


class OAuthError(ValueError):
    pass


CODEX_CLIENT_ID = "app_EMoamEEZ73f0CkXaXp7hrann"
CODEX_ISSUER = "https://auth.openai.com"
CODEX_TOKEN_URL = f"{CODEX_ISSUER}/oauth/token"
COPILOT_CLIENT_ID = "Iv1.b507a08c87ecfe98"
GOOGLE_APPS = {
    "gemini": {
        "client_id": os.environ.get("OPENTALOS_GEMINI_CLIENT_ID", ""),
        "client_secret": os.environ.get("OPENTALOS_GEMINI_CLIENT_SECRET", ""),
        "scopes": [
            "https://www.googleapis.com/auth/cloud-platform",
            "https://www.googleapis.com/auth/userinfo.email",
            "https://www.googleapis.com/auth/userinfo.profile",
        ],
    },
    "antigravity": {
        "client_id": os.environ.get("OPENTALOS_ANTIGRAVITY_CLIENT_ID", ""),
        "client_secret": os.environ.get("OPENTALOS_ANTIGRAVITY_CLIENT_SECRET", ""),
        "scopes": [
            "https://www.googleapis.com/auth/cloud-platform",
            "https://www.googleapis.com/auth/userinfo.email",
            "https://www.googleapis.com/auth/userinfo.profile",
        ],
    },
}
MODELS = {
    "codex": ["gpt-5-codex", "gpt-5"],
    "copilot": ["copilot-default"],
    "github-copilot": ["copilot-default"],
    "gemini": ["gemini-pro", "gemini-flash"],
    "antigravity": ["antigravity-default"],
}


class SubscriptionOAuth:
    def __init__(
        self,
        inventory: SubscriptionInventory,
        credential_dir: Path,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.inventory = inventory
        self.credential_dir = Path(credential_dir)
        self.transport = transport
        self.flows: dict[str, dict[str, Any]] = {}

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=15,
            transport=self.transport,
            headers={"User-Agent": "OpenTalos/0.1"},
        )

    def status(self, flow_id: str) -> dict[str, Any]:
        flow = self.flows.get(flow_id)
        if flow is None:
            raise OAuthError("sign-in not found")
        return {key: value for key, value in flow.items() if key != "task"}

    async def start(self, provider: str, *, callback_url: str | None = None) -> dict[str, Any]:
        if provider == "codex":
            return await self._start_codex()
        if provider == "copilot":
            return await self._start_copilot()
        if provider in GOOGLE_APPS:
            return self._start_google(provider)
        if provider in {"claude", "grok"}:
            return self._start_cli(provider)
        raise OAuthError(f"OAuth sign-in is not supported for {provider}")

    def cancel(self, flow_id: str) -> dict[str, Any]:
        flow = self.flows.get(flow_id)
        if flow is None:
            raise OAuthError("sign-in not found")
        task = flow.get("task")
        if task is not None:
            task.cancel()
        process = flow.get("process")
        if process is not None and process.poll() is None:
            process.terminate()
        server = flow.get("server")
        if server is not None:
            server.shutdown()
        flow["state"] = "cancelled"
        return self.status(flow_id)

    def _flow(self, provider: str, **values: Any) -> dict[str, Any]:
        flow_id = uuid.uuid4().hex
        flow = {
            "id": flow_id,
            "provider": provider,
            "state": "waiting",
            "url": None,
            "code": None,
            "error": None,
            "user": None,
            "paste_callback": False,
            **values,
        }
        self.flows[flow_id] = flow
        return flow

    async def _start_codex(self) -> dict[str, Any]:
        flow = self._flow("codex")
        async with self._client() as client:
            response = await client.post(
                f"{CODEX_ISSUER}/api/accounts/deviceauth/usercode",
                json={"client_id": CODEX_CLIENT_ID},
            )
            if response.status_code != 200:
                raise OAuthError(f"ChatGPT gave no sign-in code ({response.status_code})")
            payload = response.json()
        flow["url"] = f"{CODEX_ISSUER}/codex/device"
        flow["code"] = payload.get("user_code") or payload.get("usercode")
        flow["interval"] = _seconds(payload.get("interval"), 5)
        flow["task"] = asyncio.create_task(self._poll_codex(flow, payload.get("device_auth_id")))
        return self.status(flow["id"])

    async def _poll_codex(self, flow: dict[str, Any], device_id: str | None) -> None:
        deadline = time.monotonic() + 15 * 60
        async with self._client() as client:
            while flow["state"] == "waiting" and time.monotonic() < deadline:
                await asyncio.sleep(flow["interval"])
                response = await client.post(
                    f"{CODEX_ISSUER}/api/accounts/deviceauth/token",
                    json={"device_auth_id": device_id, "user_code": flow["code"]},
                )
                if response.status_code in {403, 404}:
                    continue
                if response.status_code != 200:
                    flow.update(state="failed", error=f"ChatGPT refused the sign-in ({response.status_code})")
                    return
                payload = response.json()
                code = payload.get("authorization_code")
                verifier = payload.get("code_verifier")
                if not code or not verifier:
                    flow.update(state="failed", error="ChatGPT sent no authorization code")
                    return
                token = await client.post(
                    CODEX_TOKEN_URL,
                    data={
                        "grant_type": "authorization_code",
                        "code": code,
                        "redirect_uri": f"{CODEX_ISSUER}/deviceauth/callback",
                        "client_id": CODEX_CLIENT_ID,
                        "code_verifier": verifier,
                    },
                )
                if token.status_code != 200:
                    flow.update(state="failed", error="ChatGPT token exchange failed")
                    return
                self._save_codex(flow, token.json())
                return
        if flow["state"] == "waiting":
            flow.update(state="failed", error="the sign-in code expired")

    async def _start_copilot(self) -> dict[str, Any]:
        flow = self._flow("copilot")
        async with self._client() as client:
            response = await client.post(
                "https://github.com/login/device/code",
                data={"client_id": COPILOT_CLIENT_ID, "scope": "read:user"},
                headers={"Accept": "application/json"},
            )
            if response.status_code != 200:
                raise OAuthError(f"GitHub gave no device code ({response.status_code})")
            payload = response.json()
        flow["url"] = payload.get("verification_uri") or "https://github.com/login/device"
        flow["code"] = payload.get("user_code")
        flow["interval"] = _seconds(payload.get("interval"), 5)
        flow["task"] = asyncio.create_task(self._poll_copilot(flow, payload.get("device_code")))
        return self.status(flow["id"])

    async def _poll_copilot(self, flow: dict[str, Any], device_code: str | None) -> None:
        deadline = time.monotonic() + 15 * 60
        async with self._client() as client:
            while flow["state"] == "waiting" and time.monotonic() < deadline:
                await asyncio.sleep(flow["interval"])
                response = await client.post(
                    "https://github.com/login/oauth/access_token",
                    data={
                        "client_id": COPILOT_CLIENT_ID,
                        "device_code": device_code,
                        "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                    },
                    headers={"Accept": "application/json"},
                )
                payload = response.json() if response.status_code == 200 else {}
                if payload.get("error") in {"authorization_pending", "slow_down"}:
                    if payload.get("error") == "slow_down":
                        flow["interval"] += 5
                    continue
                if not payload.get("access_token"):
                    continue
                user = await client.get(
                    "https://api.github.com/user",
                    headers={"Authorization": f"Bearer {payload['access_token']}"},
                )
                login = user.json().get("login") if user.status_code == 200 else "copilot"
                self._save_account(
                    "github-copilot",
                    f"GitHub Copilot · {login}",
                    {"oauth_token": payload["access_token"], "user": login},
                )
                flow.update(state="done", user=login)
                return
        if flow["state"] == "waiting":
            flow.update(state="failed", error="the sign-in code expired")

    def _start_cli(self, provider: str) -> dict[str, Any]:
        executable = "claude" if provider == "claude" else "grok"
        path = shutil.which(executable)
        if not path:
            raise OAuthError(
                f"{executable} CLI is not installed; install it to sign in to {provider}"
            )
        home = Path(tempfile.mkdtemp(prefix=f"opentalos-{provider}-login-"))
        env = dict(os.environ)
        env["GROK_HOME" if provider == "grok" else "CLAUDE_CONFIG_DIR"] = str(home)
        env["NO_COLOR"] = "1"
        flow = self._flow(provider, home=home, cli_path=path)
        command = [path, "login"] if provider == "grok" else [path, "auth", "login", "--claudeai"]
        process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            env=env,
            start_new_session=True,
        )
        flow["process"] = process
        flow["task"] = asyncio.create_task(self._poll_cli(flow, process, home))
        return self.status(flow["id"])

    async def _poll_cli(
        self, flow: dict[str, Any], process: subprocess.Popen[str], home: Path
    ) -> None:
        deadline = time.monotonic() + 10 * 60
        while process.poll() is None and time.monotonic() < deadline:
            line = await asyncio.to_thread(process.stdout.readline) if process.stdout else ""
            if line:
                match = __import__("re").search(r"https://\S+", line)
                if match:
                    flow["url"] = match.group(0)
            await asyncio.sleep(0.5)
        if process.poll() is None:
            process.terminate()
            flow.update(state="failed", error="the CLI sign-in timed out")
            return
        path = self._cli_credential(flow["provider"], home)
        if path is None:
            flow.update(state="failed", error="CLI finished without writing a credential")
            return
        flow.update(state="done", user=path.stem, credential_path=str(path))

    def _cli_credential(self, provider: str, home: Path) -> Path | None:
        if provider == "claude":
            candidates = [home / ".credentials.json", home / ".claude" / ".credentials.json"]
        else:
            candidates = [home / "auth.json"]
        source = next((path for path in candidates if path.is_file()), None)
        if source is None:
            return None
        self.credential_dir.mkdir(parents=True, exist_ok=True)
        target = self.credential_dir / f"{provider}-{uuid.uuid4().hex}.json"
        target.write_bytes(source.read_bytes())
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass
        self.inventory.store.upsert_account(
            {
                "provider": provider,
                "name": f"{provider.title()} CLI",
                "source": str(target),
                "credential_path": str(target),
                "signed_in": True,
                "models": MODELS.get(provider, []),
                "quota": {"status": "unknown", "windows": []},
                "metadata": {"oauth": True, "adapter": provider, "cli": True},
            }
        )
        return target

    def _start_google(self, provider: str) -> dict[str, Any]:
        app = GOOGLE_APPS[provider]
        if not app.get("client_id") or not app.get("client_secret"):
            env_prefix = "OPENTALOS_GEMINI" if provider == "gemini" else "OPENTALOS_ANTIGRAVITY"
            raise OAuthError(
                f"{provider} OAuth is not configured; set "
                f"{env_prefix}_CLIENT_ID and {env_prefix}_CLIENT_SECRET"
            )
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode()).digest()
        ).decode().rstrip("=")
        state = secrets.token_urlsafe(24)
        redirect = "http://127.0.0.1:8765/oauth2callback"
        flow = self._flow(
            provider,
            verifier=verifier,
            state_value=state,
            paste_callback=True,
        )
        flow["url"] = "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(
            {
                "client_id": app["client_id"],
                "redirect_uri": redirect,
                "response_type": "code",
                "scope": " ".join(app["scopes"]),
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "state": state,
                "access_type": "offline",
                "prompt": "consent",
            }
        )
        flow["paste_callback"] = bool(flow["paste_callback"])
        try:
            loop = asyncio.get_running_loop()

            class Handler(http.server.BaseHTTPRequestHandler):
                def do_GET(self) -> None:  # noqa: N802
                    query = parse_qs(urlparse(self.path).query)
                    code = (query.get("code") or [None])[0]
                    state = (query.get("state") or [None])[0]
                    if code and state:
                        asyncio.run_coroutine_threadsafe(
                            self_server.complete(flow["id"], self.path), loop
                        )
                        body = b"OpenTalos signed in. You can close this window."
                    else:
                        body = b"OpenTalos sign-in failed."
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(body)

                def log_message(self, *_args: Any) -> None:
                    return

            self_server = self
            server = http.server.ThreadingHTTPServer(("127.0.0.1", 8765), Handler)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            flow["server"] = server
            flow["paste_callback"] = True
        except OSError:
            # The port is taken: paste the final callback URL instead.
            pass
        return self.status(flow["id"])

    async def complete(self, flow_id: str, callback: str) -> dict[str, Any]:
        flow = self.flows.get(flow_id)
        if flow is None:
            raise OAuthError("sign-in not found")
        if not flow.get("paste_callback"):
            raise OAuthError("this sign-in completes automatically")
        parsed = urlparse(callback)
        params = parse_qs(parsed.query)
        code = (params.get("code") or [None])[0]
        state = (params.get("state") or [None])[0]
        if not code or state != flow["state_value"]:
            raise OAuthError("callback URL has no valid code/state")
        app = GOOGLE_APPS[flow["provider"]]
        if not app.get("client_id") or not app.get("client_secret"):
            raise OAuthError("Google OAuth client is not configured")
        async with self._client() as client:
            token = await client.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "code": code,
                    "client_id": app["client_id"],
                    "client_secret": app["client_secret"],
                    "redirect_uri": "http://127.0.0.1:8765/oauth2callback",
                    "grant_type": "authorization_code",
                    "code_verifier": flow["verifier"],
                },
            )
            if token.status_code != 200:
                flow.update(state="failed", error="Google token exchange failed")
                server = flow.get("server")
                if server is not None:
                    server.shutdown()
                return self.status(flow_id)
            payload = token.json()
            info = await client.get(
                "https://www.googleapis.com/oauth2/v2/userinfo?alt=json",
                headers={"Authorization": f"Bearer {payload['access_token']}"},
            )
        email = info.json().get("email") if info.status_code == 200 else "google"
        self._save_account(
            flow["provider"],
            f"{flow['provider'].title()} · {email}",
            {
                "access_token": payload.get("access_token"),
                "refresh_token": payload.get("refresh_token"),
                "expiry_date": int(time.time() * 1000) + int(payload.get("expires_in", 3600)) * 1000,
            },
        )
        flow.update(state="done", user=email)
        server = flow.get("server")
        if server is not None:
            server.shutdown()
        return self.status(flow_id)

    async def refresh(self, account_id: str) -> dict[str, Any]:
        account = self.inventory.store.get_account_internal(account_id)
        if account is None:
            raise OAuthError("subscription account not found")
        path = Path(account["credential_path"]) if account["credential_path"] else None
        if path is None or not path.is_file():
            raise OAuthError("account has no saved credential")
        data = json.loads(path.read_text(encoding="utf-8"))
        provider = account["provider"]
        if provider == "codex":
            tokens = data.get("tokens") or {}
            if tokens.get("refresh_token"):
                async with self._client() as client:
                    response = await client.post(
                        CODEX_TOKEN_URL,
                        json={
                            "client_id": CODEX_CLIENT_ID,
                            "grant_type": "refresh_token",
                            "refresh_token": tokens["refresh_token"],
                        },
                    )
                if response.status_code == 200:
                    fresh = response.json()
                    tokens.update({key: fresh[key] for key in ("access_token", "refresh_token", "id_token") if fresh.get(key)})
                    data["tokens"] = tokens
                    self._write(path, data)
        elif provider == "github-copilot":
            return self.inventory.store.get_account(account_id)
        elif provider in GOOGLE_APPS and data.get("refresh_token"):
            app = GOOGLE_APPS[provider]
            if not app.get("client_id") or not app.get("client_secret"):
                raise OAuthError("Google OAuth client is not configured")
            async with self._client() as client:
                response = await client.post(
                    "https://oauth2.googleapis.com/token",
                    data={
                        "client_id": app["client_id"],
                        "client_secret": app["client_secret"],
                        "refresh_token": data["refresh_token"],
                        "grant_type": "refresh_token",
                    },
                )
            if response.status_code == 200:
                fresh = response.json()
                data["access_token"] = fresh.get("access_token", data.get("access_token"))
                data["expiry_date"] = int(time.time() * 1000) + int(fresh.get("expires_in", 3600)) * 1000
                self._write(path, data)
        return self.inventory.refresh(account_id)

    def _save_codex(self, flow: dict[str, Any], payload: dict[str, Any]) -> None:
        id_token = payload.get("id_token", "")
        claims = _jwt_claims(id_token)
        email = claims.get("email") or "ChatGPT"
        account_id = (claims.get("https://api.openai.com/auth") or {}).get("chatgpt_account_id")
        path = self._save_account(
            "codex",
            f"ChatGPT · {email}",
            {
                "auth_mode": "chatgpt",
                "tokens": {
                    "access_token": payload.get("access_token"),
                    "refresh_token": payload.get("refresh_token"),
                    "id_token": id_token,
                    "account_id": account_id,
                },
            },
        )
        flow.update(state="done", user=email)
        flow["credential_path"] = str(path)

    def _save_account(self, provider: str, name: str, data: dict[str, Any]) -> Path:
        self.credential_dir.mkdir(parents=True, exist_ok=True)
        path = self.credential_dir / f"{provider}-{uuid.uuid4().hex}.json"
        self._write(path, data)
        self.inventory.store.upsert_account(
            {
                "provider": provider,
                "name": name,
                "source": str(path),
                "credential_path": str(path),
                "signed_in": True,
                "models": MODELS.get(provider, []),
                "quota": {"status": "unknown", "windows": []},
                "metadata": {"oauth": True, "adapter": provider},
            }
        )
        return path

    @staticmethod
    def _write(path: Path, data: dict[str, Any]) -> None:
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def _seconds(value: Any, default: int) -> int:
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return default


def _jwt_claims(token: str) -> dict[str, Any]:
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        return json.loads(base64.urlsafe_b64decode(payload))
    except Exception:
        return {}
