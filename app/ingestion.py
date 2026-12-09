"""POST /transactions and GET /users/{user_id}/history."""
import json
import sqlite3
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

from app.db import get_conn
from app.rules import evaluate_transaction

router = APIRouter()

RECENT_LIMIT = 100  # how many past transactions the rule engine gets to see


def to_utc_iso(ts: str) -> str:
    """Store every timestamp as UTC 'Z' so string ordering == time ordering."""
    parsed = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


class TransactionIn(BaseModel):
    transaction_id: str = Field(min_length=1)
    user_id: str = Field(min_length=1)
    amount: float = Field(gt=0, allow_inf_nan=False)
    timestamp: str
    location: str = Field(min_length=1)
    channel: str = Field(min_length=1)

    @field_validator("timestamp")
    @classmethod
    def check_timestamp(cls, v: str) -> str:
        try:
            # fromisoformat on older Pythons does not accept a trailing "Z".
            datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            raise ValueError("must be a valid ISO 8601 timestamp, e.g. 2026-01-31T10:30:00Z")
        return v


@router.post("/transactions", status_code=201)
def create_transaction(txn: TransactionIn, conn: sqlite3.Connection = Depends(get_conn)):
    data = txn.model_dump()
    data["timestamp"] = to_utc_iso(txn.timestamp)

    row = conn.execute(
        "SELECT transaction_count, average_amount FROM user_history WHERE user_id = ?",
        (txn.user_id,),
    ).fetchone()
    count = row["transaction_count"] if row else 0
    avg = row["average_amount"] if row else 0.0

    # History as it was BEFORE this transaction, for the rule engine.
    recent = conn.execute(
        "SELECT transaction_id, user_id, amount, timestamp, location, channel "
        "FROM transactions WHERE user_id = ? ORDER BY timestamp DESC LIMIT ?",
        (txn.user_id, RECENT_LIMIT),
    ).fetchall()
    channels = conn.execute(
        "SELECT DISTINCT channel FROM transactions WHERE user_id = ?", (txn.user_id,)
    ).fetchall()
    result = evaluate_transaction(
        data,
        {
            "transaction_count": count,
            "average_amount": avg,
            "recent_transactions": [dict(r) for r in recent],
            "known_channels": [r["channel"] for r in channels],
        },
    )

    try:
        conn.execute(
            "INSERT INTO transactions (transaction_id, user_id, amount, timestamp, location, channel, "
            "risk_score, risk_level, status, reasons) "
            "VALUES (:transaction_id, :user_id, :amount, :timestamp, :location, :channel, "
            ":risk_score, :risk_level, 'pending', :reasons)",
            {
                **data,
                "risk_score": result["score"],
                "risk_level": result["risk_level"],
                "reasons": json.dumps(result["reasons"]),
            },
        )
    except sqlite3.IntegrityError:
        conn.rollback()
        raise HTTPException(
            status_code=409,
            detail=f"Transaction '{txn.transaction_id}' already exists.",
        )

    # Running average: (old_avg * old_count + amount) / new_count
    new_count = count + 1
    new_avg = (avg * count + txn.amount) / new_count
    conn.execute(
        "INSERT INTO user_history (user_id, transaction_count, average_amount) VALUES (?, ?, ?) "
        "ON CONFLICT(user_id) DO UPDATE SET "
        "transaction_count = excluded.transaction_count, average_amount = excluded.average_amount",
        (txn.user_id, new_count, new_avg),
    )
    conn.commit()

    return {
        "transaction": data,
        "score": result["score"],
        "risk_level": result["risk_level"],
        "reasons": result["reasons"],
        "status": "pending",
    }


@router.get("/users/{user_id}/history")
def get_user_history(user_id: str, conn: sqlite3.Connection = Depends(get_conn)):
    stats = conn.execute(
        "SELECT transaction_count, average_amount FROM user_history WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    rows = conn.execute(
        "SELECT transaction_id, user_id, amount, timestamp, location, channel "
        "FROM transactions WHERE user_id = ? ORDER BY timestamp, transaction_id",
        (user_id,),
    ).fetchall()
    return {
        "user_id": user_id,
        "transaction_count": stats["transaction_count"] if stats else 0,
        "average_amount": stats["average_amount"] if stats else 0.0,
        "transactions": [dict(r) for r in rows],
    }
