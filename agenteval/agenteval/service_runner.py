"""Uvicorn launcher for the local evaluation service."""

from __future__ import annotations

import os

import uvicorn


def main() -> None:
    uvicorn.run(
        "agenteval.service:app",
        host=os.environ.get("OPENTALOS_EVAL_HOST", "127.0.0.1"),
        port=int(os.environ.get("OPENTALOS_EVAL_PORT", "8440")),
    )


if __name__ == "__main__":
    main()
