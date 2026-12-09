"""Domain schemas and configuration models for FraudShield Part 2 (Rule Engine + Scoring)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class RiskLabel(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


def normalize_timestamp(ts: datetime | str) -> datetime:
    """Parse an ISO-8601 string or normalize a datetime to UTC."""
    if isinstance(ts, str):
        parsed = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    else:
        parsed = ts
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


@dataclass(slots=True)
class Transaction:
    """Transaction payload evaluated by the Rule Engine."""

    user_id: str
    amount: float
    timestamp: datetime
    location: str | None = None
    channel: str | None = None
    transaction_id: str | None = None

    def __post_init__(self) -> None:
        if not self.user_id or not self.user_id.strip():
            raise ValueError("user_id must be a non-empty string")
        if self.amount < 0:
            raise ValueError("amount must be non-negative")
        self.user_id = self.user_id.strip()
        self.timestamp = normalize_timestamp(self.timestamp)
        if self.location is not None:
            self.location = self.location.strip() or None
        if self.channel is not None:
            self.channel = self.channel.strip().lower() or None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Transaction:
        """Build a Transaction from a dictionary (e.g., Part 1 API payload)."""
        return cls(
            transaction_id=data.get("transaction_id") or data.get("id"),
            user_id=str(data["user_id"]),
            amount=float(data["amount"]),
            timestamp=data["timestamp"],
            location=data.get("location"),
            channel=data.get("channel"),
        )


@dataclass(slots=True)
class UserStats:
    """Optional pre-computed user stats from Part 1."""

    average_amount: float | None = None
    recent_transactions: list[Transaction] = field(default_factory=list)
    last_locations: list[str] = field(default_factory=list)
    known_channels: set[str] = field(default_factory=set)


@dataclass(slots=True)
class RuleResult:
    """Evaluation output returned by an individual rule."""

    rule: str
    triggered: bool
    points: int
    reason: str

    def to_triggered_dict(self) -> dict[str, Any]:
        return {
            "rule": self.rule,
            "points": self.points,
            "reason": self.reason,
        }


@dataclass(slots=True)
class ScoringConfig:
    """Configurable thresholds and weights for the Rule Engine and Risk Scoring."""

    # Risk label thresholds (0-30 LOW, 31-60 MEDIUM, 61+ HIGH by default)
    low_max_score: int = 30
    medium_max_score: int = 60

    # High Amount Rule
    high_amount_enabled: bool = True
    high_amount_points: int = 40
    high_amount_multiplier: float = 3.0
    high_amount_min_history: int = 1
    high_amount_min_avg: float = 1.0  # Guards against zero / tiny average amounts
    high_amount_absolute_fallback: float | None = 5000.0

    # Rapid Repeats Rule
    rapid_repeats_enabled: bool = True
    rapid_repeats_points: int = 35
    rapid_repeats_window_minutes: int = 15
    rapid_repeats_min_count: int = 3  # Trigger at 3+ transactions in window

    # Sudden Location Change Rule
    location_change_enabled: bool = True
    location_change_points: int = 30
    location_change_window_minutes: int = 60

    # New Channel Rule
    new_channel_enabled: bool = True
    new_channel_points: int = 20
    new_channel_min_history: int = 1


@dataclass(slots=True)
class ScoringResponse:
    """Explainable risk scoring output matching the FraudShield API contract."""

    risk_score: int
    risk_label: RiskLabel
    triggered_rules: list[RuleResult]
    all_rule_results: list[RuleResult] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize to the exact JSON structure expected by callers / /score API."""
        return {
            "risk_score": self.risk_score,
            "risk_label": self.risk_label.value,
            "triggered_rules": [r.to_triggered_dict() for r in self.triggered_rules],
        }
