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
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
_PACKAGES_DIR = _REPO_ROOT / "packages"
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

# ---- 018 enterprise identity fixtures ----
import datetime as _dt
import json as _json
import httpx as _httpx
from cryptography.hazmat.primitives.asymmetric import rsa as _rsa, ec as _ec
from cryptography.hazmat.primitives import hashes as _hashes
from cryptography.hazmat.primitives.asymmetric import padding as _padding, utils as _utils
from identity_platform.jwt import b64url_encode as _b64url_encode
from identity_platform.service import IdentityService as _IdentityService
from billing_platform.service import BillingService as _BillingService
from gateway_access.store import GatewayAccessStore as _GatewayAccessStore


def _int_b64(value: int) -> str:
    length = max(1, (value.bit_length() + 7) // 8)
    return _b64url_encode(value.to_bytes(length, "big"))


def _rsa_jwk(private_key, kid: str) -> dict:
    numbers = private_key.public_key().public_numbers()
    return {"kty": "RSA", "kid": kid, "use": "sig", "alg": "RS256",
            "n": _int_b64(numbers.n), "e": _int_b64(numbers.e)}


def _ec_jwk(private_key, kid: str, crv: str = "P-256") -> dict:
    numbers = private_key.public_key().public_numbers()
    return {"kty": "EC", "kid": kid, "crv": crv, "use": "sig",
            "x": _int_b64(numbers.x), "y": _int_b64(numbers.y)}


def sign_rsa(private_key, kid: str, payload: dict, alg: str = "RS256") -> str:
    header = {"alg": alg, "kid": kid, "typ": "JWT"}
    h = _b64url_encode(_json.dumps(header, separators=(",", ":")).encode())
    p = _b64url_encode(_json.dumps(payload, separators=(",", ":")).encode())
    signing_input = f"{h}.{p}".encode()
    hash_cls = {"RS256": _hashes.SHA256, "RS384": _hashes.SHA384, "RS512": _hashes.SHA512}[alg]
    signature = private_key.sign(signing_input, _padding.PKCS1v15(), hash_cls())
    return f"{h}.{p}.{_b64url_encode(signature)}"


def sign_ec(private_key, kid: str, payload: dict, alg: str = "ES256") -> str:
    header = {"alg": alg, "kid": kid, "typ": "JWT"}
    h = _b64url_encode(_json.dumps(header, separators=(",", ":")).encode())
    p = _b64url_encode(_json.dumps(payload, separators=(",", ":")).encode())
    signing_input = f"{h}.{p}".encode()
    hash_cls = {"ES256": _hashes.SHA256, "ES384": _hashes.SHA384, "ES512": _hashes.SHA512}[alg]
    der = private_key.sign(signing_input, _ec.ECDSA(hash_cls()))
    r, s = _utils.decode_dss_signature(der)
    size = (private_key.curve.key_size + 7) // 8
    raw = r.to_bytes(size, "big") + s.to_bytes(size, "big")
    return f"{h}.{p}.{_b64url_encode(raw)}"


class MockOIDC:
    """Deterministic mock OIDC provider usable as httpx MockTransport."""

    def __init__(self, issuer: str = "https://idp.test", client_id: str = "opentalos") -> None:
        self.issuer = issuer
        self.client_id = client_id
        self.private_key = _rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.kid = "rsa-1"
        self.jwks_calls = 0
        self.token_requests: list[dict] = []
        self.token_status = 200
        self.userinfo_status = 200
        self.userinfo_claims: dict = {}
        self.nonce: str | None = None
        self.claims: dict = {}
        self.include_secret_in_token = True
        self.id_token_override: str | None = None
        self.token_include_id_token = True
        self.discovery_enabled = True
        self.jwks_fail = False

    def sign(self, payload: dict, alg: str = "RS256") -> str:
        return sign_rsa(self.private_key, self.kid, payload, alg)

    @property
    def jwks(self) -> dict:
        return {"keys": [_rsa_jwk(self.private_key, self.kid)]}

    def transport(self) -> _httpx.MockTransport:
        return _httpx.MockTransport(self._handle)

    def _handle(self, request: _httpx.Request) -> _httpx.Response:
        path = request.url.path
        if path.endswith("/.well-known/openid-configuration"):
            if not self.discovery_enabled:
                return _httpx.Response(500, json={"error": "down"})
            return _httpx.Response(200, json={
                "issuer": self.issuer,
                "authorization_endpoint": f"{self.issuer}/authorize",
                "token_endpoint": f"{self.issuer}/token",
                "userinfo_endpoint": f"{self.issuer}/userinfo",
                "jwks_uri": f"{self.issuer}/jwks",
            })
        if path.endswith("/jwks"):
            self.jwks_calls += 1
            if self.jwks_fail:
                return _httpx.Response(500, json={"error": "jwks down"})
            return _httpx.Response(200, json=self.jwks)
        if path.endswith("/token"):
            form = dict(_httpx.QueryParams(request.content.decode("utf-8")))
            self.token_requests.append(form)
            if self.token_status != 200:
                return _httpx.Response(self.token_status, json={"error": "invalid_grant"})
            now = int(_dt.datetime.now(_dt.timezone.utc).timestamp())
            payload = {
                "iss": self.issuer, "aud": self.client_id, "sub": "user-1",
                "iat": now, "exp": now + 600, "email": "alice@example.test",
                "preferred_username": "alice", "groups": ["members"],
                **self.claims,
            }
            if self.nonce:
                payload["nonce"] = self.nonce
            id_token = self.id_token_override or sign_rsa(self.private_key, self.kid, payload)
            body = {"access_token": "access-token-1", "token_type": "Bearer", "expires_in": 600}
            if self.token_include_id_token:
                body["id_token"] = id_token
            return _httpx.Response(200, json=body)
        if path.endswith("/userinfo"):
            if self.userinfo_status != 200:
                return _httpx.Response(self.userinfo_status, json={"error": "inactive"})
            return _httpx.Response(200, json={
                "sub": "user-1", "email": "alice@example.test", "preferred_username": "alice",
                "groups": ["members"], **self.userinfo_claims,
            })
        return _httpx.Response(404, json={"error": "not found"})


@pytest.fixture
def mock_oidc() -> MockOIDC:
    return MockOIDC()


@pytest.fixture
def identity_env(tmp_path, mock_oidc):
    db = tmp_path / "identity.db"
    control = ControlPlaneStore(db)
    billing = _BillingService(db, control_store=control)
    access = _GatewayAccessStore(db)
    identity = _IdentityService(db, billing=billing, access_store=access, http_transport=mock_oidc.transport())
    return identity, billing, access, mock_oidc, db


@pytest.fixture
def governance_env(tmp_path):
    """Isolated governance service with billing, gateway access and shared SQLite DB."""
    from model_platform.control_plane import ControlPlaneStore
    from governance_platform.service import GovernanceService

    db = tmp_path / "governance.db"
    control = ControlPlaneStore(db)
    billing = _BillingService(db, control_store=control)
    access = _GatewayAccessStore(db)
    governance = GovernanceService(db, billing=billing, access_store=access)
    return governance, billing, access, db


@pytest.fixture
def guardrail_env(tmp_path):
    """Isolated guardrail service with shared billing/access/privacy/plugin stores."""
    from model_platform.control_plane import ControlPlaneStore
    from privacy.store import PrivacyStore
    from privacy.engine import PrivacyEngine
    from plugin_platform.store import PluginStore
    from guardrail_platform.service import GuardrailService

    db = tmp_path / "guardrail.db"
    control = ControlPlaneStore(db)
    billing = _BillingService(db, control_store=control)
    access = _GatewayAccessStore(db)
    privacy_store = PrivacyStore(db)
    privacy_engine = PrivacyEngine(privacy_store, settings_loader=privacy_store.get_settings)
    plugin_store = PluginStore(tmp_path / "plugins")
    guardrail = GuardrailService(
        db, billing=billing, privacy_store=privacy_store, privacy_engine=privacy_engine,
        plugin_store=plugin_store,
    )
    return guardrail, billing, access, privacy_store, plugin_store, db
