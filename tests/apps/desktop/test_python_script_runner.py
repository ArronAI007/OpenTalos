import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]


def _run_candidate(tmp_path: Path, source: str) -> subprocess.CompletedProcess[str]:
    script = tmp_path / "candidate.py"
    script.write_text(source, encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
    return subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "apps" / "desktop" / "main.py"),
            "--internal-python-script",
            str(script),
        ],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
    )


def test_internal_python_script_mode_runs_candidate(tmp_path: Path) -> None:
    result = _run_candidate(tmp_path, "print('ok')\n")
    assert result.returncode == 0
    assert result.stdout.strip() == "ok"


def test_internal_python_script_mode_propagates_failure(tmp_path: Path) -> None:
    result = _run_candidate(tmp_path, "print('bad')\nraise SystemExit(1)\n")
    assert result.returncode == 1
