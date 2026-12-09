"""Transaction review and search endpoints."""
import json
import sqlite3
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, field_validator

from app.db import get_conn

router = APIRouter()


RiskLevel = Literal["low", "medium", "high"]
ReviewStatus = Literal["pending", "reviewed", "confirmed_suspicious", "cleared"]


def serialize(row) -> dict:
    """Row -> dict, with the stored JSON `reasons` turned back into a list."""
    d = dict(row)
    d["reasons"] = json.loads(d.get("reasons") or "[]")
    return d


class ReviewUpdate(BaseModel):
    status: str

    @field_validator("status")
    @classmethod
    def validate_status(cls, value: str) -> str:
        allowed = ("reviewed", "confirmed_suspicious", "cleared")
        if value not in allowed:
            raise ValueError(
                "status must be one of: reviewed, confirmed_suspicious, cleared"
            )
        return value


@router.patch("/transactions/{transaction_id}/review")
def update_transaction_review(
    transaction_id: str,
    update: ReviewUpdate,
    conn: sqlite3.Connection = Depends(get_conn),
):
    row = conn.execute(
        "SELECT transaction_id FROM transactions WHERE transaction_id = ?",
        (transaction_id,),
    ).fetchone()

    if row is None:
        raise HTTPException(status_code=404, detail="Transaction not found.")

    conn.execute(
        "UPDATE transactions SET status = ? WHERE transaction_id = ?",
        (update.status, transaction_id),
    )
    conn.commit()

    updated = conn.execute(
        "SELECT * FROM transactions WHERE transaction_id = ?",
        (transaction_id,),
    ).fetchone()
    return {"transaction": serialize(updated)}


@router.get("/transactions/{transaction_id}")
def get_transaction(transaction_id: str, conn: sqlite3.Connection = Depends(get_conn)):
    row = conn.execute(
        "SELECT * FROM transactions WHERE transaction_id = ?", (transaction_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Transaction not found.")
    return {"transaction": serialize(row)}


@router.get("/transactions")
def search_transactions(
    risk_level: Optional[RiskLevel] = Query(default=None),
    user_id: Optional[str] = Query(default=None),
    status: Optional[ReviewStatus] = Query(default=None),
    min_score: Optional[int] = Query(default=None, ge=0),
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    conn: sqlite3.Connection = Depends(get_conn),
):
    query = "SELECT * FROM transactions"
    conditions = []
    values = []

    if risk_level is not None:
        conditions.append("risk_level = ?")
        values.append(risk_level)

    if user_id is not None:
        conditions.append("user_id = ?")
        values.append(user_id)

    if status is not None:
        conditions.append("status = ?")
        values.append(status)

    if min_score is not None:
        conditions.append("risk_score >= ?")
        values.append(min_score)

    where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
    total = conn.execute("SELECT COUNT(*) FROM transactions" + where, values).fetchone()[0]

    query += where + " ORDER BY timestamp DESC, transaction_id DESC LIMIT ? OFFSET ?"
    rows = conn.execute(query, values + [limit, offset]).fetchall()
    return {"total": total, "transactions": [serialize(row) for row in rows]}
