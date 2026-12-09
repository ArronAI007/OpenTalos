"""AReaL implementation of the AgentRL remote training-worker contract."""

from __future__ import annotations

import os
import sys

from fastapi import FastAPI

from workers.verl_worker import (
    VerlWorker,
    WorkerConfig,
    create_app as create_training_app,
)


class ArealWorker(VerlWorker):
    """AReaL worker with the same validated job contract as verl.

    The configured command is expected to launch a real AReaL PPOTrainer job on
    Linux CUDA hardware. The worker contributes dataset validation, lifecycle,
    cancellation, artifact normalization and AReaL-specific metrics.
    """


def _config_from_env() -> WorkerConfig:
    config = WorkerConfig.from_env("areal")
    if not config.command:
        areal_config = _env("AGENTRL_AREAL_CONFIG")
        if areal_config:
            config = WorkerConfig(
                data_dir=config.data_dir,
                command=(
                    sys.executable,
                    "-m",
                    "integrations.areal_entrypoint",
                    "--config",
                    areal_config,
                ),
                allow_simulation=config.allow_simulation,
                token=config.token,
                max_dataset_bytes=config.max_dataset_bytes,
                backend_id="areal",
            )
    return config


def create_app(
    *,
    config: WorkerConfig | None = None,
    worker: ArealWorker | None = None,
) -> FastAPI:
    resolved = worker or ArealWorker(
        config or _config_from_env()
    )
    return create_training_app(worker=resolved)


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    return value.strip() if value and value.strip() else default


def main() -> None:
    import uvicorn

    uvicorn.run(
        create_app(config=_config_from_env()),
        host=_env("AGENTRL_AREAL_WORKER_HOST") or "127.0.0.1",
        port=int(_env("AGENTRL_AREAL_WORKER_PORT") or "8422"),
    )


if __name__ == "__main__":
    main()
