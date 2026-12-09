"""Preflight checks for real verl/AReaL GPU workers."""

from __future__ import annotations

import argparse
import importlib.metadata
import importlib.util
import json
import os
import platform
import shutil
import subprocess
from typing import Any


def _version(distribution: str) -> str | None:
    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        return None


def preflight(backend: str) -> dict[str, Any]:
    result: dict[str, Any] = {
        "backend": backend,
        "platform": platform.platform(),
        "python": platform.python_version(),
        "cuda_visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES"),
        "nvidia_smi": shutil.which("nvidia-smi"),
        "torch": _version("torch"),
        "backend_package": _version(backend),
        "backend_importable": importlib.util.find_spec(backend) is not None,
        "cuda_available": False,
        "cuda_devices": [],
        "errors": [],
    }
    try:
        import torch
    except ImportError:
        result["errors"].append("torch is not installed")
    else:
        result["cuda_available"] = bool(torch.cuda.is_available())
        if torch.cuda.is_available():
            result["cuda_devices"] = [
                torch.cuda.get_device_name(index)
                for index in range(torch.cuda.device_count())
            ]
        else:
            result["errors"].append("torch.cuda.is_available() is false")
    if not result["cuda_available"]:
        result["errors"].append("no CUDA accelerator is available")
    if not result["backend_importable"]:
        result["errors"].append(f"{backend} is not importable")
    if shutil.which("nvidia-smi"):
        try:
            result["nvidia_smi_summary"] = subprocess.run(
                [
                    "nvidia-smi",
                    "--query-gpu=name,memory.total,driver_version",
                    "--format=csv,noheader",
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=10,
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError) as error:
            result["errors"].append(f"nvidia-smi failed: {error}")
    result["ready"] = not result["errors"]
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend", choices=["verl", "areal"], required=True)
    args = parser.parse_args()
    result = preflight(args.backend)
    print(json.dumps(result, indent=2, sort_keys=True))
    raise SystemExit(0 if result["ready"] else 2)


if __name__ == "__main__":
    main()
