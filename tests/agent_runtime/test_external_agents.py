import sys
from pathlib import Path

import pytest

from agent_runtime.external_agents import (
    ConfigTransaction,
    ExternalAgentError,
    probe_version,
    version_at_least,
)


def test_version_probe_and_compatibility() -> None:
    version = probe_version([sys.executable, "-c", "print('1.2.3')"])
    assert version == "1.2.3"
    assert version_at_least(version, "1.2.0")
    assert not version_at_least(version, "2.0.0")
    with pytest.raises(ExternalAgentError):
        probe_version([])


def test_config_transaction_backs_up_and_rolls_back(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text("old", encoding="utf-8")
    transaction = ConfigTransaction(path)
    result = transaction.apply("new")
    assert path.read_text() == "new"
    assert result["existed"] is True
    assert Path(result["backup_path"]).read_text() == "old"
    transaction.rollback()
    assert path.read_text() == "old"


def test_config_transaction_removes_new_file_on_rollback(tmp_path: Path) -> None:
    path = tmp_path / "new" / "config.toml"
    transaction = ConfigTransaction(path)
    transaction.apply("x = 1\n")
    assert path.exists()
    transaction.rollback()
    assert not path.exists()
