"""Glue between the API and the rule engine in app/engine.

Rules, points and thresholds live in app/engine/schemas.py (ScoringConfig).
To override them without touching code, point FRAUDSHIELD_RULES_CONFIG at a
JSON file, e.g. {"high_amount_multiplier": 5, "medium_max_score": 50}.
"""
import json
import os

from app.engine import RuleEngine, ScoringConfig, Transaction, UserStats


def load_config() -> ScoringConfig:
    path = os.environ.get("FRAUDSHIELD_RULES_CONFIG")
    if not path:
        return ScoringConfig()
    with open(path, encoding="utf-8") as f:
        overrides = json.load(f)
    return ScoringConfig(**overrides)  # unknown keys raise TypeError on purpose


def evaluate_transaction(transaction: dict, history: dict) -> dict:
    """Score a transaction.

    transaction: the incoming transaction fields.
    history: the user's history BEFORE this transaction:
        transaction_count, average_amount (all-time),
        recent_transactions (list of dicts, any order), known_channels (list).

    Returns {"score": int, "risk_level": "low|medium|high",
             "reasons": [{"rule", "points", "reason"}, ...]}
    """
    count = history.get("transaction_count", 0)
    stats = UserStats(
        # A brand-new user has no average; 0.0 would look like "tiny average".
        average_amount=history.get("average_amount") if count else None,
        known_channels=set(history.get("known_channels", [])),
    )
    past = [Transaction.from_dict(r) for r in history.get("recent_transactions", [])]
    result = RuleEngine(config=load_config()).evaluate(
        Transaction.from_dict(transaction), past_transactions=past, user_stats=stats
    )
    return {
        "score": result.risk_score,
        "risk_level": result.risk_label.value.lower(),
        "reasons": [r.to_triggered_dict() for r in result.triggered_rules],
    }
