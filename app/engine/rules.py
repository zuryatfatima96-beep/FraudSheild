"""Modular, independent fraud detection rules for FraudShield Part 2."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Iterable

from .history import EvaluationContext, build_evaluation_context
from .schemas import RuleResult, ScoringConfig, Transaction


class BaseRule(ABC):
    """Base interface for all FraudShield rules. Add new rules by subclassing BaseRule."""

    name: str

    def is_enabled(self, config: ScoringConfig) -> bool:
        return True

    @abstractmethod
    def evaluate(
        self,
        tx: Transaction,
        context: EvaluationContext,
        config: ScoringConfig,
    ) -> RuleResult:
        """Evaluate a transaction and return a RuleResult."""


class HighAmountRule(BaseRule):
    """Triggers when transaction amount is significantly higher than user's historical average."""

    name = "HIGH_AMOUNT"

    def is_enabled(self, config: ScoringConfig) -> bool:
        return config.high_amount_enabled

    def evaluate(
        self,
        tx: Transaction,
        context: EvaluationContext,
        config: ScoringConfig,
    ) -> RuleResult:
        points = config.high_amount_points
        multiplier = config.high_amount_multiplier
        min_history = config.high_amount_min_history
        min_avg = config.high_amount_min_avg
        abs_fallback = config.high_amount_absolute_fallback

        has_enough_history = len(context.past_transactions) >= min_history or (
            context.average_amount is not None and min_history <= 1
        )

        # Edge case: first transaction / no history -> optionally check absolute fallback
        if not has_enough_history or context.average_amount is None:
            if abs_fallback is not None and tx.amount >= abs_fallback:
                return RuleResult(
                    rule=self.name,
                    triggered=True,
                    points=points,
                    reason=(
                        f"Amount {tx.amount:.2f} exceeds absolute threshold "
                        f"{abs_fallback:.2f} (no prior history)"
                    ),
                )
            return RuleResult(
                rule=self.name,
                triggered=False,
                points=0,
                reason="Insufficient transaction history for average comparison",
            )

        avg = context.average_amount
        # Edge case: zero or very small average amount
        if avg < min_avg:
            if abs_fallback is not None and tx.amount >= abs_fallback:
                return RuleResult(
                    rule=self.name,
                    triggered=True,
                    points=points,
                    reason=(
                        f"Amount {tx.amount:.2f} exceeds absolute threshold {abs_fallback:.2f} "
                        f"(historical average {avg:.2f} below minimum {min_avg:.2f})"
                    ),
                )
            return RuleResult(
                rule=self.name,
                triggered=False,
                points=0,
                reason=f"User average ({avg:.2f}) is too small for multiplier comparison",
            )

        ratio = tx.amount / avg
        if ratio > multiplier:
            return RuleResult(
                rule=self.name,
                triggered=True,
                points=points,
                reason=f"Amount is {ratio:.1f}x higher than user average ({avg:.2f})",
            )

        return RuleResult(
            rule=self.name,
            triggered=False,
            points=0,
            reason=f"Amount is {ratio:.1f}x user average (within {multiplier:.1f}x limit)",
        )


class RapidRepeatsRule(BaseRule):
    """Triggers when too many transactions occur within a short rolling time window."""

    name = "RAPID_REPEATS"

    def is_enabled(self, config: ScoringConfig) -> bool:
        return config.rapid_repeats_enabled

    def evaluate(
        self,
        tx: Transaction,
        context: EvaluationContext,
        config: ScoringConfig,
    ) -> RuleResult:
        window = config.rapid_repeats_window_minutes
        min_count = config.rapid_repeats_min_count
        points = config.rapid_repeats_points

        recent = context.transactions_in_window(tx, window_minutes=window)
        total_count = len(recent) + 1  # Include current transaction

        if total_count >= min_count:
            return RuleResult(
                rule=self.name,
                triggered=True,
                points=points,
                reason=f"{total_count} transactions in last {window} minutes",
            )

        return RuleResult(
            rule=self.name,
            triggered=False,
            points=0,
            reason=f"{total_count} transaction(s) in last {window} minutes (threshold {min_count})",
        )


class SuddenLocationChangeRule(BaseRule):
    """Triggers when current location differs from user's recent location(s) within window."""

    name = "SUDDEN_LOCATION_CHANGE"

    def is_enabled(self, config: ScoringConfig) -> bool:
        return config.location_change_enabled

    def evaluate(
        self,
        tx: Transaction,
        context: EvaluationContext,
        config: ScoringConfig,
    ) -> RuleResult:
        if not tx.location:
            return RuleResult(
                rule=self.name,
                triggered=False,
                points=0,
                reason="Location not provided on current transaction",
            )

        window = config.location_change_window_minutes
        points = config.location_change_points
        current_loc = tx.location.lower()

        recent_in_window = context.transactions_in_window(tx, window_minutes=window)
        # Compare with the most recent located transaction only. Comparing with
        # every transaction in the window re-flagged each follow-up purchase in
        # the new city for a full hour.
        located = [t for t in recent_in_window if t.location]
        for prev in located[-1:]:
            if prev.location.lower() != current_loc:
                minutes_apart = max(
                    0, int((tx.timestamp - prev.timestamp).total_seconds() // 60)
                )
                return RuleResult(
                    rule=self.name,
                    triggered=True,
                    points=points,
                    reason=(
                        f"Location changed from '{prev.location}' to '{tx.location}' "
                        f"within {minutes_apart} minute(s)"
                    ),
                )

        # Fallback if only pre-computed last_locations from Part 1 were supplied
        if not context.past_transactions and context.recent_locations:
            last_loc = context.recent_locations[-1]
            if last_loc.lower() != current_loc:
                return RuleResult(
                    rule=self.name,
                    triggered=True,
                    points=points,
                    reason=f"Location '{tx.location}' differs from recent location '{last_loc}'",
                )

        return RuleResult(
            rule=self.name,
            triggered=False,
            points=0,
            reason="No sudden location change detected",
        )


class NewChannelRule(BaseRule):
    """Triggers when the user transacts through a channel they have never used before."""

    name = "NEW_CHANNEL"

    def is_enabled(self, config: ScoringConfig) -> bool:
        return config.new_channel_enabled

    def evaluate(
        self,
        tx: Transaction,
        context: EvaluationContext,
        config: ScoringConfig,
    ) -> RuleResult:
        if not tx.channel:
            return RuleResult(
                rule=self.name,
                triggered=False,
                points=0,
                reason="Channel not provided on current transaction",
            )

        # Edge case: first transaction or no prior channel history
        if not context.known_channels:
            return RuleResult(
                rule=self.name,
                triggered=False,
                points=0,
                reason="No prior channel history for user",
            )

        if len(context.past_transactions) < config.new_channel_min_history and context.past_transactions:
            return RuleResult(
                rule=self.name,
                triggered=False,
                points=0,
                reason="Insufficient history for channel baseline",
            )

        if tx.channel not in context.known_channels:
            return RuleResult(
                rule=self.name,
                triggered=True,
                points=config.new_channel_points,
                reason=(
                    f"Channel '{tx.channel}' has not been used before "
                    f"(known: {sorted(context.known_channels)})"
                ),
            )

        return RuleResult(
            rule=self.name,
            triggered=False,
            points=0,
            reason=f"Channel '{tx.channel}' matches user history",
        )


def default_rules() -> list[BaseRule]:
    """Return the 4 standard FraudShield rules."""
    return [
        HighAmountRule(),
        RapidRepeatsRule(),
        SuddenLocationChangeRule(),
        NewChannelRule(),
    ]


def call_rule_engine(
    transaction: Transaction,
    history: Iterable[Transaction] | EvaluationContext | None,
    config: ScoringConfig | None = None,
    rules: Iterable[BaseRule] | None = None,
) -> list[RuleResult]:
    """Run every enabled rule on `transaction` using the user's `history`.

    `history` may be the user's past transactions or an already-built EvaluationContext.
    Returns one RuleResult per enabled rule (triggered or not).
    """
    config = config if config is not None else ScoringConfig()
    context = (
        history
        if isinstance(history, EvaluationContext)
        else build_evaluation_context(transaction, past_transactions=history)
    )
    active = list(rules) if rules is not None else default_rules()
    return [
        rule.evaluate(transaction, context, config)
        for rule in active
        if rule.is_enabled(config)
    ]
