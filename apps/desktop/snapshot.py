"""Snapshot Agent configuration files and restore them on quit (015 US2).

Only files that OpenTalos manages are captured; restoring writes back the exact
bytes from the snapshot and removes files that did not exist when it was taken.
"""

from __future__ import annotations

import datetime
import json
import os
import shutil
from collections.abc import Mapping
from pathlib import Path


class AgentSnapshot:
    def __init__(self, data_dir: Path, paths: Mapping[str, Path]) -> None:
        self.root = Path(data_dir) / "agent-snapshots"
        self.paths = {str(key): Path(value).expanduser() for key, value in paths.items()}

    def capture(self) -> Path:
        stamp = datetime.datetime.now(datetime.UTC).strftime("%Y%m%dT%H%M%S%fZ")
        target = self.root / stamp
        files = target / "files"
        files.mkdir(parents=True, exist_ok=True)
        meta: dict = {"created_at": stamp, "entries": []}
        for agent_id, path in self.paths.items():
            existed = path.is_file()
            meta["entries"].append({"agent_id": agent_id, "path": str(path), "existed": existed})
            if existed:
                shutil.copyfile(path, files / f"{agent_id}.bin")
        (target / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2))
        return target

    def latest(self) -> Path | None:
        if not self.root.is_dir():
            return None
        candidates = sorted(entry for entry in self.root.iterdir() if entry.is_dir())
        return candidates[-1] if candidates else None

    def restore(self, snapshot: Path | None = None) -> dict:
        source = Path(snapshot) if snapshot is not None else self.latest()
        if source is None or not (source / "meta.json").is_file():
            return {"restored": 0}
        meta = json.loads((source / "meta.json").read_text())
        restored = 0
        for entry in meta.get("entries", []):
            path = Path(entry["path"]).expanduser()
            backup = source / "files" / f"{entry['agent_id']}.bin"
            if entry.get("existed") and backup.is_file():
                path.parent.mkdir(parents=True, exist_ok=True)
                temporary = path.with_suffix(path.suffix + ".opentalos-restore")
                shutil.copyfile(backup, temporary)
                os.replace(temporary, path)
                restored += 1
            elif not entry.get("existed") and path.exists():
                path.unlink()
                restored += 1
        return {"restored": restored}
