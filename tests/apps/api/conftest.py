import sys
from pathlib import Path

_API_DIR = Path(__file__).resolve().parent.parent.parent.parent / "apps" / "api"
_GATEWAY_TESTS_DIR = Path(__file__).resolve().parents[3] / "tests" / "gateway"
for _path in (_API_DIR, _GATEWAY_TESTS_DIR):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import json  # noqa: E402

import httpx  # noqa: E402
import pytest  # noqa: E402

from local_session_routes import create_local_session_router  # noqa: E402
from model_control import create_model_control_router  # noqa: E402
from settings_routes import create_settings_router  # noqa: E402
from model_platform.control_plane import ControlPlaneStore  # noqa: E402

from agent_platform.sessions import LocalSessionService  # noqa: E402
from gateway.request_log import GatewayRequestLog  # noqa: E402


class UsageApi:
    """Router under test plus the ledger it writes to and the settings store."""

    def __init__(self, client: httpx.AsyncClient, store: ControlPlaneStore, log: GatewayRequestLog) -> None:
        self.client = client
        self.store = store
        self.log = log


@pytest.fixture
async def usage_api(tmp_path: Path, monkeypatch):
    # Sessions/metadata must not read this developer machine's real caches.
    monkeypatch.setenv("OPENTALOS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    db_path = tmp_path / "chat.db"
    store = ControlPlaneStore(db_path)
    from fastapi import FastAPI

    app = FastAPI()
    app.include_router(create_model_control_router(store))
    log = GatewayRequestLog(db_path)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        yield UsageApi(client, store, log)


class LocalSessionsApi:
    """Local session router plus the ledger its token column is merged from."""

    def __init__(self, client: httpx.AsyncClient, home: Path, log: GatewayRequestLog) -> None:
        self.client = client
        self.home = home
        self.log = log


def write_codex_session(home: Path, session_id: str, title: str = "本地 Codex") -> None:
    """Minimal Codex index + rollout so the metadata scanner discovers it."""
    index = home / ".codex" / "session_index.jsonl"
    index.parent.mkdir(parents=True, exist_ok=True)
    entry = {"id": session_id, "thread_name": title, "updated_at": "2026-11-17T00:00:00Z"}
    index.write_text(json.dumps(entry, ensure_ascii=False) + "\n", encoding="utf-8")
    rollout = home / ".codex" / "sessions" / "2026" / "11" / "17" / f"rollout-{session_id}.jsonl"
    rollout.parent.mkdir(parents=True, exist_ok=True)
    rollout.write_text(
        "\n".join(
            [
                json.dumps({"type": "session_meta", "payload": {"id": session_id, "cwd": "/work"}}),
                json.dumps(
                    {
                        "type": "response_item",
                        "payload": {
                            "type": "message",
                            "role": "user",
                            "content": [{"type": "input_text", "text": "你好"}],
                        },
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )


@pytest.fixture
async def local_sessions_api(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("OPENTALOS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    home = tmp_path / "home"
    home.mkdir()
    db_path = tmp_path / "chat.db"
    log = GatewayRequestLog(db_path)
    service = LocalSessionService(home, cache_path=tmp_path / "session-metadata.json")
    from fastapi import FastAPI

    app = FastAPI()
    app.include_router(create_local_session_router(service, log))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        yield LocalSessionsApi(client, home, log)


class SettingsApi:
    def __init__(self, client: httpx.AsyncClient, store: ControlPlaneStore) -> None:
        self.client = client
        self.store = store


@pytest.fixture
async def settings_api(tmp_path: Path):
    from fastapi import FastAPI

    db_path = tmp_path / "chat.db"
    store = ControlPlaneStore(db_path)
    app = FastAPI()
    app.include_router(create_settings_router(store))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        yield SettingsApi(client, store)
