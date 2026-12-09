def test_unknown_user_has_empty_history(client):
    r = client.get("/users/nobody/history")
    assert r.status_code == 200
    assert r.json() == {
        "user_id": "nobody",
        "transaction_count": 0,
        "average_amount": 0.0,
        "transactions": [],
    }


def test_history_count_and_average_update(client, valid_txn):
    client.post("/transactions", json={**valid_txn, "transaction_id": "a", "amount": 10})
    client.post("/transactions", json={**valid_txn, "transaction_id": "b", "amount": 30})
    h = client.get("/users/u1/history").json()
    assert h["transaction_count"] == 2
    assert h["average_amount"] == 20.0
    assert [t["transaction_id"] for t in h["transactions"]] == ["a", "b"]


def test_history_is_per_user(client, valid_txn):
    client.post("/transactions", json={**valid_txn, "transaction_id": "a"})
    client.post("/transactions", json={**valid_txn, "transaction_id": "b", "user_id": "u2"})
    assert client.get("/users/u1/history").json()["transaction_count"] == 1
    assert client.get("/users/u2/history").json()["transaction_count"] == 1
