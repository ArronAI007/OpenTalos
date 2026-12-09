"""Local authenticated encryption for Agent resources and configuration copies."""

from __future__ import annotations

import base64
import os
import secrets
import time
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


_KEY_BYTES = 32
_NONCE_BYTES = 12
_VERSION = 1
_PREFIX = b"opentalos-agent-secret-v1\0"


class AgentSecretError(RuntimeError):
    """Raised when a local secret key or encrypted value cannot be used."""


class AgentSecretVault:
    def __init__(self, key_path: Path) -> None:
        self.key_path = Path(key_path)
        self._key: bytes | None = None

    def encrypt_text(self, scope: str, value: str) -> str:
        encrypted = self.encrypt_bytes(scope, value.encode("utf-8"))
        return base64.urlsafe_b64encode(encrypted).decode("ascii")

    def decrypt_text(self, scope: str, value: str) -> str:
        try:
            encrypted = base64.urlsafe_b64decode(value.encode("ascii"))
        except (ValueError, UnicodeEncodeError) as error:
            raise AgentSecretError("encrypted Agent text is not valid base64") from error
        return self.decrypt_bytes(scope, encrypted).decode("utf-8")

    def encrypt_bytes(self, scope: str, value: bytes) -> bytes:
        nonce = secrets.token_bytes(_NONCE_BYTES)
        ciphertext = AESGCM(self._get_key(create=True)).encrypt(
            nonce,
            value,
            self._aad(scope),
        )
        return bytes([_VERSION]) + nonce + ciphertext

    def decrypt_bytes(self, scope: str, value: bytes) -> bytes:
        if len(value) <= 1 + _NONCE_BYTES or value[0] != _VERSION:
            raise AgentSecretError("encrypted Agent value has an unsupported format")
        nonce = value[1 : 1 + _NONCE_BYTES]
        ciphertext = value[1 + _NONCE_BYTES :]
        try:
            return AESGCM(self._get_key(create=False)).decrypt(
                nonce,
                ciphertext,
                self._aad(scope),
            )
        except InvalidTag as error:
            raise AgentSecretError(
                "encrypted Agent value could not be authenticated with the local key"
            ) from error

    def _get_key(self, *, create: bool) -> bytes:
        if self._key is not None:
            return self._key
        try:
            key = self.key_path.read_bytes()
        except FileNotFoundError:
            if not create:
                raise AgentSecretError(
                    f"Agent secret key is missing: {self.key_path}"
                ) from None
            key = self._create_key()
        if len(key) != _KEY_BYTES:
            raise AgentSecretError("Agent secret key has an invalid length")
        if os.name != "nt":
            try:
                os.chmod(self.key_path, 0o600)
            except OSError as error:
                raise AgentSecretError("Agent secret key permissions could not be secured") from error
        self._key = key
        return key

    def _create_key(self) -> bytes:
        self.key_path.parent.mkdir(parents=True, exist_ok=True)
        key = secrets.token_bytes(_KEY_BYTES)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        try:
            descriptor = os.open(self.key_path, flags, 0o600)
        except FileExistsError:
            for _ in range(50):
                try:
                    existing = self.key_path.read_bytes()
                except OSError:
                    existing = b""
                if len(existing) == _KEY_BYTES:
                    return existing
                time.sleep(0.01)
            raise AgentSecretError("Agent secret key could not be read")
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(key)
                handle.flush()
                os.fsync(handle.fileno())
        except OSError as error:
            self.key_path.unlink(missing_ok=True)
            raise AgentSecretError("Agent secret key could not be written") from error
        return key

    @staticmethod
    def _aad(scope: str) -> bytes:
        return _PREFIX + scope.encode("utf-8")


__all__ = ["AgentSecretError", "AgentSecretVault"]
