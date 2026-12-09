import threading

from app.db import get_conn


def test_connection_can_be_used_from_another_thread(client):
    """FastAPI opens the dependency and runs the endpoint on different threads.
    Without check_same_thread=False this raised sqlite3.ProgrammingError -> HTTP 500."""
    gen = get_conn()
    conn = next(gen)
    errors = []

    def use():
        try:
            conn.execute("SELECT 1").fetchone()
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    t = threading.Thread(target=use)
    t.start(); t.join()
    gen.close()
    assert errors == []
