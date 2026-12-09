"""Immutable, signed model artifact registry adapters."""

from __future__ import annotations

import gzip
import hashlib
import importlib.util
import json
import os
import re
import shutil
import tarfile
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

from domain import RegistryCapability


_LABEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$")


class RegistryError(RuntimeError):
    pass


class RegistryConflict(RegistryError):
    pass


class ModelArtifactRegistry(Protocol):
    capability: RegistryCapability

    def publish(
        self,
        *,
        evaluation_id: str,
        label: str,
        channel: str,
        artifact: dict[str, Any],
        metadata: dict[str, Any],
    ) -> dict[str, Any]: ...

    def activate(self, label: str, channel: str) -> dict[str, Any]: ...

    def verify(self, label: str) -> dict[str, Any]: ...


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _canonical(value: dict[str, Any]) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".tmp-{uuid.uuid4().hex}")
    temporary.write_bytes(data)
    os.replace(temporary, path)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _validate_label(label: str) -> str:
    if not _LABEL.fullmatch(label):
        raise RegistryError(
            "release labels may contain only letters, digits, dot, dash and underscore"
        )
    return label


class Ed25519Signer:
    def __init__(self, private_key_path: Path) -> None:
        try:
            from cryptography.hazmat.primitives import serialization
            from cryptography.hazmat.primitives.asymmetric.ed25519 import (
                Ed25519PrivateKey,
            )
        except ImportError as error:
            raise RegistryError(
                "install the registry extra: uv sync --directory agentrl --extra registry"
            ) from error
        self._serialization = serialization
        self.path = Path(private_key_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            self.private_key = serialization.load_pem_private_key(
                self.path.read_bytes(), password=None
            )
        else:
            self.private_key = Ed25519PrivateKey.generate()
            data = self.private_key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.PKCS8,
                encryption_algorithm=serialization.NoEncryption(),
            )
            self.path.write_bytes(data)
            self.path.chmod(0o600)
        if not hasattr(self.private_key, "sign"):
            raise RegistryError("configured signing key is not an Ed25519 private key")

    def sign(self, payload: bytes) -> tuple[str, str, str]:
        signature = self.private_key.sign(payload)
        public = self.private_key.public_key().public_bytes(
            encoding=self._serialization.Encoding.PEM,
            format=self._serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        public_der = self.private_key.public_key().public_bytes(
            encoding=self._serialization.Encoding.DER,
            format=self._serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        return (
            signature.hex(),
            public.decode("ascii"),
            hashlib.sha256(public_der).hexdigest(),
        )

    @staticmethod
    def verify(payload: bytes, manifest: dict[str, Any]) -> None:
        try:
            from cryptography.exceptions import InvalidSignature
            from cryptography.hazmat.primitives import serialization
            from cryptography.hazmat.primitives.asymmetric.ed25519 import (
                Ed25519PublicKey,
            )
        except ImportError as error:
            raise RegistryError(
                "install the registry extra to verify signed artifacts"
            ) from error
        signature = manifest.get("signature")
        if not isinstance(signature, dict):
            raise RegistryError("release manifest has no signature")
        public_pem = signature.get("public_key")
        value = signature.get("value")
        if not isinstance(public_pem, str) or not isinstance(value, str):
            raise RegistryError("release signature is incomplete")
        key = serialization.load_pem_public_key(public_pem.encode("ascii"))
        if not isinstance(key, Ed25519PublicKey):
            raise RegistryError("release signature does not use Ed25519")
        try:
            key.verify(bytes.fromhex(value), payload)
        except (ValueError, InvalidSignature) as error:
            raise RegistryError("release signature verification failed") from error
        fingerprint = hashlib.sha256(
            key.public_bytes(
                encoding=serialization.Encoding.DER,
                format=serialization.PublicFormat.SubjectPublicKeyInfo,
            )
        ).hexdigest()
        if fingerprint != signature.get("public_key_sha256"):
            raise RegistryError("release public-key fingerprint mismatch")


@dataclass
class LocalArtifactRegistry:
    root: Path
    signing_key_path: Path | None = None

    def __post_init__(self) -> None:
        self.root = Path(self.root)
        self.root.mkdir(parents=True, exist_ok=True)
        available = importlib.util.find_spec("cryptography") is not None
        self.capability = RegistryCapability(
            backend="local",
            available=available,
            reason=(
                None
                if available
                else "install the registry extra for Ed25519 signing"
            ),
            capabilities=[
                "immutable",
                "content_addressed",
                "ed25519",
                "rollback",
                "local",
            ],
        )

    def publish(
        self,
        *,
        evaluation_id: str,
        label: str,
        channel: str,
        artifact: dict[str, Any],
        metadata: dict[str, Any],
    ) -> dict[str, Any]:
        if not self.capability.available:
            raise RegistryError(self.capability.reason or "registry unavailable")
        label = _validate_label(label)
        channel = _validate_label(channel)
        if artifact.get("simulated") is True:
            raise RegistryError("simulated artifacts cannot be published")
        source_path = Path(str(artifact.get("path") or "")).expanduser()
        if not source_path.exists():
            raise RegistryError(f"artifact path does not exist: {source_path}")
        if source_path.is_symlink():
            raise RegistryError("artifact paths must not be symlinks")
        expected_sha = str(artifact.get("sha256") or "").lower() or None
        if source_path.is_file() and expected_sha:
            actual_sha = _sha256_file(source_path)
            if actual_sha != expected_sha:
                raise RegistryError(
                    f"artifact digest mismatch: expected {expected_sha}, got {actual_sha}"
                )
        releases_dir = self.root / "releases"
        releases_dir.mkdir(parents=True, exist_ok=True)
        final_dir = releases_dir / label
        if final_dir.exists():
            manifest = self.verify(label)
            if (
                manifest.get("evaluation_id") == evaluation_id
                and manifest.get("registry") == "local"
            ):
                return self._record(label, channel)
            raise RegistryConflict(f"release label already exists: {label}")

        staging = releases_dir / f".staging-{uuid.uuid4().hex}"
        staging.mkdir(parents=False)
        try:
            artifact_info = self._package_artifact(source_path, staging, artifact)
            payload = {
                "schema": "opentalos-model-release-v1",
                "label": label,
                "channel": channel,
                "evaluation_id": evaluation_id,
                "registry": "local",
                "artifact": artifact_info,
                "metadata": metadata,
                "created_at": _utc_now(),
            }
            signer = Ed25519Signer(
                self.signing_key_path
                or self.root / "keys" / "ed25519-private.pem"
            )
            signature, public_key, fingerprint = signer.sign(_canonical(payload))
            manifest = {
                **payload,
                "signature": {
                    "algorithm": "Ed25519",
                    "value": signature,
                    "public_key": public_key,
                    "public_key_sha256": fingerprint,
                },
            }
            _write_atomic(
                staging / "manifest.json",
                json.dumps(
                    manifest,
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                ).encode("utf-8")
                + b"\n",
            )
            os.replace(staging, final_dir)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        self.activate(label, channel)
        return self._record(label, channel)

    def activate(self, label: str, channel: str) -> dict[str, Any]:
        label = _validate_label(label)
        channel = _validate_label(channel)
        manifest = self.verify(label)
        pointer = {
            "schema": "opentalos-model-channel-v1",
            "channel": channel,
            "label": label,
            "digest": manifest["artifact"]["sha256"],
            "updated_at": _utc_now(),
        }
        _write_atomic(
            self.root / "channels" / f"{channel}.json",
            json.dumps(pointer, indent=2, sort_keys=True).encode("utf-8") + b"\n",
        )
        return pointer

    def verify(self, label: str) -> dict[str, Any]:
        label = _validate_label(label)
        path = self.root / "releases" / label / "manifest.json"
        try:
            manifest = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise RegistryError(f"release manifest is unavailable: {label}") from error
        if not isinstance(manifest, dict):
            raise RegistryError("release manifest must be a JSON object")
        signature = manifest.get("signature")
        if not isinstance(signature, dict):
            raise RegistryError("release manifest is unsigned")
        payload = {
            key: value
            for key, value in manifest.items()
            if key != "signature"
        }
        Ed25519Signer.verify(_canonical(payload), manifest)
        trusted_fingerprint = (
            os.environ.get("AGENTRL_REGISTRY_TRUSTED_KEY_SHA256") or ""
        ).strip().lower()
        actual_fingerprint = str(
            signature.get("public_key_sha256") or ""
        ).lower()
        if trusted_fingerprint and actual_fingerprint != trusted_fingerprint:
            raise RegistryError("release signing key is not trusted")
        artifact = manifest.get("artifact")
        if not isinstance(artifact, dict):
            raise RegistryError("release manifest has no artifact")
        artifact_path = self.root / "releases" / label / str(artifact["path"])
        if not artifact_path.is_file():
            raise RegistryError("signed artifact payload is missing")
        actual = _sha256_file(artifact_path)
        if actual != artifact.get("sha256"):
            raise RegistryError("signed artifact digest does not match payload")
        return manifest

    def _package_artifact(
        self,
        source: Path,
        staging: Path,
        artifact: dict[str, Any],
    ) -> dict[str, Any]:
        artifact_dir = staging / "artifact"
        artifact_dir.mkdir()
        if source.is_file():
            target = artifact_dir / source.name
            shutil.copyfile(source, target)
            files = [
                {
                    "path": source.name,
                    "size": target.stat().st_size,
                    "sha256": _sha256_file(target),
                }
            ]
            relative = f"artifact/{source.name}"
            kind = "file"
        elif source.is_dir():
            target = artifact_dir / "artifact.tar.gz"
            files = _deterministic_tar_gz(source, target)
            relative = "artifact/artifact.tar.gz"
            kind = "directory-tar-gzip"
        else:
            raise RegistryError("artifact must be a regular file or directory")
        return {
            "name": str(artifact.get("name") or source.name),
            "kind": kind,
            "path": relative,
            "sha256": _sha256_file(staging / relative),
            "size": (staging / relative).stat().st_size,
            "files": files,
        }

    def _record(self, label: str, channel: str) -> dict[str, Any]:
        manifest = self.verify(label)
        return {
            "registry": "local",
            "label": label,
            "channel": channel,
            "digest": manifest["artifact"]["sha256"],
            "revision": f"local:{label}",
            "path": str(self.root / "releases" / label),
            "manifest": manifest,
        }


def _deterministic_tar_gz(source: Path, target: Path) -> list[dict[str, Any]]:
    files: list[dict[str, Any]] = []
    entries = sorted(
        (path for path in source.rglob("*") if path.is_file()),
        key=lambda path: path.relative_to(source).as_posix(),
    )
    if any(path.is_symlink() for path in entries):
        raise RegistryError("artifact directories must not contain symlinks")
    with target.open("wb") as raw:
        with gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as compressed:
            with tarfile.open(fileobj=compressed, mode="w", format=tarfile.PAX_FORMAT) as tar:
                for path in entries:
                    relative = path.relative_to(source).as_posix()
                    info = tar.gettarinfo(str(path), arcname=f"artifact/{relative}")
                    info.uid = 0
                    info.gid = 0
                    info.uname = ""
                    info.gname = ""
                    info.mtime = 0
                    info.mode = 0o755 if os.access(path, os.X_OK) else 0o644
                    with path.open("rb") as handle:
                        tar.addfile(info, handle)
                    files.append(
                        {
                            "path": relative,
                            "size": path.stat().st_size,
                            "sha256": _sha256_file(path),
                        }
                    )
    return files


class HuggingFaceArtifactRegistry:
    def __init__(
        self,
        local: LocalArtifactRegistry,
        *,
        repo_id: str | None,
        token: str | None,
        api_factory: Any | None = None,
    ) -> None:
        self.local = local
        self.repo_id = repo_id
        self.token = token
        installed = importlib.util.find_spec("huggingface_hub") is not None
        available = bool(repo_id and token and (installed or api_factory))
        reason = None
        if not repo_id:
            reason = "set AGENTRL_HF_REPO_ID"
        elif not token:
            reason = "set AGENTRL_HF_TOKEN"
        elif not installed and api_factory is None:
            reason = "install the registry extra for huggingface_hub"
        self._api_factory = api_factory
        self.capability = RegistryCapability(
            backend="huggingface",
            available=available,
            reason=reason,
            capabilities=[
                "immutable_tags",
                "content_addressed",
                "ed25519",
                "rollback",
                "huggingface",
            ],
        )

    def _api(self) -> Any:
        if self._api_factory is not None:
            return self._api_factory()
        from huggingface_hub import HfApi

        return HfApi(token=self.token)

    def publish(
        self,
        *,
        evaluation_id: str,
        label: str,
        channel: str,
        artifact: dict[str, Any],
        metadata: dict[str, Any],
    ) -> dict[str, Any]:
        if not self.capability.available:
            raise RegistryError(self.capability.reason or "registry unavailable")
        api = self._api()
        tag = f"agentrl-{label}"
        try:
            api.repo_info(repo_id=self.repo_id, revision=tag, repo_type="model")
        except Exception as error:
            message = str(error).lower()
            if "not found" not in message and "404" not in message:
                raise RegistryError(
                    f"could not inspect Hugging Face release tag: {error}"
                ) from error
        else:
            raise RegistryConflict(
                f"Hugging Face release tag already exists: {tag}"
            )
        local_record = self.local.publish(
            evaluation_id=evaluation_id,
            label=label,
            channel=channel,
            artifact=artifact,
            metadata={**metadata, "remote_registry": "huggingface"},
        )
        api.upload_folder(
            repo_id=self.repo_id,
            repo_type="model",
            folder_path=local_record["path"],
            path_in_repo=f"releases/{label}",
            commit_message=f"AgentRL release {label}",
        )
        api.create_tag(
            repo_id=self.repo_id,
            tag=tag,
            repo_type="model",
            revision="main",
        )
        pointer = self._channel_pointer(label, channel, local_record["digest"])
        self._upload_pointer(api, channel, pointer)
        return {**local_record, "registry": "huggingface", "revision": tag}

    def activate(self, label: str, channel: str) -> dict[str, Any]:
        if not self.capability.available:
            raise RegistryError(self.capability.reason or "registry unavailable")
        manifest = self.local.verify(label)
        pointer = self._channel_pointer(label, channel, manifest["artifact"]["sha256"])
        self._upload_pointer(self._api(), channel, pointer)
        return pointer

    def verify(self, label: str) -> dict[str, Any]:
        return self.local.verify(label)

    @staticmethod
    def _channel_pointer(label: str, channel: str, digest: str) -> dict[str, Any]:
        return {
            "schema": "opentalos-model-channel-v1",
            "channel": channel,
            "label": label,
            "digest": digest,
            "updated_at": _utc_now(),
        }

    def _upload_pointer(
        self,
        api: Any,
        channel: str,
        pointer: dict[str, Any],
    ) -> None:
        api.upload_file(
            repo_id=self.repo_id,
            repo_type="model",
            path_or_fileobj=json.dumps(
                pointer, indent=2, sort_keys=True
            ).encode("utf-8"),
            path_in_repo=f"channels/{channel}.json",
            commit_message=f"AgentRL activate {pointer['label']} for {channel}",
        )


def build_artifact_registry(data_dir: Path) -> ModelArtifactRegistry:
    root = Path(
        os.environ.get("AGENTRL_MODEL_REGISTRY_DIR")
        or Path(data_dir) / "model-registry"
    )
    key_path = Path(
        os.environ.get("AGENTRL_REGISTRY_SIGNING_KEY")
        or root / "keys" / "ed25519-private.pem"
    )
    local = LocalArtifactRegistry(root, key_path)
    if (
        os.environ.get("AGENTRL_MODEL_REGISTRY_BACKEND", "local").lower()
        == "huggingface"
    ):
        return HuggingFaceArtifactRegistry(
            local,
            repo_id=os.environ.get("AGENTRL_HF_REPO_ID"),
            token=os.environ.get("AGENTRL_HF_TOKEN"),
        )
    return local
