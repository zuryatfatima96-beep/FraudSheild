"""Unit tests for FraudShield Part 2: Rule Engine + Risk Scoring."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from app.engine import (
    BaseRule,
    EvaluationContext,
    RiskLabel,
    RuleEngine,
    RuleResult,
    ScoringConfig,
    Transaction,
    UserStats,
    score_transaction,
)


class TestRuleEnginePart2(unittest.TestCase):
    def setUp(self) -> None:
        self.t0 = datetime(2026, 12, 9, 10, 0, 0, tzinfo=timezone.utc)
        self.engine = RuleEngine()

    def test_first_transaction_edge_case_is_low_risk(self) -> None:
        tx = Transaction(
            transaction_id="tx-1",
            user_id="user-new",
            amount=150.0,
            timestamp=self.t0,
            location="Lahore",
            channel="mobile",
        )
        res = self.engine.evaluate(tx, past_transactions=[])
        self.assertEqual(res.risk_score, 0)
        self.assertEqual(res.risk_label, RiskLabel.LOW)
        self.assertEqual(res.triggered_rules, [])
        self.assertEqual(
            res.to_dict(),
            {"risk_score": 0, "risk_label": "LOW", "triggered_rules": []},
        )

    def test_missing_location_and_channel_handled_gracefully(self) -> None:
        past = [
            Transaction("user-1", 100.0, self.t0 - timedelta(minutes=20), "Lahore", "card"),
        ]
        tx = Transaction(
            user_id="user-1",
            amount=120.0,
            timestamp=self.t0,
            location=None,
            channel=None,
        )
        res = self.engine.evaluate(tx, past_transactions=past)
        self.assertEqual(res.risk_score, 0)
        self.assertEqual(res.risk_label, RiskLabel.LOW)

    def test_zero_or_tiny_average_amount_edge_case(self) -> None:
        past = [
            Transaction("user-tiny", 0.0, self.t0 - timedelta(days=1), "Lahore", "web"),
            Transaction("user-tiny", 0.5, self.t0 - timedelta(hours=12), "Lahore", "web"),
        ]
        tx = Transaction(
            user_id="user-tiny",
            amount=25.0,  # Normal amount, should not blow up on 0.25 avg
            timestamp=self.t0,
            location="Lahore",
            channel="web",
        )
        res = self.engine.evaluate(tx, past_transactions=past)
        self.assertEqual(res.risk_score, 0)
        self.assertEqual(res.risk_label, RiskLabel.LOW)

    def test_no_recent_transactions_in_window(self) -> None:
        past = [
            Transaction("user-old", 100.0, self.t0 - timedelta(days=30), "Lahore", "mobile"),
        ]
        tx = Transaction(
            user_id="user-old",
            amount=110.0,
            timestamp=self.t0,
            location="London",  # Outside 60-minute window
            channel="mobile",
        )
        res = self.engine.evaluate(tx, past_transactions=past)
        self.assertEqual(res.risk_score, 0)
        self.assertEqual(res.risk_label, RiskLabel.LOW)

    def test_high_amount_and_rapid_repeats_produce_high_risk_and_exact_output(self) -> None:
        past = [
            Transaction("user-a", 100.0, self.t0 - timedelta(minutes=10), "Lahore", "web"),
            Transaction("user-a", 100.0, self.t0 - timedelta(minutes=6), "Lahore", "web"),
            Transaction("user-a", 100.0, self.t0 - timedelta(minutes=2), "Lahore", "web"),
        ]
        tx = Transaction(
            user_id="user-a",
            amount=420.0,  # 4.2x avg (100.0) -> HIGH_AMOUNT (40) + RAPID_REPEATS (35) = 75
            timestamp=self.t0,
            location="Lahore",
            channel="web",
        )
        res = self.engine.evaluate(tx, past_transactions=past)
        payload = res.to_dict()

        self.assertEqual(payload["risk_score"], 75)
        self.assertEqual(payload["risk_label"], "HIGH")
        self.assertEqual(len(payload["triggered_rules"]), 2)
        self.assertEqual(payload["triggered_rules"][0]["rule"], "HIGH_AMOUNT")
        self.assertEqual(payload["triggered_rules"][0]["points"], 40)
        self.assertEqual(payload["triggered_rules"][1]["rule"], "RAPID_REPEATS")
        self.assertEqual(payload["triggered_rules"][1]["points"], 35)

    def test_sudden_location_change_and_new_channel_medium_risk(self) -> None:
        past = [
            Transaction("user-b", 200.0, self.t0 - timedelta(minutes=25), "Lahore", "mobile"),
        ]
        tx = Transaction(
            user_id="user-b",
            amount=210.0,
            timestamp=self.t0,
            location="Karachi",  # +30
            channel="atm",       # +20 -> total 50 (MEDIUM: 31-60)
        )
        res = score_transaction(tx, past_transactions=past)
        self.assertEqual(res.risk_score, 50)
        self.assertEqual(res.risk_label, RiskLabel.MEDIUM)
        self.assertEqual(
            [r.rule for r in res.triggered_rules],
            ["SUDDEN_LOCATION_CHANGE", "NEW_CHANNEL"],
        )

    def test_user_stats_from_part1_works_without_raw_history(self) -> None:
        stats = UserStats(
            average_amount=100.0,
            last_locations=["Lahore"],
            known_channels={"mobile"},
        )
        tx = Transaction(
            user_id="user-stats",
            amount=500.0,   # +40 HIGH_AMOUNT
            timestamp=self.t0,
            location="London",  # +30 SUDDEN_LOCATION_CHANGE
            channel="atm",      # +20 NEW_CHANNEL
        )
        res = score_transaction(tx, user_stats=stats)
        self.assertEqual(res.risk_score, 90)
        self.assertEqual(res.risk_label, RiskLabel.HIGH)

    def test_configurable_thresholds_and_custom_rule(self) -> None:
        class OddHourRule(BaseRule):
            name = "ODD_HOUR"

            def evaluate(
                self, tx: Transaction, context: EvaluationContext, config: ScoringConfig
            ) -> RuleResult:
                if tx.timestamp.hour < 5:
                    return RuleResult(self.name, True, 25, "Transaction between 00:00 and 04:59 UTC")
                return RuleResult(self.name, False, 0, "Normal hour")

        cfg = ScoringConfig(low_max_score=20, medium_max_score=50)
        engine = RuleEngine(config=cfg)
        engine.register_rule(OddHourRule())

        tx = Transaction("user-c", 50.0, self.t0.replace(hour=3), "Lahore", "web")
        res = engine.evaluate(tx, past_transactions=[])
        self.assertEqual(res.risk_score, 25)
        self.assertEqual(res.risk_label, RiskLabel.MEDIUM)


if __name__ == "__main__":
    unittest.main()
