"""Bundle round-trip, encryption, and path safety (015 T049)."""

from __future__ import annotations

import io
import tarfile

import pytest
import zstandard

from sync_platform import bundle


def test_round_trip_preserves_files() -> None:
    files = {"settings.json": b'{"theme":"dark"}', "agents/demo.json": b"{}"}
    blob, sha = bundle.build_bundle(files, "secret")
    assert sha == __import__("hashlib").sha256(blob).hexdigest()
    assert bundle.read_bundle(blob, "secret") == files


def test_wrong_passphrase_fails() -> None:
    blob, _ = bundle.build_bundle({"a.txt": b"x"}, "secret")
    with pytest.raises(bundle.BundleError):
        bundle.read_bundle(blob, "wrong")


def test_tampered_ciphertext_fails() -> None:
    blob, _ = bundle.build_bundle({"a.txt": b"x"}, "secret")
    tampered = blob[:-1] + bytes([blob[-1] ^ 1])
    with pytest.raises(bundle.BundleError):
        bundle.read_bundle(tampered, "secret")


def test_unsafe_manifest_path_is_rejected() -> None:
    # Build an encrypted bundle whose manifest points outside the payload root.
    import base64, json, os

    salt, nonce = os.urandom(16), os.urandom(12)
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        payload = json.dumps({"files": {"../evil": {"sha256": "x", "size": 1}}}).encode()
        info = tarfile.TarInfo("manifest.json"); info.size = len(payload)
        archive.addfile(info, io.BytesIO(payload))
    key = bundle._derive("secret", salt)
    cipher = __import__("cryptography.hazmat.primitives.ciphers.aead", fromlist=["AESGCM"]).AESGCM(key).encrypt(
        nonce, zstandard.ZstdCompressor().compress(buffer.getvalue()), None
    )
    header = json.dumps({
        "schema": bundle.SCHEMA,
        "kdf": {"salt": base64.b64encode(salt).decode()},
        "nonce": base64.b64encode(nonce).decode(),
    }).encode()
    blob = len(header).to_bytes(4, "big") + header + cipher
    with pytest.raises(bundle.BundleError):
        bundle.read_bundle(blob, "secret")


def test_missing_or_empty_passphrase_is_rejected() -> None:
    with pytest.raises(bundle.BundleError):
        bundle.build_bundle({"a": b"1"}, "")
