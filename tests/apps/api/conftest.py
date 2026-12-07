import sys
from pathlib import Path

_API_DIR = Path(__file__).resolve().parent.parent.parent.parent / "apps" / "api"
_GATEWAY_TESTS_DIR = Path(__file__).resolve().parents[3] / "tests" / "gateway"
for _path in (_API_DIR, _GATEWAY_TESTS_DIR):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import httpx  # noqa: E402
import pytest  # noqa: E402

from model_control import create_model_control_router  # noqa: E402
from model_platform.control_plane import ControlPlaneStore  # noqa: E402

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
