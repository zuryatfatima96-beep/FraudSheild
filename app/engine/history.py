"""History context builder for Part 2 Rule Engine.

Bridges Part 1's past transactions and/or pre-computed user stats into a clean,
edge-case-safe EvaluationContext for all rules.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Iterable

from .schemas import Transaction, UserStats


@dataclass(slots=True)
class EvaluationContext:
    """Normalized user history and stats available to each rule."""

    past_transactions: list[Transaction]
    average_amount: float | None
    known_channels: set[str]
    recent_locations: list[str]

    def transactions_in_window(
        self,
        current_tx: Transaction,
        window_minutes: int,
    ) -> list[Transaction]:
        """Return prior transactions within [current_tx.timestamp - window_minutes, current_tx.timestamp]."""
        window_start = current_tx.timestamp - timedelta(minutes=window_minutes)
        return [
            tx
            for tx in self.past_transactions
            if window_start <= tx.timestamp <= current_tx.timestamp
            and (current_tx.transaction_id is None or tx.transaction_id != current_tx.transaction_id)
        ]


def build_evaluation_context(
    current_tx: Transaction,
    past_transactions: Iterable[Transaction] | None = None,
    user_stats: UserStats | None = None,
) -> EvaluationContext:
    """Build an EvaluationContext from Part 1's past transactions and/or stats."""
    def _is_prior_for_user(tx: Transaction) -> bool:
        """Keep only this user's earlier transactions (never other users', never the current one)."""
        return (
            tx.user_id == current_tx.user_id
            and tx.timestamp <= current_tx.timestamp
            and (current_tx.transaction_id is None or tx.transaction_id != current_tx.transaction_id)
        )

    prior = [tx for tx in (past_transactions or ()) if _is_prior_for_user(tx)]
    prior.sort(key=lambda tx: tx.timestamp)

    # Merge recent_transactions from UserStats if past_transactions wasn't provided
    if not prior and user_stats and user_stats.recent_transactions:
        prior = [tx for tx in user_stats.recent_transactions if _is_prior_for_user(tx)]
        prior.sort(key=lambda tx: tx.timestamp)

    if user_stats and user_stats.average_amount is not None:
        avg_amount: float | None = user_stats.average_amount
    elif prior:
        avg_amount = sum(tx.amount for tx in prior) / len(prior)
    else:
        avg_amount = None

    known_channels = {tx.channel for tx in prior if tx.channel}
    if user_stats and user_stats.known_channels:
        known_channels |= {c.strip().lower() for c in user_stats.known_channels if c and c.strip()}

    recent_locations = [tx.location for tx in prior if tx.location]
    if not recent_locations and user_stats and user_stats.last_locations:
        recent_locations = [loc.strip() for loc in user_stats.last_locations if loc and loc.strip()]

    return EvaluationContext(
        past_transactions=prior,
        average_amount=avg_amount,
        known_channels=known_channels,
        recent_locations=recent_locations,
    )
