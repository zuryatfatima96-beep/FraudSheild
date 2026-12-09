"""Covers Part 2 v2 additions (per-user isolation, call_rule_engine) and our location fix."""
from datetime import datetime, timedelta, timezone

from app.engine import Transaction, call_rule_engine, score_transaction

T0 = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)


def tx(user, amount, minutes, loc="Lahore", ch="mobile", tid=None):
    return Transaction(user, amount, T0 + timedelta(minutes=minutes), loc, ch, tid)


def test_other_users_history_is_ignored():
    past = [tx("bob", 100000, -5, "London", "atm", "b1"), tx("alice", 100, -300, tid="a1")]
    r = score_transaction(tx("alice", 120, 0, tid="a2"), past_transactions=past)
    assert r.triggered_rules == []          # bob's London/ATM/100000 must not leak into alice


def test_call_rule_engine_returns_one_result_per_enabled_rule():
    out = call_rule_engine(tx("u", 10, 0, tid="x"), [tx("u", 10, -400, tid="y")])
    assert [r.rule for r in out] == ["HIGH_AMOUNT", "RAPID_REPEATS", "SUDDEN_LOCATION_CHANGE", "NEW_CHANNEL"]


def test_location_rule_only_flags_the_move():
    past = [tx("u", 10, -40, "Lahore", tid="1"), tx("u", 10, -20, "London", tid="2")]
    r = score_transaction(tx("u", 10, 0, "London", tid="3"), past_transactions=past)
    assert "SUDDEN_LOCATION_CHANGE" not in {x.rule for x in r.triggered_rules}
