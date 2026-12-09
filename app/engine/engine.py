"""Rule Engine and Risk Scoring service for FraudShield Part 2."""

from __future__ import annotations

import logging
from typing import Iterable

from .history import build_evaluation_context
from .rules import BaseRule, call_rule_engine, default_rules
from .schemas import (
    RiskLabel,
    RuleResult,
    ScoringConfig,
    ScoringResponse,
    Transaction,
    UserStats,
)


logger = logging.getLogger("fraudshield.engine")


def assign_risk_label(score: int, config: ScoringConfig) -> RiskLabel:
    """Map a total risk score to LOW, MEDIUM, or HIGH using configurable thresholds."""
    if score <= config.low_max_score:
        return RiskLabel.LOW
    if score <= config.medium_max_score:
        return RiskLabel.MEDIUM
    return RiskLabel.HIGH


class RuleEngine:
    """Extensible Rule Engine that evaluates transactions and computes explainable risk scores."""

    def __init__(
        self,
        rules: Iterable[BaseRule] | None = None,
        config: ScoringConfig | None = None,
    ) -> None:
        self.config = config if config is not None else ScoringConfig()
        self._rules: list[BaseRule] = list(rules) if rules is not None else default_rules()

    def register_rule(self, rule: BaseRule) -> None:
        """Register an additional rule at runtime."""
        self._rules.append(rule)

    @property
    def rules(self) -> list[BaseRule]:
        """Return registered rules."""
        return list(self._rules)

    def evaluate(
        self,
        transaction: Transaction,
        past_transactions: Iterable[Transaction] | None = None,
        user_stats: UserStats | None = None,
    ) -> ScoringResponse:
        """Evaluate all enabled rules against the transaction and return a ScoringResponse."""
        context = build_evaluation_context(
            current_tx=transaction,
            past_transactions=past_transactions,
            user_stats=user_stats,
        )

        all_results = call_rule_engine(
            transaction, context, config=self.config, rules=self._rules
        )
        triggered_results = [r for r in all_results if r.triggered]
        total_score = sum(r.points for r in triggered_results)

        risk_label = assign_risk_label(total_score, self.config)
        logger.info(
            "Scored tx=%s user=%s history=%d risk_score=%d risk_label=%s triggered=%s",
            transaction.transaction_id or "-",
            transaction.user_id,
            len(context.past_transactions),
            total_score,
            risk_label.value,
            [r.rule for r in triggered_results],
        )

        return ScoringResponse(
            risk_score=total_score,
            risk_label=risk_label,
            triggered_rules=triggered_results,
            all_rule_results=all_results,
        )


def score_transaction(
    transaction: Transaction,
    *,
    past_transactions: Iterable[Transaction] | None = None,
    user_stats: UserStats | None = None,
    config: ScoringConfig | None = None,
    rules: Iterable[BaseRule] | None = None,
) -> ScoringResponse:
    """Convenience scoring service function for transaction submission or /score API."""
    engine = RuleEngine(rules=rules, config=config)
    return engine.evaluate(
        transaction=transaction,
        past_transactions=past_transactions,
        user_stats=user_stats,
    )
