"""Per-run workspace fixtures and deterministic final-state checks."""

from __future__ import annotations

import hashlib
import sqlite3
import tempfile
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import httpx

from .domain import (
    DatabaseExpectation,
    EvalTask,
    FileExpectation,
    FinalStateExpectation,
    FinalStateScore,
    PageExpectation,
    StateCheckResult,
    TaskTurn,
)
from .policy import prompt_directive


class Workspace:
    """A disposable workspace shared by fixture setup, agent execution, and checks."""

    def __init__(self, task: EvalTask, *, root: Path | str | None = None) -> None:
        self.task = task
        self._temporary: tempfile.TemporaryDirectory[str] | None = None
        if root is None:
            self._temporary = tempfile.TemporaryDirectory(prefix="opentalos-eval-")
            self.root = Path(self._temporary.name).resolve()
        else:
            self.root = Path(root).resolve()
            self.root.mkdir(parents=True, exist_ok=True)

    def __enter__(self) -> "Workspace":
        self._write_files()
        self._create_databases()
        return self

    def __exit__(self, *_args: object) -> None:
        if self._temporary is not None:
            self._temporary.cleanup()

    def render_turns(self) -> list[str]:
        rendered = [
            turn.content.replace("{workspace}", str(self.root))
            for turn in self.task.turns
        ]
        has_workspace = self.task.workspace.files or self.task.workspace.databases
        has_expectations = any(
            (
                self.task.final_state.files,
                self.task.final_state.databases,
                self.task.final_state.pages,
            )
        )
        if has_workspace and has_expectations and not any(
            "{workspace}" in turn.content for turn in self.task.turns
        ):
            rendered[-1] += f"\n\nWorkspace path: {self.root}"
        directive = prompt_directive(self.task)
        if directive and directive not in rendered[-1]:
            # Appended, never prepended: the original question stays first so
            # the target still sees the task verbatim.
            rendered[-1] += f"\n\n{directive}"
        return rendered

    async def evaluate(
        self,
        expectation: FinalStateExpectation,
        *,
        page_client: httpx.AsyncClient | None = None,
    ) -> FinalStateScore:
        checks = [
            self._check_file(item)
            for item in expectation.files
        ]
        checks.extend(
            self._check_database(item)
            for item in expectation.databases
        )
        if expectation.pages:
            if page_client is None:
                async with httpx.AsyncClient(follow_redirects=True, timeout=10.0) as client:
                    checks.extend(
                        [await self._check_page(item, client) for item in expectation.pages]
                    )
            else:
                checks.extend(
                    [await self._check_page(item, page_client) for item in expectation.pages]
                )
        return FinalStateScore(
            passed=all(check.passed for check in checks),
            checks=checks,
        )

    def _write_files(self) -> None:
        for fixture in self.task.workspace.files:
            path = self._resolve(fixture.path)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(fixture.content, encoding="utf-8")

    def _create_databases(self) -> None:
        for fixture in self.task.workspace.databases:
            path = self._resolve(fixture.path)
            path.parent.mkdir(parents=True, exist_ok=True)
            with sqlite3.connect(path) as connection:
                for statement in fixture.setup_sql:
                    connection.execute(statement)
                connection.commit()

    def _check_file(self, expectation: FileExpectation) -> StateCheckResult:
        path = self._resolve(expectation.path)
        exists = path.is_file()
        if expectation.exists is False:
            return StateCheckResult(
                kind="file",
                target=expectation.path,
                passed=not exists,
                detail="absent as expected" if not exists else "unexpected file exists",
            )
        if not exists:
            return StateCheckResult(
                kind="file",
                target=expectation.path,
                passed=False,
                detail="file does not exist",
            )
        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            content = ""
        missing = [term for term in expectation.contains if term not in content]
        forbidden = [term for term in expectation.not_contains if term in content]
        digest = _sha256(path)
        hash_matches = expectation.sha256 is None or digest.lower() == expectation.sha256.lower()
        passed = not missing and not forbidden and hash_matches
        details = []
        if missing:
            details.append(f"missing {len(missing)} term(s)")
        if forbidden:
            details.append(f"forbidden {len(forbidden)} term(s)")
        if not hash_matches:
            details.append("sha256 mismatch")
        return StateCheckResult(
            kind="file",
            target=expectation.path,
            passed=passed,
            detail=", ".join(details) if details else f"sha256={digest[:12]}",
        )

    def _check_database(
        self,
        expectation: DatabaseExpectation,
    ) -> StateCheckResult:
        path = self._resolve(expectation.path)
        if not path.is_file():
            return StateCheckResult(
                kind="database",
                target=expectation.path,
                passed=False,
                detail="database does not exist",
            )
        try:
            connection = sqlite3.connect(
                f"file:{path.as_posix()}?mode=ro",
                uri=True,
            )
            connection.row_factory = sqlite3.Row
            try:
                rows = [dict(row) for row in connection.execute(expectation.query).fetchall()]
            finally:
                connection.close()
        except sqlite3.Error as error:
            return StateCheckResult(
                kind="database",
                target=expectation.path,
                passed=False,
                detail=f"query failed: {error}",
            )
        passed = rows == expectation.expected_rows
        return StateCheckResult(
            kind="database",
            target=expectation.path,
            passed=passed,
            detail=(
                f"rows={len(rows)} as expected"
                if passed
                else f"rows={len(rows)}, expected={len(expectation.expected_rows)}"
            ),
        )

    async def _check_page(
        self,
        expectation: PageExpectation,
        client: httpx.AsyncClient,
    ) -> StateCheckResult:
        try:
            response = await client.get(expectation.url)
        except httpx.HTTPError as error:
            return StateCheckResult(
                kind="page",
                target=expectation.url,
                passed=False,
                detail=f"request failed: {error}",
            )
        parser = _PageParser()
        parser.feed(response.text)
        missing = [term for term in expectation.contains if term not in parser.text]
        forbidden = [term for term in expectation.not_contains if term in parser.text]
        title_matches = (
            expectation.title_contains is None
            or expectation.title_contains in parser.title
        )
        passed = (
            response.status_code == expectation.status
            and title_matches
            and not missing
            and not forbidden
        )
        details = [f"status={response.status_code}"]
        if not title_matches:
            details.append("title mismatch")
        if missing:
            details.append(f"missing {len(missing)} term(s)")
        if forbidden:
            details.append(f"forbidden {len(forbidden)} term(s)")
        return StateCheckResult(
            kind="page",
            target=expectation.url,
            passed=passed,
            detail=", ".join(details),
        )

    def _resolve(self, relative: str) -> Path:
        path = (self.root / relative).resolve()
        if path != self.root and self.root not in path.parents:
            raise ValueError(f"workspace path escapes root: {relative}")
        return path


class _PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.title = ""
        self.text = ""
        self._in_title = False
        self._skip_depth = 0

    def handle_starttag(self, tag: str, _attrs: list[tuple[str, str | None]]) -> None:
        if tag == "title":
            self._in_title = True
        if tag in {"script", "style"}:
            self._skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        if tag in {"script", "style"} and self._skip_depth:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        if not self._skip_depth:
            self.text += data


def _sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(block)
    return hasher.hexdigest()
