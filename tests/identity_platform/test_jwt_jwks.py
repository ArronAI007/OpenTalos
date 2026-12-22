"""JWT/JWKS/PKCE validation (018 T006/T007)."""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from identity_platform.jwt import (
    JWKSCache,
    JWTError,
    generate_pkce_pair,
    verify_jwt,
)
from jwt_fixtures import ec as _ec
from jwt_fixtures import ec_jwk as _ec_jwk
from jwt_fixtures import rsa as _rsa
from jwt_fixtures import sign_ec, sign_rsa


def _cache(mock, clock=lambda: 1000.0) -> JWKSCache:
    return JWKSCache(transport=mock.transport(), clock=clock, cache_ttl=3600)


def test_rsa_and_ec_signature_validation_and_pkce(mock_oidc) -> None:
    mock = mock_oidc
    now = int(time.time())
    payload = {"iss": mock.issuer, "aud": mock.client_id, "sub": "u1", "iat": now, "exp": now + 300}
    token = sign_rsa(mock.private_key, mock.kid, payload)
    claims = verify_jwt(token, expected_issuer=mock.issuer, client_id=mock.client_id,
                        jwks_cache=_cache(mock), now=float(now))
    assert claims["sub"] == "u1"
    # ES256
    ec_key = _ec.generate_private_key(_ec.SECP256R1())
    ec_token = sign_ec(ec_key, "ec-1", payload, "ES256")
    cache = _cache(mock)
    cache._jwks[f"{mock.issuer}/jwks"] = (1000.0, {"keys": [_ec_jwk(ec_key, "ec-1")]})
    claims_ec = verify_jwt(ec_token, expected_issuer=mock.issuer, client_id=mock.client_id,
                           jwks_cache=cache, jwks_uri=f"{mock.issuer}/jwks", now=float(now))
    assert claims_ec["sub"] == "u1"
    verifier, challenge = generate_pkce_pair()
    assert len(verifier) >= 43 and "=" not in challenge


def test_alg_none_and_invalid_signature_rejected(mock_oidc) -> None:
    mock = mock_oidc
    now = int(time.time())
    payload = {"iss": mock.issuer, "aud": mock.client_id, "sub": "u1", "iat": now, "exp": now + 300}
    none_token = f"{__import__('base64').urlsafe_b64encode(b'{\"alg\":\"none\"}').rstrip(b'=').decode()}.x.y"
    with pytest.raises(JWTError):
        verify_jwt(none_token, expected_issuer=mock.issuer, client_id=mock.client_id,
                   jwks_cache=_cache(mock), now=float(now))
    token = sign_rsa(mock.private_key, mock.kid, payload)
    with pytest.raises(JWTError):
        verify_jwt(token + "tamper", expected_issuer=mock.issuer, client_id=mock.client_id,
                   jwks_cache=_cache(mock), now=float(now))


def test_claims_validation_aud_exp_skew_nonce_and_multiaud(mock_oidc) -> None:
    mock = mock_oidc
    now = int(time.time())
    base = {"iss": mock.issuer, "aud": mock.client_id, "sub": "u1", "iat": now, "exp": now + 300}
    cache = _cache(mock)
    # expired beyond skew
    expired = sign_rsa(mock.private_key, mock.kid, {**base, "exp": now - 120})
    with pytest.raises(JWTError) as err:
        verify_jwt(expired, expected_issuer=mock.issuer, client_id=mock.client_id,
                   jwks_cache=cache, clock_skew=60, now=float(now))
    assert err.value.code == "token_expired"
    # within skew accepted
    within = sign_rsa(mock.private_key, mock.kid, {**base, "exp": now - 30})
    assert verify_jwt(within, expected_issuer=mock.issuer, client_id=mock.client_id,
                      jwks_cache=cache, clock_skew=60, now=float(now))["sub"] == "u1"
    # issuer/audience mismatch
    for bad in ({"iss": "https://other.test"}, {"aud": "other-client"}):
        token = sign_rsa(mock.private_key, mock.kid, {**base, **bad})
        with pytest.raises(JWTError):
            verify_jwt(token, expected_issuer=mock.issuer, client_id=mock.client_id,
                       jwks_cache=cache, now=float(now))
    # nonce mismatch
    token = sign_rsa(mock.private_key, mock.kid, {**base, "nonce": "n1"})
    assert verify_jwt(token, expected_issuer=mock.issuer, client_id=mock.client_id,
                      jwks_cache=cache, nonce="n1", now=float(now))["nonce"] == "n1"
    with pytest.raises(JWTError):
        verify_jwt(token, expected_issuer=mock.issuer, client_id=mock.client_id,
                   jwks_cache=cache, nonce="n2", now=float(now))
    # multi aud requires azp
    multi = sign_rsa(mock.private_key, mock.kid, {**base, "aud": [mock.client_id, "other"]})
    with pytest.raises(JWTError):
        verify_jwt(multi, expected_issuer=mock.issuer, client_id=mock.client_id,
                   jwks_cache=cache, now=float(now))
    multi_ok = sign_rsa(mock.private_key, mock.kid, {**base, "aud": [mock.client_id, "other"], "azp": mock.client_id})
    assert verify_jwt(multi_ok, expected_issuer=mock.issuer, client_id=mock.client_id,
                      jwks_cache=cache, now=float(now))["azp"] == mock.client_id


def test_unknown_kid_refreshes_once_and_failures_reject(mock_oidc) -> None:
    mock = mock_oidc
    now = int(time.time())
    base = {"iss": mock.issuer, "aud": mock.client_id, "sub": "u1", "iat": now, "exp": now + 300}
    clock_value = [1000.0]
    cache = JWKSCache(transport=mock.transport(), clock=lambda: clock_value[0], cache_ttl=0)
    token = sign_rsa(mock.private_key, "rotated-kid", base)
    # cache initially has old kid; force refresh returns new jwks; update mock key id
    mock.kid = "rotated-kid"
    claims = verify_jwt(token, expected_issuer=mock.issuer, client_id=mock.client_id,
                        jwks_cache=cache, now=float(now))
    assert claims["sub"] == "u1"
    # unknown kid still not in jwks -> rejected
    other = _rsa.generate_private_key(public_exponent=65537, key_size=2048)
    token2 = sign_rsa(other, "missing-kid", base)
    with pytest.raises(JWTError):
        verify_jwt(token2, expected_issuer=mock.issuer, client_id=mock.client_id,
                   jwks_cache=cache, now=float(now))
    # jwks unreachable -> rejected
    mock.jwks_fail = True
    cache._jwks.clear()
    token3 = sign_rsa(mock.private_key, "rsa-1", base)
    with pytest.raises(JWTError):
        verify_jwt(token3, expected_issuer=mock.issuer, client_id=mock.client_id,
                   jwks_cache=cache, now=float(now))
