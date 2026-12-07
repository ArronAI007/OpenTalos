"""Doc/route drift checker (013 FR-008..FR-011)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

_SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import check_doc_mappings as checker  # noqa: E402

GOOD_DOC = """# Reference

## 10.1 左侧栏

| 菜单 | 路由 | 主要 API / 服务 |
|---|---|---|
| 对话 | `/` | `/api/tasks`、`/api/tasks/{id}/messages` |
| 资源库 | `/resources` | `/api/m7/plugins`、`/api/m7/privacy/*` |
| 网关 | `/gateway` | Gateway `:3421/v1`（Gateway 3421） |

## 10.2 用量 API 契约

## 7.4 存储

```text
tasks / gateway_requests
privacy_*
plugin_records
~/.cache/opentalos/session-metadata.json
```

## 7.5 会话采集
"""

ROUTES_API = '''
from fastapi import APIRouter

router = APIRouter(prefix="/api")


@router.get("/tasks")
async def tasks():
    return []


@router.get("/tasks/{task_id}/messages")
async def messages(task_id: str):
    return []
'''

ROUTES_M7 = '''
from fastapi import APIRouter

router = APIRouter(prefix="/api/m7")


@router.get("/plugins")
async def plugins():
    return []


@router.get("/privacy/rules")
async def privacy_rules():
    return []
'''

TABLES = '''
SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (id TEXT);
CREATE TABLE IF NOT EXISTS gateway_requests (id TEXT);
CREATE TABLE IF NOT EXISTS privacy_rules (id TEXT);
CREATE TABLE IF NOT EXISTS plugin_records (id TEXT);
"""
'''


def _workspace(tmp_path: Path, doc: str = GOOD_DOC) -> tuple[Path, Path]:
    (tmp_path / "apps" / "api").mkdir(parents=True)
    (tmp_path / "packages" / "demo").mkdir(parents=True)
    (tmp_path / "apps" / "api" / "routes.py").write_text(ROUTES_API, encoding="utf-8")
    (tmp_path / "apps" / "api" / "m7.py").write_text(ROUTES_M7, encoding="utf-8")
    (tmp_path / "packages" / "demo" / "schema.py").write_text(TABLES, encoding="utf-8")
    doc_path = tmp_path / "spec.md"
    doc_path.write_text(doc, encoding="utf-8")
    return doc_path, tmp_path


def test_good_doc_has_no_findings(tmp_path: Path) -> None:
    doc, root = _workspace(tmp_path)
    assert checker.check(doc, root) == []
    assert checker.main(["--doc", str(doc), "--root", str(root), "--json"]) == 0


def test_missing_route_reports_the_doc_line(tmp_path: Path) -> None:
    doc, root = _workspace(tmp_path, GOOD_DOC.replace("/api/m7/plugins", "/api/plugins"))
    findings = checker.check(doc, root)
    assert [finding.kind for finding in findings] == ["missing_api"]
    assert findings[0].detail == "/api/plugins"
    assert findings[0].line == 8


def test_wildcard_without_backing_routes_fails(tmp_path: Path) -> None:
    doc, root = _workspace(tmp_path, GOOD_DOC.replace("/api/m7/privacy/*", "/api/m7/nothing/*"))
    findings = checker.check(doc, root)
    assert [(finding.kind, finding.detail) for finding in findings] == [
        ("missing_api", "/api/m7/nothing/*")
    ]


def test_wrong_table_name_fails(tmp_path: Path) -> None:
    doc, root = _workspace(tmp_path, GOOD_DOC.replace("plugin_records\n", "plugins\n"))
    findings = checker.check(doc, root)
    assert [(finding.kind, finding.detail) for finding in findings] == [
        ("missing_table", "plugins")
    ]


def test_external_tables_are_skipped(tmp_path: Path) -> None:
    doc, root = _workspace(
        tmp_path, GOOD_DOC.replace("plugin_records", "remote_usage # external")
    )
    assert checker.check(doc, root) == []


def test_missing_anchor_exits_with_two(tmp_path: Path, capsys) -> None:
    doc, root = _workspace(tmp_path, GOOD_DOC.replace("## 10.2", "## 10.9"))
    assert checker.main(["--doc", str(doc), "--root", str(root)]) == 2
    assert "anchor" in capsys.readouterr().err


def test_json_report_shape(tmp_path: Path, capsys) -> None:
    doc, root = _workspace(tmp_path, GOOD_DOC.replace("/api/m7/plugins", "/api/plugins"))
    assert checker.main(["--doc", str(doc), "--root", str(root), "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["findings"][0]["kind"] == "missing_api"


def test_findings_are_sorted_by_line(tmp_path: Path) -> None:
    doc, root = _workspace(
        tmp_path,
        GOOD_DOC.replace("/api/m7/plugins", "/api/plugins").replace(
            "plugin_records\n", "plugins\n"
        ),
    )
    findings = checker.check(doc, root)
    assert [finding.line for finding in findings] == sorted(finding.line for finding in findings)
