"""Member 4's black-box scenarios, ported to run in-process against our API
(snake_case fields, 422 for validation errors, PATCH for review, lowercase levels).
The time offsets are chosen so each scenario matches the rule windows
(location change: 60 min, rapid repeats: 3 in 15 min)."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest

T0 = datetime(2026, 12, 1, 9, 0, 0, tzinfo=timezone.utc)
LEVELS = {"low", "medium", "high"}


def ts(minutes=0, seconds=0):
    return (T0 + timedelta(minutes=minutes, seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")


def uid():
    return "U_" + uuid.uuid4().hex[:8]


@pytest.fixture
def submit(client):
    def _submit(user, amount, minutes=0, loc="Lahore", ch="MOBILE", tid=None, seconds=0):
        body = {"transaction_id": tid or "T_" + uuid.uuid4().hex[:10], "user_id": user, "amount": amount,
                "timestamp": ts(minutes, seconds), "location": loc, "channel": ch}
        return client.post("/transactions", json=body), body
    return _submit


@pytest.fixture
def build_history(submit):
    def _build(user, n=3):
        for i in range(n):
            r, _ = submit(user, 50 + i * 10, minutes=i * 120)
            assert r.status_code == 201
    return _build


# ---------- ingestion ----------
def test_valid_transaction_accepted(submit):
    r, _ = submit(uid(), 100)
    assert r.status_code == 201 and r.json()["risk_level"] in LEVELS


def test_duplicate_transaction_id_rejected(submit):
    u, tid = uid(), "DUP_" + uuid.uuid4().hex[:8]
    assert submit(u, 100, tid=tid)[0].status_code == 201
    assert submit(u, 100, minutes=5, tid=tid)[0].status_code == 409


@pytest.mark.parametrize("missing", ["transaction_id", "user_id", "amount", "timestamp", "location", "channel"])
def test_missing_required_field_rejected(client, submit, missing):
    _, body = submit(uid(), 100)
    body["transaction_id"] = "M_" + uuid.uuid4().hex[:8]
    body.pop(missing)
    assert client.post("/transactions", json=body).status_code == 422


@pytest.mark.parametrize("amount", [-50, 0, "abc"])
def test_invalid_amount_rejected(submit, amount):
    assert submit(uid(), amount)[0].status_code == 422


def test_invalid_timestamp_rejected(client):
    body = {"transaction_id": "BT_1", "user_id": uid(), "amount": 10,
            "timestamp": "not-a-date", "location": "Lahore", "channel": "WEB"}
    assert client.post("/transactions", json=body).status_code == 422


def test_empty_body_rejected(client):
    assert client.post("/transactions", json={}).status_code == 422


# ---------- user history ----------
def test_user_history_and_average(client, submit):
    u = uid()
    for i, a in enumerate([100, 200, 300]):
        submit(u, a, minutes=i * 120)
    data = client.get(f"/users/{u}/history").json()
    assert len(data["transactions"]) == 3
    assert data["average_amount"] == pytest.approx(200)


def test_unknown_user_history_is_empty(client):
    r = client.get(f"/users/{uid()}/history")
    assert r.status_code == 200 and r.json()["transactions"] == [] and r.json()["transaction_count"] == 0


# ---------- rules & scoring ----------
def test_normal_transaction_is_low_risk(submit, build_history):
    u = uid(); build_history(u)
    r, _ = submit(u, 70, minutes=500)
    assert r.json()["risk_level"] == "low" and not r.json()["reasons"]


def test_unusually_high_amount_flagged(submit, build_history):
    u = uid(); build_history(u)
    r, _ = submit(u, 5000, minutes=500)
    assert r.json()["risk_level"] in {"medium", "high"} and r.json()["reasons"]


def test_rapid_repeated_transactions_flagged(submit):
    u = uid(); last = None
    for i in range(6):
        last, _ = submit(u, 100, seconds=i * 20)
    assert last.json()["risk_level"] in {"medium", "high"}
    assert "RAPID_REPEATS" in {x["rule"] for x in last.json()["reasons"]}


def test_sudden_location_change_flagged(submit, build_history):
    u = uid(); build_history(u)
    submit(u, 50, minutes=400, loc="Lahore")
    r, _ = submit(u, 50, minutes=410, loc="London")
    assert "SUDDEN_LOCATION_CHANGE" in {x["rule"] for x in r.json()["reasons"]}


def test_new_channel_flagged(submit):
    u = uid()
    for i in range(3):
        submit(u, 40, minutes=i * 120, ch="WEB")
    r, _ = submit(u, 40, minutes=400, ch="ATM")
    assert "NEW_CHANNEL" in {x["rule"] for x in r.json()["reasons"]}


def test_multiple_rules_give_high_risk(submit, build_history):
    # Last history transaction is at +240 min; +250 keeps the Dubai purchase
    # inside the 60-minute location window (the original used +361, which is
    # 121 min later, so the location rule correctly did not fire).
    u = uid(); build_history(u)
    r, _ = submit(u, 9500, minutes=250, loc="Dubai", ch="ONLINE")
    assert r.json()["risk_level"] == "high" and len(r.json()["reasons"]) >= 2


def test_big_amount_new_city_two_hours_later_is_only_medium(submit, build_history):
    u = uid(); build_history(u)
    r, _ = submit(u, 9500, minutes=361, loc="Dubai", ch="ONLINE")
    assert {x["rule"] for x in r.json()["reasons"]} == {"HIGH_AMOUNT", "NEW_CHANNEL"}
    assert r.json()["risk_level"] == "medium"


def test_first_ever_transaction_does_not_crash(submit):
    assert submit(uid(), 100000)[0].status_code == 201


# ---------- review workflow ----------
@pytest.fixture
def flagged_txn(submit, build_history):
    u = uid(); build_history(u)
    _, body = submit(u, 9500, minutes=250, loc="Dubai", ch="ONLINE")
    return body["transaction_id"], u


@pytest.mark.parametrize("status", ["reviewed", "confirmed_suspicious", "cleared"])
def test_review_status_update(client, flagged_txn, status):
    tid, _ = flagged_txn
    assert client.patch(f"/transactions/{tid}/review", json={"status": status}).status_code == 200
    assert client.get(f"/transactions/{tid}").json()["transaction"]["status"] == status


def test_review_invalid_status_rejected(client, flagged_txn):
    assert client.patch(f"/transactions/{flagged_txn[0]}/review", json={"status": "BANANA"}).status_code == 422


def test_review_unknown_transaction_404(client):
    assert client.patch("/transactions/NOPE_123/review", json={"status": "cleared"}).status_code == 404


# ---------- search / filter ----------
def test_search_by_user(client, build_history):
    u = uid(); build_history(u)
    r = client.get("/transactions", params={"user_id": u})
    assert r.status_code == 200 and len(r.json()["transactions"]) == 3


def test_search_by_risk_level(client, flagged_txn):
    tid, u = flagged_txn
    r = client.get("/transactions", params={"risk_level": "high", "user_id": u})
    assert any(t["transaction_id"] == tid for t in r.json()["transactions"])


def test_search_invalid_risk_level_rejected(client):
    assert client.get("/transactions", params={"risk_level": "EXTREME"}).status_code == 422
