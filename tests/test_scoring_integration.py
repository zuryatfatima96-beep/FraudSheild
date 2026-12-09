"""End to end: POST /transactions -> rule engine -> stored -> review/search."""
import json

import pytest


def post(client, tid, user, amount, ts, loc="Lahore", ch="mobile"):
    return client.post("/transactions", json={
        "transaction_id": tid, "user_id": user, "amount": amount,
        "timestamp": ts, "location": loc, "channel": ch,
    })


def rules_of(resp):
    return {r["rule"] for r in resp.json()["reasons"]}


def baseline(client, user="u", n=3, amount=100):
    for i in range(n):
        assert post(client, f"{user}-b{i}", user, amount, f"2026-12-0{i+1}T10:00:00Z").status_code == 201


def test_first_transaction_is_low_and_pending(client):
    r = post(client, "a", "u", 50, "2026-12-01T10:00:00Z")
    body = r.json()
    assert (body["score"], body["risk_level"], body["reasons"], body["status"]) == (0, "low", [], "pending")


def test_high_amount_flags_medium_and_explains(client):
    baseline(client)
    r = post(client, "big", "u", 500, "2026-12-09T10:00:00Z")
    body = r.json()
    assert rules_of(r) == {"HIGH_AMOUNT"}
    assert body["score"] == 40 and body["risk_level"] == "medium"
    assert "5.0x" in body["reasons"][0]["reason"]


def test_rapid_repeats(client):
    post(client, "r1", "u", 10, "2026-12-01T10:00:00Z")
    post(client, "r2", "u", 10, "2026-12-01T10:05:00Z")
    r = post(client, "r3", "u", 10, "2026-12-01T10:10:00Z")
    assert rules_of(r) == {"RAPID_REPEATS"}


def test_rapid_repeats_not_triggered_outside_window(client):
    post(client, "r1", "u", 10, "2026-12-01T10:00:00Z")
    post(client, "r2", "u", 10, "2026-12-01T11:00:00Z")
    assert post(client, "r3", "u", 10, "2026-12-01T12:00:00Z").json()["reasons"] == []


def test_location_change(client):
    post(client, "l1", "u", 10, "2026-12-01T10:00:00Z", loc="Lahore")
    r = post(client, "l2", "u", 10, "2026-12-01T10:20:00Z", loc="Dubai")
    assert rules_of(r) == {"SUDDEN_LOCATION_CHANGE"}
    # 30 points is still "low" with the default thresholds (<= 30).
    assert r.json()["risk_level"] == "low"


def test_location_change_is_case_insensitive(client):
    post(client, "l1", "u", 10, "2026-12-01T10:00:00Z", loc="Lahore")
    assert post(client, "l2", "u", 10, "2026-12-01T10:20:00Z", loc="LAHORE").json()["reasons"] == []


def test_new_channel(client):
    baseline(client)
    r = post(client, "n", "u", 100, "2026-12-09T10:00:00Z", ch="atm")
    assert rules_of(r) == {"NEW_CHANNEL"}


def test_channel_case_does_not_trigger_new_channel(client):
    post(client, "c1", "u", 10, "2026-12-01T10:00:00Z", ch="Mobile")
    assert post(client, "c2", "u", 10, "2026-12-02T10:00:00Z", ch="mobile").json()["reasons"] == []


def test_all_rules_is_high(client):
    baseline(client)
    post(client, "x1", "u", 100, "2026-12-09T09:50:00Z")
    post(client, "x2", "u", 100, "2026-12-09T09:55:00Z")
    r = post(client, "x3", "u", 900, "2026-12-09T10:00:00Z", loc="London", ch="atm")
    assert rules_of(r) == {"HIGH_AMOUNT", "RAPID_REPEATS", "SUDDEN_LOCATION_CHANGE", "NEW_CHANNEL"}
    assert r.json()["score"] == 125 and r.json()["risk_level"] == "high"


def test_first_ever_huge_amount_uses_absolute_fallback(client):
    r = post(client, "f", "u", 9000, "2026-12-01T10:00:00Z")
    assert rules_of(r) == {"HIGH_AMOUNT"}


def test_history_isolated_per_user(client):
    baseline(client, "u1")
    r = post(client, "o", "u2", 100000, "2026-12-09T10:00:00Z")
    assert "NEW_CHANNEL" not in rules_of(r)          # u2 has no channel baseline
    assert post(client, "o2", "u2", 50, "2026-12-09T11:00:00Z").json()["reasons"] == []


def test_duplicate_id_is_rejected_and_does_not_change_history(client):
    post(client, "d", "u", 100, "2026-12-01T10:00:00Z")
    assert post(client, "d", "u", 99999, "2026-12-02T10:00:00Z").status_code == 409
    h = client.get("/users/u/history").json()
    assert h["transaction_count"] == 1 and h["average_amount"] == 100


def test_out_of_order_and_timezone_timestamps_do_not_crash(client):
    assert post(client, "a", "u", 10, "2026-12-05T10:00:00Z").status_code == 201
    assert post(client, "b", "u", 10, "2026-12-01T10:00:00Z").status_code == 201      # older, arrives later
    assert post(client, "c", "u", 10, "2026-12-06T10:00:00").status_code == 201       # naive
    r = post(client, "d", "u", 10, "2026-12-07T15:00:00+05:00")
    assert r.status_code == 201 and r.json()["transaction"]["timestamp"] == "2026-12-07T10:00:00Z"


def test_timezone_offsets_compare_correctly_for_rapid_repeats(client):
    post(client, "t1", "u", 10, "2026-12-01T15:00:00+05:00")   # 10:00Z
    post(client, "t2", "u", 10, "2026-12-01T10:05:00Z")
    assert "RAPID_REPEATS" in rules_of(post(client, "t3", "u", 10, "2026-12-01T10:10:00Z"))


def test_persisted_and_searchable_by_risk_level_with_parsed_reasons(client):
    baseline(client)
    post(client, "big", "u", 500, "2026-12-09T10:00:00Z")
    r = client.get("/transactions", params={"risk_level": "medium"}).json()
    assert r["total"] == 1
    t = r["transactions"][0]
    assert t["transaction_id"] == "big" and t["risk_score"] == 40
    assert isinstance(t["reasons"], list) and t["reasons"][0]["rule"] == "HIGH_AMOUNT"


def test_review_queue_flow(client):
    baseline(client)
    post(client, "big", "u", 500, "2026-12-09T10:00:00Z")
    pending = client.get("/transactions", params={"status": "pending", "risk_level": "medium"}).json()
    assert [t["transaction_id"] for t in pending["transactions"]] == ["big"]

    r = client.patch("/transactions/big/review", json={"status": "confirmed_suspicious"})
    assert r.status_code == 200 and r.json()["transaction"]["reasons"][0]["rule"] == "HIGH_AMOUNT"
    assert client.get("/transactions", params={"status": "pending", "risk_level": "medium"}).json()["total"] == 0
    assert client.get("/transactions/big").json()["transaction"]["status"] == "confirmed_suspicious"


def test_search_filters_validation_pagination_and_min_score(client):
    baseline(client)
    post(client, "big", "u", 500, "2026-12-09T10:00:00Z")
    assert client.get("/transactions", params={"risk_level": "critical"}).status_code == 422
    assert client.get("/transactions", params={"status": "weird"}).status_code == 422
    assert client.get("/transactions", params={"limit": 0}).status_code == 422
    assert client.get("/transactions", params={"min_score": 40}).json()["total"] == 1
    page = client.get("/transactions", params={"limit": 2, "offset": 1}).json()
    assert page["total"] == 4 and len(page["transactions"]) == 2


def test_get_unknown_transaction_404(client):
    assert client.get("/transactions/nope").status_code == 404


def test_rules_are_configurable_via_json_file(client, tmp_path, monkeypatch):
    cfg = tmp_path / "rules.json"
    cfg.write_text(json.dumps({"high_amount_multiplier": 10}))
    monkeypatch.setenv("FRAUDSHIELD_RULES_CONFIG", str(cfg))
    baseline(client)
    assert post(client, "big", "u", 500, "2026-12-09T10:00:00Z").json()["reasons"] == []   # 5x < 10x


def test_old_database_without_review_columns_is_migrated(tmp_path, monkeypatch):
    import sqlite3
    from app.db import init_db
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE transactions (transaction_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, "
                 "amount REAL NOT NULL, timestamp TEXT NOT NULL, location TEXT NOT NULL, channel TEXT NOT NULL)")
    conn.execute("INSERT INTO transactions VALUES ('x','u',1,'2026-01-01T00:00:00Z','L','web')")
    conn.commit(); conn.close()
    monkeypatch.setenv("FRAUDSHIELD_DB", str(path))
    init_db()
    row = sqlite3.connect(path).execute("SELECT status, risk_level FROM transactions").fetchone()
    assert row == ("pending", "low")


def test_location_change_flags_only_the_move_not_follow_ups(client):
    post(client, "m1", "u", 10, "2026-12-01T10:00:00Z", loc="Lahore")
    assert "SUDDEN_LOCATION_CHANGE" in rules_of(post(client, "m2", "u", 10, "2026-12-01T10:20:00Z", loc="London"))
    assert "SUDDEN_LOCATION_CHANGE" not in rules_of(post(client, "m3", "u", 10, "2026-12-01T10:40:00Z", loc="London"))
