from pathlib import Path

from storage.sqlite import BUSY_TIMEOUT_MS, connect


def test_connect_applies_wal_and_timeouts(tmp_path: Path) -> None:
    path = tmp_path / "shared.db"
    connection = connect(path)
    try:
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert connection.execute("PRAGMA busy_timeout").fetchone()[0] == BUSY_TIMEOUT_MS
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert connection.execute("PRAGMA synchronous").fetchone()[0] == 1
        assert connection.row_factory is not None
    finally:
        connection.close()


def test_wal_allows_reader_while_writer_is_open(tmp_path: Path) -> None:
    path = tmp_path / "shared.db"
    writer = connect(path)
    reader = connect(path)
    try:
        writer.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY, value TEXT)")
        writer.execute("INSERT INTO sample (value) VALUES ('ok')")
        writer.commit()
        assert reader.execute("SELECT value FROM sample").fetchone()[0] == "ok"
    finally:
        reader.close()
        writer.close()
