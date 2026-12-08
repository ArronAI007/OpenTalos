"""Backup bundle creation, encryption, and safe restore (015 T055).

Format: 4-byte big-endian header length + JSON header + AES-256-GCM ciphertext.
The plaintext is a tar.zst archive holding `manifest.json` (sha256/size for each
file) and `payload/<path>` entries. Only relative, non-traversing paths are read.
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import io
import json
import os
import tarfile
import zstandard

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

SCHEMA = "opentalos-backup-v1"
KDF_N = 2**15


class BundleError(ValueError):
    """Raised for corrupt, unreadable, or unsafe bundles."""


def _derive(passphrase: str, salt: bytes) -> bytes:
    return Scrypt(salt=salt, length=32, n=KDF_N, r=8, p=1).derive(passphrase.encode())


def _safe_path(name: str) -> str:
    path = name.replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    if not path or path.startswith("/") or ".." in path.split("/"):
        raise BundleError(f"unsafe bundle path: {name}")
    return path


def _tar_bytes(files: dict[str, bytes]) -> bytes:
    manifest = {
        "files": {
            name: {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
            for name, data in files.items()
        }
    }
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        payload = json.dumps(manifest, ensure_ascii=False).encode()
        _add(archive, "manifest.json", payload)
        for name, data in files.items():
            _add(archive, f"payload/{_safe_path(name)}", data)
    return zstandard.ZstdCompressor(level=10).compress(buffer.getvalue())


def _add(archive: tarfile.TarFile, name: str, data: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mode = 0o600
    archive.addfile(info, io.BytesIO(data))


def build_bundle(files: dict[str, bytes], passphrase: str) -> tuple[bytes, str]:
    """Return (encrypted bundle, sha256 of the ciphertext)."""
    if not passphrase:
        raise BundleError("passphrase is required")
    plaintext = _tar_bytes(files)
    salt = os.urandom(16)
    nonce = os.urandom(12)
    key = _derive(passphrase, salt)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, None)
    header = {
        "schema": SCHEMA,
        "created_at": datetime.datetime.now(datetime.UTC).replace(microsecond=0).isoformat(),
        "kdf": {"name": "scrypt", "n": KDF_N, "r": 8, "p": 1, "salt": base64.b64encode(salt).decode()},
        "nonce": base64.b64encode(nonce).decode(),
    }
    header_bytes = json.dumps(header, ensure_ascii=False).encode()
    blob = len(header_bytes).to_bytes(4, "big") + header_bytes + ciphertext
    return blob, hashlib.sha256(blob).hexdigest()


def read_bundle(blob: bytes, passphrase: str) -> dict[str, bytes]:
    try:
        length = int.from_bytes(blob[:4], "big")
        header = json.loads(blob[4 : 4 + length])
        ciphertext = blob[4 + length :]
        salt = base64.b64decode(header["kdf"]["salt"])
        nonce = base64.b64decode(header["nonce"])
        key = _derive(passphrase, salt)
        plaintext = AESGCM(key).decrypt(nonce, ciphertext, None)
    except (InvalidTag, KeyError, ValueError, IndexError, json.JSONDecodeError) as error:
        raise BundleError("cannot decrypt bundle (wrong passphrase or corrupt data)") from error
    try:
        archive = tarfile.open(fileobj=io.BytesIO(zstandard.ZstdDecompressor().decompress(plaintext)))
    except (zstandard.ZstdError, tarfile.TarError) as error:
        raise BundleError("cannot read bundle archive") from error
    with archive:
        try:
            manifest = json.loads(archive.extractfile("manifest.json").read())  # type: ignore[union-attr]
        except (KeyError, AttributeError, json.JSONDecodeError) as error:
            raise BundleError("bundle manifest is missing") from error
        files: dict[str, bytes] = {}
        for name, meta in manifest.get("files", {}).items():
            clean = _safe_path(name)
            member = archive.extractfile(f"payload/{clean}")
            if member is None:
                raise BundleError(f"bundle is missing {name}")
            data = member.read()
            if hashlib.sha256(data).hexdigest() != meta.get("sha256") or len(data) != meta.get("size"):
                raise BundleError(f"bundle checksum mismatch for {name}")
            files[clean] = data
    return files
