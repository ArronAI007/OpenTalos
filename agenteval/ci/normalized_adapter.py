"""Reference benchmark adapter for an already normalized EvalTask JSONL file."""

from __future__ import annotations

import argparse
from pathlib import Path

from agenteval.domain import EvalTask


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    output = args.output_dir / "tasks.jsonl"
    count = 0
    with output.open("w", encoding="utf-8") as target:
        for line in args.dataset.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            task = EvalTask.model_validate_json(line)
            target.write(task.model_dump_json() + "\n")
            count += 1
            if count >= max(1, args.limit):
                break
    if count == 0:
        raise SystemExit("normalized dataset contained no tasks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
