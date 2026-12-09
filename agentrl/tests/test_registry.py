import hashlib
import json
from pathlib import Path

import pytest

from registry import (
    HuggingFaceArtifactRegistry,
    LocalArtifactRegistry,
    RegistryConflict,
    RegistryError,
)


pytest.importorskip("cryptography")


def _artifact(path: Path, payload: bytes) -> dict:
    path.write_bytes(payload)
    return {
        "name": "policy",
        "path": str(path),
        "sha256": hashlib.sha256(payload).hexdigest(),
    }


def test_local_registry_signs_immutable_release_and_supports_rollback(
    tmp_path: Path,
) -> None:
    registry = LocalArtifactRegistry(
        tmp_path / "registry",
        tmp_path / "keys" / "release.pem",
    )
    first = registry.publish(
        evaluation_id="eval-1",
        label="rl-v1",
        channel="production",
        artifact=_artifact(tmp_path / "policy-v1.bin", b"policy-v1"),
        metadata={"candidate_model": "model-v1"},
    )
    second = registry.publish(
        evaluation_id="eval-2",
        label="rl-v2",
        channel="staging",
        artifact=_artifact(tmp_path / "policy-v2.bin", b"policy-v2"),
        metadata={"candidate_model": "model-v2"},
    )
    assert first["revision"] == "local:rl-v1"
    assert second["revision"] == "local:rl-v2"

    manifest = registry.verify("rl-v1")
    assert manifest["artifact"]["sha256"] == first["digest"]
    assert manifest["signature"]["algorithm"] == "Ed25519"

    registry.activate("rl-v1", "production")
    pointer = json.loads(
        (tmp_path / "registry" / "channels" / "production.json").read_text()
    )
    assert pointer["label"] == "rl-v1"

    with pytest.raises(RegistryConflict):
        registry.publish(
            evaluation_id="eval-3",
            label="rl-v1",
            channel="production",
            artifact=_artifact(tmp_path / "other.bin", b"other"),
            metadata={},
        )


def test_registry_rejects_simulated_and_tampered_artifacts(tmp_path: Path) -> None:
    registry = LocalArtifactRegistry(tmp_path / "registry")
    with pytest.raises(RegistryError, match="simulated"):
        registry.publish(
            evaluation_id="eval",
            label="fake",
            channel="production",
            artifact={
                "name": "fake",
                "path": str(tmp_path / "fake.bin"),
                "sha256": "0" * 64,
                "simulated": True,
            },
            metadata={},
        )

    artifact = _artifact(tmp_path / "policy.bin", b"original")
    registry.publish(
        evaluation_id="eval",
        label="tamper",
        channel="production",
        artifact=artifact,
        metadata={},
    )
    stored = (
        tmp_path / "registry" / "releases" / "tamper" / "artifact" / "policy.bin"
    )
    stored.write_bytes(b"tampered")
    with pytest.raises(RegistryError, match="digest"):
        registry.verify("tamper")


def test_huggingface_registry_publishes_signed_bundle_and_channel(
    tmp_path: Path,
) -> None:
    calls = []

    class FakeApi:
        def repo_info(self, **kwargs):
            calls.append(("repo_info", kwargs))
            raise RuntimeError("tag not found")

        def upload_folder(self, **kwargs):
            calls.append(("upload_folder", kwargs))

        def create_tag(self, **kwargs):
            calls.append(("create_tag", kwargs))

        def upload_file(self, **kwargs):
            calls.append(("upload_file", kwargs))

    local = LocalArtifactRegistry(tmp_path / "local")
    registry = HuggingFaceArtifactRegistry(
        local,
        repo_id="org/model",
        token="hf-secret",
        api_factory=FakeApi,
    )
    artifact = _artifact(tmp_path / "policy.bin", b"policy")
    published = registry.publish(
        evaluation_id="eval",
        label="hf-v1",
        channel="production",
        artifact=artifact,
        metadata={"dataset_id": "data"},
    )
    assert published["registry"] == "huggingface"
    assert published["revision"] == "agentrl-hf-v1"
    assert [name for name, _ in calls] == [
        "repo_info",
        "upload_folder",
        "create_tag",
        "upload_file",
    ]
    pointer = json.loads(calls[-1][1]["path_or_fileobj"])
    assert pointer["label"] == "hf-v1"
