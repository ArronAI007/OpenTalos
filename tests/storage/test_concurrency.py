import threading
from pathlib import Path

from storage.sqlite import connect


def test_concurrent_writers_do_not_raise_locked(tmp_path: Path) -> None:
    path = tmp_path / "shared.db"
    setup = connect(path)
    setup.execute("CREATE TABLE events (id INTEGER PRIMARY KEY, worker INTEGER)")
    setup.commit()
    setup.close()

    errors: list[BaseException] = []

    def write(worker: int) -> None:
        try:
            for _ in range(50):
                connection = connect(path)
                try:
                    connection.execute(
                        "INSERT INTO events (worker) VALUES (?)", (worker,)
                    )
                    connection.commit()
                finally:
                    connection.close()
        except BaseException as error:  # noqa: BLE001 - reported below
            errors.append(error)

    threads = [threading.Thread(target=write, args=(index,)) for index in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    check = connect(path)
    try:
        assert check.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 200
    finally:
        check.close()
