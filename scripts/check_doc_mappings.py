#!/usr/bin/env python3
"""Check that the functional reference's API and table mappings match the implementation.

The reference doc is a local-only spec artifact (specs/ is git-ignored); pass
--doc when running from a checkout that keeps it elsewhere.

Static only: scans route decorators and CREATE TABLE statements, parses the
reference doc, and reports drift.

Exit codes: 0 = consistent, 1 = drift found, 2 = could not run.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

DEFAULT_DOC = "specs/009-product-functional-reference/spec.md"
API_SECTION = ("## 10.1 左侧栏", "## 10.2")
TABLE_SECTION = ("## 7.4 存储", "## 7.5")

ROUTE_DECORATOR = re.compile(
    r'@(?:router|app)\.(get|post|put|patch|delete)\("([^"]*)"', re.IGNORECASE
)
ROUTER_PREFIX = re.compile(r'APIRouter\(prefix="([^"]+)"')
CREATE_TABLE = re.compile(r"CREATE TABLE IF NOT EXISTS ([a-z][a-z0-9_]*)")
BACKTICK = re.compile(r"`([^`]+)`")
TABLE_TOKEN = re.compile(r"^[a-z][a-z0-9_*]*$")


class DocFormatError(RuntimeError):
    """The reference document no longer has the expected shape."""


@dataclass(frozen=True)
class RouteEntry:
    method: str
    path: str


@dataclass(frozen=True)
class TableEntry:
    name: str
    source: str


@dataclass(frozen=True)
class DocApiEntry:
    line: int
    menu: str
    path: str
    method: str | None


@dataclass(frozen=True)
class DocTableEntry:
    line: int
    name: str
    external: bool


@dataclass(frozen=True)
class Finding:
    kind: str
    line: int
    detail: str


def extract_routes(root: Path) -> list[RouteEntry]:
    routes: list[RouteEntry] = []
    for path in sorted((root / "apps" / "api").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        prefix = ""
        match = ROUTER_PREFIX.search(text)
        if match:
            prefix = match.group(1).rstrip("/")
        for method, suffix in ROUTE_DECORATOR.findall(text):
            if suffix and not suffix.startswith("/"):
                continue
            full = f"{prefix}{suffix}" if suffix else prefix
            routes.append(RouteEntry(method.upper(), full.rstrip("/") or "/"))
    return routes


def extract_tables(root: Path) -> list[TableEntry]:
    tables: list[TableEntry] = []
    for path in sorted(list(root.glob("packages/**/*.py")) + list(root.glob("apps/**/*.py"))):
        if "node_modules" in path.parts or "__pycache__" in path.parts:
            continue
        for index, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for name in CREATE_TABLE.findall(line):
                tables.append(TableEntry(name, f"{path.relative_to(root)}:{index}"))
    return tables


def _section(lines: list[str], start: str, end: str) -> list[tuple[int, str]]:
    begin = next((i for i, line in enumerate(lines) if line.strip().startswith(start)), None)
    if begin is None:
        raise DocFormatError(f"missing section anchor: {start}")
    stop = next(
        (i for i, line in enumerate(lines[begin + 1 :], begin + 1) if line.strip().startswith(end)),
        None,
    )
    if stop is None:
        raise DocFormatError(f"missing section end anchor: {end}")
    return [(i + 1, lines[i]) for i in range(begin + 1, stop)]


def parse_doc(text: str) -> tuple[list[DocApiEntry], list[DocTableEntry]]:
    lines = text.splitlines()
    apis: list[DocApiEntry] = []
    for number, line in _section(lines, *API_SECTION):
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) < 3 or set(cells[0]) <= {"-"} or cells[0] == "菜单":
            continue
        menu = cells[0]
        for token in BACKTICK.findall(cells[2]):
            if token.startswith("/api/"):
                apis.append(DocApiEntry(number, menu, token, None))

    tables: list[DocTableEntry] = []
    in_block = False
    for number, line in _section(lines, *TABLE_SECTION):
        if line.strip().startswith("```"):
            in_block = not in_block
            continue
        if not in_block:
            continue
        if line.strip().startswith(("~", "/", ".")):
            continue  # file paths, not tables
        external = "<!-- external -->" in line or "# external" in line
        for token in re.split(r"[\s/]+", line):
            if TABLE_TOKEN.match(token):
                tables.append(DocTableEntry(number, token, external))
    return apis, tables


def _normalize(path: str) -> str:
    return re.sub(r"\{[^}]+\}|<[^>]+>", "{}", path).rstrip("/") or "/"


def _segments(path: str) -> list[str]:
    return [_normalize(part) for part in _normalize(path).split("/")]


def api_matches(entry: DocApiEntry, routes: list[RouteEntry]) -> bool:
    target = _normalize(entry.path)
    if target.endswith("*"):
        prefix = target[:-1]
        return any(_normalize(route.path).startswith(prefix) for route in routes)
    wanted = _segments(target)
    for route in routes:
        if entry.method and route.method != entry.method:
            continue
        if _segments(route.path) == wanted:
            return True
    return False


def table_matches(entry: DocTableEntry, tables: list[TableEntry]) -> bool:
    if entry.name.endswith("*"):
        prefix = entry.name[:-1]
        return any(table.name.startswith(prefix) for table in tables)
    return any(table.name == entry.name for table in tables)


def check(doc_path: Path, root: Path) -> list[Finding]:
    apis, tables = parse_doc(doc_path.read_text(encoding="utf-8"))
    routes = extract_routes(root)
    known_tables = extract_tables(root)
    findings: list[Finding] = []
    for entry in apis:
        if not api_matches(entry, routes):
            findings.append(Finding("missing_api", entry.line, entry.path))
    for entry in tables:
        if entry.external:
            continue
        if not table_matches(entry, known_tables):
            findings.append(Finding("missing_table", entry.line, entry.name))
    return sorted(findings, key=lambda finding: (finding.line, finding.detail))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--doc", default=None)
    parser.add_argument("--root", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[1]
    doc = Path(args.doc) if args.doc else root / DEFAULT_DOC
    if not doc.is_file() and not args.doc:
        print(
            "cannot check doc mappings: reference doc is not tracked in the repo; "
            "pass --doc <path> or keep specs/ locally",
            file=sys.stderr,
        )
        return 2
    try:
        findings = check(doc, root)
        apis, tables = parse_doc(doc.read_text(encoding="utf-8"))
    except (OSError, DocFormatError) as error:
        print(f"cannot check doc mappings: {error}", file=sys.stderr)
        return 2

    if args.json:
        print(
            json.dumps(
                {
                    "ok": not findings,
                    "counts": {"api": len(apis), "tables": len(tables)},
                    "findings": [asdict(finding) for finding in findings],
                },
                ensure_ascii=False,
            )
        )
    elif findings:
        for finding in findings:
            print(f"{doc}:{finding.line}: {finding.kind} {finding.detail}")
        print(f"{len(findings)} drift(s) found")
    else:
        print(f"OK: {len(apis)} api paths, {len(tables)} tables")
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
