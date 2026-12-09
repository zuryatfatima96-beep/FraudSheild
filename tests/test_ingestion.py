import pytest

REQUIRED = ["transaction_id", "user_id", "amount", "timestamp", "location", "channel"]


def test_valid_transaction_is_saved(client, valid_txn):
    r = client.post("/transactions", json=valid_txn)
    assert r.status_code == 201
    body = r.json()
    assert body["transaction"]["transaction_id"] == "t1"
    assert body["score"] == 0
    assert body["reasons"] == []


@pytest.mark.parametrize("field", REQUIRED)
def test_missing_required_field(client, valid_txn, field):
    del valid_txn[field]
    r = client.post("/transactions", json=valid_txn)
    assert r.status_code == 422
    assert r.json()["errors"] == [{"field": field, "message": "field is required"}]


@pytest.mark.parametrize("field", ["transaction_id", "user_id", "location", "channel"])
def test_empty_string_rejected(client, valid_txn, field):
    valid_txn[field] = ""
    r = client.post("/transactions", json=valid_txn)
    assert r.status_code == 422
    assert r.json()["errors"][0]["field"] == field


@pytest.mark.parametrize("amount", [0, -5, -0.01])
def test_amount_must_be_positive(client, valid_txn, amount):
    valid_txn["amount"] = amount
    r = client.post("/transactions", json=valid_txn)
    assert r.status_code == 422
    err = r.json()["errors"][0]
    assert err["field"] == "amount"
    assert "greater than 0" in err["message"]


def test_amount_must_be_a_number(client, valid_txn):
    valid_txn["amount"] = "abc"
    r = client.post("/transactions", json=valid_txn)
    assert r.status_code == 422
    assert r.json()["errors"][0]["field"] == "amount"


@pytest.mark.parametrize("ts", ["not-a-date", "2026-13-45T00:00:00Z", "31/01/2026", ""])
def test_invalid_timestamp(client, valid_txn, ts):
    valid_txn["timestamp"] = ts
    r = client.post("/transactions", json=valid_txn)
    assert r.status_code == 422
    err = r.json()["errors"][0]
    assert err["field"] == "timestamp"
    assert "ISO 8601" in err["message"]


@pytest.mark.parametrize("ts", ["2026-01-31T10:30:00Z", "2026-01-31T10:30:00+01:00", "2026-01-31"])
def test_valid_timestamp_formats(client, valid_txn, ts):
    valid_txn["timestamp"] = ts
    assert client.post("/transactions", json=valid_txn).status_code == 201


def test_multiple_errors_reported_together(client, valid_txn):
    valid_txn["amount"] = -1
    valid_txn["timestamp"] = "bad"
    r = client.post("/transactions", json=valid_txn)
    assert r.status_code == 422
    assert {e["field"] for e in r.json()["errors"]} == {"amount", "timestamp"}


def test_duplicate_transaction_id_returns_409(client, valid_txn):
    assert client.post("/transactions", json=valid_txn).status_code == 201
    r = client.post("/transactions", json=valid_txn)
    assert r.status_code == 409
    assert "already exists" in r.json()["detail"]


def test_duplicate_does_not_change_history(client, valid_txn):
    client.post("/transactions", json=valid_txn)
    client.post("/transactions", json={**valid_txn, "amount": 999})
    h = client.get("/users/u1/history").json()
    assert h["transaction_count"] == 1
    assert h["average_amount"] == 50.0


def test_rejected_transaction_is_not_saved(client, valid_txn):
    valid_txn["amount"] = 0
    client.post("/transactions", json=valid_txn)
    assert client.get("/users/u1/history").json()["transactions"] == []
