"""Minimal standards-compliant JWT/JWKS validation and PKCE helpers (018)."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
from typing import Any
from urllib.parse import urlparse

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

SUPPORTED_ALGS = {
    "RS256": ("RSA", hashes.SHA256),
    "RS384": ("RSA", hashes.SHA384),
    "RS512": ("RSA", hashes.SHA512),
    "ES256": ("EC", hashes.SHA256),
    "ES384": ("EC", hashes.SHA384),
    "ES512": ("EC", hashes.SHA512),
}


class JWTError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    try:
        return base64.urlsafe_b64decode(value + padding)
    except Exception as error:
        raise JWTError("invalid_token", "malformed base64 segment") from error


def generate_pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = b64url_encode(hashlib.sha256(verifier.encode("ascii")).digest())
    return verifier, challenge


def random_token(length: int = 32) -> str:
    return secrets.token_urlsafe(length)


def _jwk_to_key(jwk: dict[str, Any]):
    kty = jwk.get("kty")
    if kty == "RSA":
        n = int.from_bytes(b64url_decode(jwk["n"]), "big")
        e = int.from_bytes(b64url_decode(jwk["e"]), "big")
        return rsa.RSAPublicNumbers(e, n).public_key()
    if kty == "EC":
        crv = jwk.get("crv")
        curves = {"P-256": ec.SECP256R1(), "P-384": ec.SECP384R1(), "P-521": ec.SECP521R1()}
        curve = curves.get(crv)
        if curve is None:
            raise JWTError("invalid_token", f"unsupported EC curve {crv}")
        x = int.from_bytes(b64url_decode(jwk["x"]), "big")
        y = int.from_bytes(b64url_decode(jwk["y"]), "big")
        return ec.EllipticCurvePublicNumbers(x, y, curve).public_key()
    raise JWTError("invalid_token", f"unsupported JWK key type {kty}")


def _verify_signature(alg: str, key, signing_input: bytes, signature: bytes) -> None:
    family, hash_cls = SUPPORTED_ALGS[alg]
    try:
        if family == "RSA":
            key.verify(signature, signing_input, padding.PKCS1v15(), hash_cls())
        else:
            if len(signature) % 2 != 0:
                raise InvalidSignature()
            half = len(signature) // 2
            r = int.from_bytes(signature[:half], "big")
            s = int.from_bytes(signature[half:], "big")
            der = encode_dss_signature(r, s)
            key.verify(der, signing_input, ec.ECDSA(hash_cls()))
    except InvalidSignature as error:
        raise JWTError("invalid_token", "JWT signature verification failed") from error
    except Exception as error:
        raise JWTError("invalid_token", f"JWT verification error: {error}") from error


class JWKSCache:
    """Fetch and cache OIDC discovery/JWKS documents (sync, injectable transport)."""

    def __init__(
        self,
        *,
        transport: httpx.BaseTransport | None = None,
        clock=time.monotonic,
        discovery_ttl: int = 3600,
        cache_ttl: int | None = None,
    ) -> None:
        self.clock = clock
        self.discovery_ttl = discovery_ttl
        self.cache_ttl = cache_ttl
        self.transport = transport
        self._discovery: dict[str, tuple[float, dict[str, Any]]] = {}
        self._jwks: dict[str, tuple[float, dict[str, Any]]] = {}

    def _client(self) -> httpx.Client:
        return httpx.Client(timeout=10, transport=self.transport)

    def _get_json(self, url: str) -> dict[str, Any]:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise JWTError("oidc_unreachable", "invalid OIDC endpoint URL")
        try:
            with self._client() as client:
                response = client.get(url)
            if response.status_code >= 400:
                raise JWTError("oidc_unreachable", f"OIDC endpoint returned {response.status_code}")
            payload = response.json()
        except JWTError:
            raise
        except Exception as error:
            raise JWTError("oidc_unreachable", f"OIDC endpoint unreachable: {error}") from error
        if not isinstance(payload, dict):
            raise JWTError("oidc_unreachable", "OIDC endpoint returned invalid JSON")
        return payload

    def discovery(self, issuer: str) -> dict[str, Any]:
        normalized = issuer.rstrip("/")
        cached = self._discovery.get(normalized)
        if cached and self.clock() - cached[0] < self.discovery_ttl:
            return cached[1]
        url = f"{normalized}/.well-known/openid-configuration"
        payload = self._get_json(url)
        if not payload.get("jwks_uri") or not payload.get("authorization_endpoint") or not payload.get("token_endpoint"):
            raise JWTError("oidc_unreachable", "discovery document missing required endpoints")
        self._discovery[normalized] = (self.clock(), payload)
        return payload

    def endpoints(self, provider: dict[str, Any]) -> dict[str, Any]:
        issuer = str(provider["issuer"]).rstrip("/")
        if provider.get("jwks_uri") and provider.get("authorization_endpoint") and provider.get("token_endpoint"):
            return {
                "issuer": issuer,
                "jwks_uri": provider["jwks_uri"],
                "authorization_endpoint": provider["authorization_endpoint"],
                "token_endpoint": provider["token_endpoint"],
                "userinfo_endpoint": provider.get("userinfo_endpoint"),
            }
        discovered = self.discovery(issuer)
        result = {
            "issuer": issuer,
            "jwks_uri": provider.get("jwks_uri") or discovered.get("jwks_uri"),
            "authorization_endpoint": provider.get("authorization_endpoint") or discovered.get("authorization_endpoint"),
            "token_endpoint": provider.get("token_endpoint") or discovered.get("token_endpoint"),
            "userinfo_endpoint": provider.get("userinfo_endpoint") or discovered.get("userinfo_endpoint"),
        }
        return result

    def jwks(self, jwks_uri: str, *, force: bool = False) -> dict[str, Any]:
        ttl = self.cache_ttl if self.cache_ttl is not None else 3600
        cached = self._jwks.get(jwks_uri)
        if cached and not force and self.clock() - cached[0] < ttl:
            return cached[1]
        payload = self._get_json(jwks_uri)
        keys = payload.get("keys")
        if not isinstance(keys, list) or not keys:
            raise JWTError("oidc_unreachable", "JWKS document has no keys")
        self._jwks[jwks_uri] = (self.clock(), payload)
        return payload


def decode_header(token: str) -> tuple[dict[str, Any], dict[str, Any], bytes, bytes]:
    parts = token.split(".")
    if len(parts) != 3:
        raise JWTError("invalid_token", "token is not a JWT")
    try:
        header = json.loads(b64url_decode(parts[0]))
        payload = json.loads(b64url_decode(parts[1]))
    except (JWTError, json.JSONDecodeError) as error:
        raise JWTError("invalid_token", "malformed JWT header or payload") from error
    if not isinstance(header, dict) or not isinstance(payload, dict):
        raise JWTError("invalid_token", "JWT header/payload must be objects")
    signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
    signature = b64url_decode(parts[2])
    return header, payload, signing_input, signature


def verify_jwt(
    token: str,
    *,
    expected_issuer: str,
    client_id: str,
    jwks_cache: JWKSCache,
    jwks_uri: str | None = None,
    audience: str | list[str] | None = None,
    clock_skew: int = 60,
    nonce: str | None = None,
    now: float | None = None,
    require_subject: bool = True,
) -> dict[str, Any]:
    """Verify JWT signature and standard OIDC claims; returns payload."""
    if not token or not isinstance(token, str) or len(token) > 20000:
        raise JWTError("invalid_token", "missing or oversized token")
    header, payload, signing_input, signature = decode_header(token)
    alg = str(header.get("alg") or "")
    if alg not in SUPPORTED_ALGS:
        raise JWTError("invalid_token", f"unsupported JWT alg {alg}")
    if not jwks_uri:
        issuer = expected_issuer.rstrip("/")
        endpoints = jwks_cache.discovery(issuer)
        jwks_uri = str(endpoints["jwks_uri"])
    kid = header.get("kid")
    document = jwks_cache.jwks(jwks_uri)
    matching = [key for key in document.get("keys", []) if (not kid or key.get("kid") == kid)]
    if not matching and kid:
        document = jwks_cache.jwks(jwks_uri, force=True)
        matching = [key for key in document.get("keys", []) if key.get("kid") == kid]
    verified = False
    last_error: JWTError | None = None
    for jwk in matching:
        try:
            key = _jwk_to_key(jwk)
        except JWTError as error:
            last_error = error
            continue
        try:
            _verify_signature(alg, key, signing_input, signature)
            verified = True
            break
        except JWTError as error:
            last_error = error
    if not verified:
        raise last_error or JWTError("invalid_token", "no matching JWKS key for token")

    current = now if now is not None else time.time()
    issuer = str(payload.get("iss") or "").rstrip("/")
    if not expected_issuer or issuer != expected_issuer.rstrip("/"):
        raise JWTError("invalid_token", "issuer mismatch")
    expected_aud = audience or client_id
    aud = payload.get("aud")
    audiences = [aud] if isinstance(aud, str) else list(aud) if isinstance(aud, list) else []
    if expected_aud not in audiences:
        raise JWTError("invalid_token", "audience mismatch")
    if isinstance(aud, list) and len(aud) > 1 and payload.get("azp") != client_id:
        raise JWTError("invalid_token", "authorized party mismatch")
    exp = payload.get("exp")
    if not isinstance(exp, (int, float)) or current > float(exp) + clock_skew:
        raise JWTError("token_expired", "token expired")
    iat = payload.get("iat")
    if iat is not None and isinstance(iat, (int, float)) and float(iat) > current + clock_skew:
        raise JWTError("invalid_token", "token issued in the future")
    nbf = payload.get("nbf")
    if nbf is not None and isinstance(nbf, (int, float)) and float(nbf) > current + clock_skew:
        raise JWTError("invalid_token", "token not valid yet")
    if nonce is not None and payload.get("nonce") != nonce:
        raise JWTError("invalid_token", "nonce mismatch")
    if require_subject and not str(payload.get("sub") or "").strip():
        raise JWTError("invalid_token", "missing subject claim")
    return payload
