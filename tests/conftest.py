import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

# packages/ 本身加进 sys.path——每个模块目录（skill/、core/、agents/...）本身就是一个用目录名
# 命名的 Python 包（各自有 __init__.py），所以测试里用 `from skill.discovery import ...` 这种带
# 包名前缀的写法，不同模块之间不会因为同名文件（比如都叫 models.py）互相冲突。
#
# 没有用 pytest 的 `pythonpath` ini 选项——在这个仓库实际安装的 pytest 9.1.1 上实测不生效
# （sys.path 里始终没有 packages/），改用最直接可靠、不依赖 pytest 具体版本行为的 conftest.py
# 手动插入方式。
_PACKAGES_DIR = Path(__file__).resolve().parent.parent / "packages"
if str(_PACKAGES_DIR) not in sys.path:
    sys.path.insert(0, str(_PACKAGES_DIR))

from core.protocol import Completion, ToolCompletion  # noqa: E402
from ai.model import ModelClient  # noqa: E402
from tool.outcome import ToolOutcome  # noqa: E402
from tool.registry import ToolRegistry  # noqa: E402
from tool.tool import Tool, ToolParameter  # noqa: E402


class _EchoTool(Tool):
    def __init__(self) -> None:
        super().__init__(name="echo", description="Echoes the given text back.")

    def parameters(self) -> list[ToolParameter]:
        return [ToolParameter(name="text", type="string", description="Text to echo")]

    async def acall(self, arguments: dict[str, Any]) -> ToolOutcome:
        return ToolOutcome.ok(f"echoed: {arguments['text']}")


@pytest.fixture
def echo_tool_registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(_EchoTool())
    return registry


@pytest.fixture
def scripted_client():
    """构造一个 ModelClient，acomplete/acomplete_with_tools 按顺序吐出脚本里的响应。

    FakeModelBackend.acomplete_with_tools 永远返回空的 requested_tools，没法用来测多轮工具
    调用，所以直接换掉 ModelClient 实例上的两个方法。
    """

    def _build(
        *,
        completions: Sequence[Completion] = (),
        tool_completions: Sequence[ToolCompletion] = (),
    ) -> ModelClient:
        client = ModelClient(provider="mock")

        if completions:
            # acomplete/astream 共用同一个队列、同一个游标——调用方可能在一次流程里交替用两种
            # 调用方式（比如先 acomplete 规划再 astream 合成），脚本化的响应顺序要按「实际调用
            # 顺序」消费，不能按「调用方式」分别维护两条独立游标，否则两种调用方式一混用，
            # 消费到的响应就会和调用顺序错位。
            queue = list(completions)

            async def fake_acomplete(messages: list[dict[str, Any]], **kwargs: Any) -> Completion:
                return queue.pop(0)

            client.acomplete = fake_acomplete  # type: ignore[method-assign]

            async def fake_astream(messages: list[dict[str, Any]], **kwargs: Any):
                for char in queue.pop(0).text:
                    yield char

            client.astream = fake_astream  # type: ignore[method-assign]

        if tool_completions:
            tool_queue = list(tool_completions)

            async def fake_acomplete_with_tools(
                messages: list[dict[str, Any]],
                tools: list[dict[str, Any]],
                tool_choice: str | dict = "auto",
                **kwargs: Any,
            ) -> ToolCompletion:
                return tool_queue.pop(0)

            client.acomplete_with_tools = fake_acomplete_with_tools  # type: ignore[method-assign]

            stream_queue = list(tool_completions)

            async def fake_astream_with_tools(
                messages: list[dict[str, Any]],
                tools: list[dict],
                on_text_delta=None,
                **kwargs: Any,
            ) -> ToolCompletion:
                completion = stream_queue.pop(0)
                if on_text_delta is not None:
                    for char in completion.text or "":
                        await on_text_delta(char)
                return completion

            client.astream_with_tools = fake_astream_with_tools  # type: ignore[method-assign]

        return client

    return _build


# ---- 017 billing platform fixtures ----

import hashlib
import hmac
import json
from pathlib import Path

import pytest

from billing_platform.auth import AuthService
from billing_platform.payments import PaymentProvider, PaymentSignatureError, PaymentPayloadError, ProviderEvent, ProviderRegistry
from billing_platform.service import BillingService
from billing_platform.store import BillingStore
from model_platform.control_plane import ControlPlaneStore


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "chat.db"


@pytest.fixture
def store(db_path: Path) -> BillingStore:
    return BillingStore(db_path)


@pytest.fixture
def control_store(db_path: Path) -> ControlPlaneStore:
    return ControlPlaneStore(db_path)


@pytest.fixture
def service(db_path: Path, control_store: ControlPlaneStore) -> BillingService:
    return BillingService(db_path, control_store=control_store)


def make_tenant(service: BillingService, name: str = "Acme", *, owner: str | None = None, password: str = "secret1"):
    username = owner or f"{name.lower()}-owner"
    tenant = service.auth.create_tenant(name=name, owner_username=username, owner_password=password)
    token = service.auth.login(username, password)["token"]
    return tenant, service.auth.authenticate_token(token)


class FakePaymentProvider:
    """HMAC-SHA256 test provider implementing the 017 provider contract."""

    name = "fake"

    def __init__(self, secret: bytes = b"test-secret") -> None:
        self.secret = secret
        self.created = []
        self.refunded = []

    def create_order(self, order: dict) -> dict:
        provider_order_id = f"fake-{order['id'][:8]}"
        self.created.append(provider_order_id)
        return {"provider_order_id": provider_order_id, "redirect_url": "https://pay.example.test/checkout"}

    def sign(self, body: bytes) -> str:
        return hmac.new(self.secret, body, hashlib.sha256).hexdigest()

    def verify_callback(self, headers, body: bytes) -> ProviderEvent:
        signature = headers.get("x-fake-signature") or headers.get("X-Fake-Signature")
        expected = self.sign(body)
        if not signature or not hmac.compare_digest(signature, expected):
            raise PaymentSignatureError("bad signature")
        try:
            payload = json.loads(body.decode("utf-8"))
        except Exception as error:  # noqa: BLE001
            raise PaymentPayloadError("bad json") from error
        if not payload.get("event_id") or not payload.get("provider_order_id"):
            raise PaymentPayloadError("missing fields")
        return ProviderEvent(
            provider_event_id=str(payload["event_id"]),
            event_type=str(payload.get("event_type", "paid")),
            amount_micros=int(payload.get("amount_micros") or 0),
            currency=str(payload.get("currency", "USD")),
            provider_order_id=str(payload["provider_order_id"]),
            external_txn_id=payload.get("external_txn_id"),
            payload_summary="fake callback",
        )

    def refund(self, order, amount_micros):
        self.refunded.append((order["id"], amount_micros))
        return {"status": "refunded"}


@pytest.fixture
def fake_provider() -> FakePaymentProvider:
    return FakePaymentProvider()


@pytest.fixture
def providers(fake_provider) -> ProviderRegistry:
    registry = ProviderRegistry()
    registry.register(fake_provider)
    return registry