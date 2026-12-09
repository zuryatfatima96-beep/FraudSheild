import pytest
from fastapi.testclient import TestClient

from app.db import init_db
from app.main import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    # Each test gets its own empty database file.
    monkeypatch.setenv("FRAUDSHIELD_DB", str(tmp_path / "test.db"))
    init_db()
    return TestClient(app)


@pytest.fixture
def valid_txn():
    return {
        "transaction_id": "t1",
        "user_id": "u1",
        "amount": 50.0,
        "timestamp": "2026-01-31T10:30:00Z",
        "location": "London",
        "channel": "online",
    }
