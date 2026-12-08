#!/usr/bin/env python3
"""Report UI strings that have no English translation.

Extracts Chinese string literals and JSX text from apps/web, compares them with
the catalog in lib/use-localized-dom.ts, and exits 1 when anything is missing.
Dynamic strings (`${...}`) and date/count formats are handled by the runtime
patterns, so they are not required in the literal catalog.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
WEB = REPO_ROOT / "apps" / "web"
CATALOG = WEB / "lib" / "use-localized-dom.ts"
SOURCES = ("app", "components", "lib")
ZH = re.compile(r"[\u4e00-\u9fff]")
LITERAL = re.compile(r'"((?:\\.|[^"\\])*)"')
JSX = re.compile(r">\s*([^<>{}]*?[\u4e00-\u9fff][^<>{}]*?)\s*<")
IGNORE = re.compile(r"i18n-ignore")


def load_keys() -> set[str]:
    return set(re.findall(r'^\s*"([^"]+)":\s*"', CATALOG.read_text(encoding="utf-8"), re.M))


def source_files() -> list[Path]:
    files: list[Path] = []
    for folder in SOURCES:
        for path in (WEB / folder).rglob("*"):
            if path.suffix not in {".ts", ".tsx"}:
                continue
            if ".test." in path.name or path.name == "use-localized-dom.ts":
                continue
            files.append(path)
    return sorted(files)


def extract(path: Path) -> set[str]:
    found: set[str] = set()
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if IGNORE.search(line):
            continue
        stripped = line.strip()
        if stripped.startswith("//") or stripped.startswith("*"):
            continue
        # Chinese after a trailing `//` is a code comment, not UI text.
        if "//" in line and re.search(r"//.*[\u4e00-\u9fff]", line):
            continue
        for match in LITERAL.finditer(line):
            value = match.group(1).strip()
            if ZH.search(value) and "${" not in value and len(value) < 240:
                found.add(value)
        for match in JSX.finditer(line):
            value = match.group(1).strip()
            if ZH.search(value) and len(value) < 240:
                found.add(value)
        # Bare JSX text on its own line (no tags, braces, quotes, or code).
        if (
            ZH.search(stripped)
            and len(stripped) < 240
            and not any(char in stripped for char in '{}<>"\'`=;()[]')
            and not stripped.startswith(("//", "*", "import", "export"))
        ):
            found.add(stripped)
    return found


def report() -> tuple[dict[str, list[str]], int]:
    keys = load_keys()
    missing: dict[str, list[str]] = {}
    total = 0
    for path in source_files():
        missing_strings = sorted(extract(path) - keys)
        remaining = [value for value in missing_strings if not has_dynamic_equivalent(value)]
        if remaining:
            missing[str(path.relative_to(WEB))] = remaining
            total += len(remaining)
    return missing, total


def has_dynamic_equivalent(value: str) -> bool:
    """Count/date strings are produced at runtime by translateSource patterns."""
    patterns = (
        r"^\d+ 秒前$", r"^\d+ 分钟前$", r"^\d+ 小时前$", r"^\d+ 天前$",
        r"^\d+ (个会话|条消息|次请求|个账号|个客户端|个模型|个 Provider|个本地资源|个启用)$",
        r"^\d+ 个账号 · \d+ 个启用$", r"^共 \d+ 项$", r"^\d+ (项|轮|天|小时|分钟|秒)$",
    )
    return any(re.match(pattern, value) for pattern in patterns)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--top", type=int, default=10)
    args = parser.parse_args(argv)
    missing, total = report()
    if args.json:
        print(json.dumps({"missing": total, "by_file": missing}, ensure_ascii=False, indent=2))
    else:
        ranked = sorted(missing.items(), key=lambda item: len(item[1]), reverse=True)
        for name, values in ranked[: args.top]:
            print(f"{name}: {len(values)}")
            for value in values[: args.limit]:
                print(f"  - {value[:100]}")
        print(f"remaining untranslated strings: {total}")
    return 0 if total == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
