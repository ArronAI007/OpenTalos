"""Local JWT signing/JWK helpers for identity tests (avoid importing nested conftest)."""

from __future__ import annotations

import json

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa, utils
from identity_platform.jwt import b64url_encode


def int_b64(value: int) -> str:
    length = max(1, (value.bit_length() + 7) // 8)
    return b64url_encode(value.to_bytes(length, "big"))


def rsa_jwk(private_key, kid: str) -> dict:
    numbers = private_key.public_key().public_numbers()
    return {
        "kty": "RSA", "kid": kid, "use": "sig", "alg": "RS256",
        "n": int_b64(numbers.n), "e": int_b64(numbers.e),
    }


def ec_jwk(private_key, kid: str, crv: str = "P-256") -> dict:
    numbers = private_key.public_key().public_numbers()
    return {
        "kty": "EC", "kid": kid, "crv": crv, "use": "sig",
        "x": int_b64(numbers.x), "y": int_b64(numbers.y),
    }


def sign_rsa(private_key, kid: str, payload: dict, alg: str = "RS256") -> str:
    header = {"alg": alg, "kid": kid, "typ": "JWT"}
    h = b64url_encode(json.dumps(header, separators=(",", ":")).encode())
    p = b64url_encode(json.dumps(payload, separators=(",", ":")).encode())
    signing_input = f"{h}.{p}".encode()
    hash_cls = {"RS256": hashes.SHA256, "RS384": hashes.SHA384, "RS512": hashes.SHA512}[alg]
    signature = private_key.sign(signing_input, padding.PKCS1v15(), hash_cls())
    return f"{h}.{p}.{b64url_encode(signature)}"


def sign_ec(private_key, kid: str, payload: dict, alg: str = "ES256") -> str:
    header = {"alg": alg, "kid": kid, "typ": "JWT"}
    h = b64url_encode(json.dumps(header, separators=(",", ":")).encode())
    p = b64url_encode(json.dumps(payload, separators=(",", ":")).encode())
    signing_input = f"{h}.{p}".encode()
    hash_cls = {"ES256": hashes.SHA256, "ES384": hashes.SHA384, "ES512": hashes.SHA512}[alg]
    der = private_key.sign(signing_input, ec.ECDSA(hash_cls()))
    r, s = utils.decode_dss_signature(der)
    size = (private_key.curve.key_size + 7) // 8
    raw = r.to_bytes(size, "big") + s.to_bytes(size, "big")
    return f"{h}.{p}.{b64url_encode(raw)}"


__all__ = ["ec", "ec_jwk", "rsa", "rsa_jwk", "sign_ec", "sign_rsa"]
