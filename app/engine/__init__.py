"""FraudShield Part 2: Rule Engine + Risk Scoring."""

from .engine import RuleEngine, assign_risk_label, score_transaction
from .history import EvaluationContext, build_evaluation_context
from .rules import (
    BaseRule,
    HighAmountRule,
    NewChannelRule,
    RapidRepeatsRule,
    SuddenLocationChangeRule,
    call_rule_engine,
    default_rules,
)
from .schemas import (
    RiskLabel,
    RuleResult,
    ScoringConfig,
    ScoringResponse,
    Transaction,
    UserStats,
)

__all__ = [
    "BaseRule",
    "EvaluationContext",
    "HighAmountRule",
    "NewChannelRule",
    "RapidRepeatsRule",
    "RiskLabel",
    "RuleEngine",
    "RuleResult",
    "ScoringConfig",
    "ScoringResponse",
    "SuddenLocationChangeRule",
    "Transaction",
    "UserStats",
    "assign_risk_label",
    "build_evaluation_context",
    "call_rule_engine",
    "default_rules",
    "score_transaction",
]
