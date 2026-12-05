#!/usr/bin/env python3
"""Concurrent Session write smoke test for the runtime ledger."""

from __future__ import annotations

import argparse
import threading
import time
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))
from agent_runtime.sessions import SessionStore  # noqa: E402


def worker(store: SessionStore, index: int, seconds: float, errors: list[BaseException]) -> None:
    try:
        session = store.create_session(f"load-{index}-{time.time_ns()}")
        store.start_session(session["id"])
        turn = store.start_turn(session["id"])
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            store.events.append(session["id"], "tool.started", {"tool": "load"})
            store.events.append(session["id"], "tool.finished", {"tool": "load", "ok": True})
            store.record_usage(session["id"], model="load", input_tokens=10, output_tokens=2)
        store.finish_turn(session["id"], turn["id"])
        store.transition(session["id"], "idle")
    except BaseException as error:  # noqa: BLE001
        errors.append(error)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sessions", type=int, default=10)
    parser.add_argument("--seconds", type=float, default=5)
    parser.add_argument("--db", type=Path, default=Path("/tmp/opentalos-session-load.db"))
    args = parser.parse_args()
    store = SessionStore(args.db)
    errors: list[BaseException] = []
    threads = [
        threading.Thread(target=worker, args=(store, index, args.seconds, errors))
        for index in range(max(1, args.sessions))
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    print(f"sessions={len(threads)} seconds={args.seconds} errors={len(errors)}")
    for error in errors[:5]:
        print(type(error).__name__, error)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
