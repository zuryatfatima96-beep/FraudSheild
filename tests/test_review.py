"""Tests for transaction review and search."""
import sqlite3

import pytest

from app.main import app
from app.review import router as review_router

# Register for tests when app/main.py has not registered it yet.
if not any(
    getattr(route, "path", None) == "/transactions/{transaction_id}/review"
    for route in app.routes
):
    app.include_router(review_router)


def add_review_columns(client):
    # The production db.py needs the migration shown in the instructions.
    # Add the columns here so these endpoint tests can run independently.
    from app.db import db_path

    conn = sqlite3.connect(db_path())
    columns = {
        row[1] for row in conn.execute("PRAGMA table_info(transactions)")
    }
    additions = {
        "risk_score": "INTEGER NOT NULL DEFAULT 0",
        "risk_level": "TEXT NOT NULL DEFAULT 'low'",
        "status": "TEXT NOT NULL DEFAULT 'pending'",
        "reasons": "TEXT NOT NULL DEFAULT '[]'",
    }
    for name, definition in additions.items():
        if name not in columns:
            conn.execute(f"ALTER TABLE transactions ADD COLUMN {name} {definition}")
    conn.commit()
    conn.close()


def save_transaction(client, transaction_id, user_id, timestamp, risk_level="low"):
    body = {
        "transaction_id": transaction_id,
        "user_id": user_id,
        "amount": 50,
        "timestamp": timestamp,
        "location": "Lahore",
        "channel": "online",
    }
    response = client.post("/transactions", json=body)
    assert response.status_code == 201

    from app.db import db_path
    conn = sqlite3.connect(db_path())
    conn.execute(
        "UPDATE transactions SET risk_level = ? WHERE transaction_id = ?",
        (risk_level, transaction_id),
    )
    conn.commit()
    conn.close()


@pytest.fixture(autouse=True)
def review_schema(client):
    add_review_columns(client)


def test_valid_review_update(client, valid_txn):
    assert client.post("/transactions", json=valid_txn).status_code == 201

    response = client.patch(
        "/transactions/t1/review",
        json={"status": "confirmed_suspicious"},
    )

    assert response.status_code == 200
    assert response.json()["transaction"]["status"] == "confirmed_suspicious"


def test_invalid_review_status(client, valid_txn):
    client.post("/transactions", json=valid_txn)

    response = client.patch(
        "/transactions/t1/review",
        json={"status": "maybe"},
    )

    assert response.status_code == 422
    assert "reviewed, confirmed_suspicious, cleared" in str(response.json())


def test_review_unknown_transaction_returns_404(client):
    response = client.patch(
        "/transactions/missing/review",
        json={"status": "reviewed"},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Transaction not found."


def test_filter_by_risk_level(client):
    save_transaction(client, "t-low", "u1", "2026-01-01T10:00:00Z", "low")
    save_transaction(client, "t-high", "u2", "2026-01-02T10:00:00Z", "high")

    response = client.get("/transactions", params={"risk_level": "high"})

    assert response.status_code == 200
    assert [t["transaction_id"] for t in response.json()["transactions"]] == ["t-high"]


def test_filter_by_user_id(client):
    save_transaction(client, "t1", "u1", "2026-01-01T10:00:00Z")
    save_transaction(client, "t2", "u2", "2026-01-02T10:00:00Z")

    response = client.get("/transactions", params={"user_id": "u2"})

    assert response.status_code == 200
    assert [t["transaction_id"] for t in response.json()["transactions"]] == ["t2"]


def test_filter_by_status(client):
    save_transaction(client, "t1", "u1", "2026-01-01T10:00:00Z")
    from app.db import db_path
    conn = sqlite3.connect(db_path())
    conn.execute("UPDATE transactions SET status='cleared' WHERE transaction_id='t1'")
    conn.commit()
    conn.close()
    save_transaction(client, "t2", "u1", "2026-01-02T10:00:00Z")

    response = client.get("/transactions", params={"status": "cleared"})

    assert response.status_code == 200
    assert [t["transaction_id"] for t in response.json()["transactions"]] == ["t1"]


def test_combined_filters_and_newest_first(client):
    save_transaction(client, "older", "u1", "2026-01-01T10:00:00Z", "high")
    save_transaction(client, "newer", "u1", "2026-01-03T10:00:00Z", "high")
    save_transaction(client, "other-user", "u2", "2026-01-04T10:00:00Z", "high")
    save_transaction(client, "other-risk", "u1", "2026-01-05T10:00:00Z", "low")

    from app.db import db_path
    conn = sqlite3.connect(db_path())
    conn.execute("UPDATE transactions SET status='reviewed' WHERE transaction_id IN ('older', 'newer', 'other-user', 'other-risk')")
    conn.commit()
    conn.close()

    response = client.get(
        "/transactions",
        params={"risk_level": "high", "user_id": "u1", "status": "reviewed"},
    )

    assert response.status_code == 200
    assert [t["transaction_id"] for t in response.json()["transactions"]] == ["newer", "older"]
