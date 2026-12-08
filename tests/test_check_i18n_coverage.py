"""i18n coverage script (016 support)."""

from __future__ import annotations

import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(_SCRIPTS))

import check_i18n_coverage as checker  # noqa: E402


def test_extracts_and_reports_missing(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "app").mkdir()
    (tmp_path / "lib").mkdir()
    (tmp_path / "components").mkdir()
    (tmp_path / "app" / "page.tsx").write_text(
        '<p>未翻译文案</p>\n<button aria-label="删除">删除</button>\n', encoding="utf-8"
    )
    (tmp_path / "lib" / "use-localized-dom.ts").write_text(
        'const EN = {\n  "删除": "Delete",\n};\n', encoding="utf-8"
    )
    monkeypatch.setattr(checker, "WEB", tmp_path)
    monkeypatch.setattr(checker, "CATALOG", tmp_path / "lib" / "use-localized-dom.ts")
    missing, total = checker.report()
    assert total == 1
    assert missing["app/page.tsx"] == ["未翻译文案"]


def test_pattern_strings_do_not_count(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "app").mkdir()
    (tmp_path / "lib").mkdir()
    (tmp_path / "components").mkdir()
    (tmp_path / "app" / "page.tsx").write_text("<p>共 3 项</p>\n", encoding="utf-8")
    (tmp_path / "lib" / "use-localized-dom.ts").write_text("const EN = {};\n", encoding="utf-8")
    monkeypatch.setattr(checker, "WEB", tmp_path)
    monkeypatch.setattr(checker, "CATALOG", tmp_path / "lib" / "use-localized-dom.ts")
    assert checker.report()[1] == 0
