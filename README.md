# FraudShield: Transaction Anomaly Detection Engine

A FastAPI + SQLite backend that ingests payment transactions, scores them against
configurable fraud rules, explains which rules fired, and lets a reviewer work through
the flagged ones. Prototype for the CloudForge AI Hackathon '26; **not** a production
payment decision system.

## Features
- **Ingestion**: `POST /transactions` validates input, rejects duplicate `transaction_id` (409).
- **User history**: per-user transaction list, count and running average amount.
- **Rule engine** (`app/engine/`): 4 rules, points, LOW / MEDIUM / HIGH label, and the list of rules that fired.
- **Review workflow**: mark a transaction `reviewed`, `confirmed_suspicious` or `cleared`.
- **Search**: filter by risk level, user, review status, minimum score; paginated.
- **Swagger UI** at `/docs`.

## Quick start
Python 3.11+.
```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m uvicorn app.main:app --reload                 # http://127.0.0.1:8000/docs
```
In a second terminal, load the sample data and run the tests:
```bash
python scripts/load_sample_data.py          # posts data/sample_transactions.json
python -m pytest -q
```
The database is `fraudshield.db` in the working directory (override with `FRAUDSHIELD_DB=path`).
Older database files are migrated automatically on startup.

## Rules
| Rule | Fires when | Points |
|---|---|---|
| `HIGH_AMOUNT` | amount > 3x the user's average (first-ever transaction: amount >= 5000) | 40 |
| `RAPID_REPEATS` | 3 or more transactions within 15 minutes | 35 |
| `SUDDEN_LOCATION_CHANGE` | location differs from the user's previous transaction within 60 minutes | 30 |
| `NEW_CHANNEL` | channel never used by this user before (needs some history) | 20 |

Labels: score 0-30 **low**, 31-60 **medium**, 61+ **high**. Points, windows, multipliers and thresholds
are fields of `ScoringConfig` in `app/engine/schemas.py`. Override them without touching code:
```bash
echo '{"high_amount_multiplier": 5, "medium_max_score": 50}' > rules.json
FRAUDSHIELD_RULES_CONFIG=rules.json python -m uvicorn app.main:app
```
New rules: subclass `BaseRule` in `app/engine/rules.py` and add it to `default_rules()`.

## API and cURL examples
```bash
# 1. Submit a transaction (returns score, risk_level and the rules that fired)
curl -s -X POST localhost:8000/transactions -H 'Content-Type: application/json' -d '{
  "transaction_id":"t-1","user_id":"alice","amount":450,
  "timestamp":"2026-12-09T10:00:00Z","location":"London","channel":"atm"}'

# 2. Same id again -> 409
# 3. User history (count, average, all transactions)
curl -s localhost:8000/users/alice/history

# 4. Review queue: high risk, not yet reviewed
curl -s "localhost:8000/transactions?risk_level=high&status=pending"

# 5. Search by user / minimum score / pagination
curl -s "localhost:8000/transactions?user_id=alice&min_score=40&limit=20&offset=0"

# 6. One transaction
curl -s localhost:8000/transactions/t-1

# 7. Review decision: reviewed | confirmed_suspicious | cleared
curl -s -X PATCH localhost:8000/transactions/t-1/review \
  -H 'Content-Type: application/json' -d '{"status":"confirmed_suspicious"}'
```
Example response of (1):
```json
{
  "transaction": {"transaction_id":"t-1","user_id":"alice","amount":450.0,"timestamp":"2026-12-09T10:00:00Z","location":"London","channel":"atm"},
  "score": 90, "risk_level": "high", "status": "pending",
  "reasons": [
    {"rule":"HIGH_AMOUNT","points":40,"reason":"Amount is 4.5x higher than user average (100.00)"},
    {"rule":"SUDDEN_LOCATION_CHANGE","points":30,"reason":"Location changed from 'Lahore' to 'London' within 20 minute(s)"},
    {"rule":"NEW_CHANNEL","points":20,"reason":"Channel 'atm' has not been used before (known: ['mobile'])"}
  ]
}
```
Errors: `422 {"errors":[{"field","message"}]}` for invalid input, `404` for an unknown transaction, `409` for a duplicate id.

## Sample data and tests
`data/sample_transactions.json` (20 transactions, 5 users; loader accepts camelCase or snake_case keys):

| User | Scenario | Result |
|---|---|---|
| U001 | 3 small transactions, then 5000 | `HIGH_AMOUNT` (medium) |
| U002 | 6 transactions 20 s apart | `RAPID_REPEATS` from the 3rd (medium) |
| U003 | Lahore, then London 10 min later | `SUDDEN_LOCATION_CHANGE` (30 points, low) |
| U004 | WEB x3, then ATM | `NEW_CHANNEL` (low) |
| U005 | 9500 from Dubai/ONLINE 3 min after a POS purchase | amount + location + channel, **high** |

Tests: `python -m pytest -q` runs unit tests (`test_engine.py`), API tests (`test_ingestion.py`, `test_review.py`,
`test_history.py`), end-to-end scoring (`test_scoring_integration.py`) and black-box scenarios (`test_scenarios.py`).

## Design notes
- Timestamps are stored as UTC (`...Z`), so `+05:00` and naive inputs compare correctly. Naive timestamps are assumed UTC.
- The engine scores against history **before** the new transaction; the average is the user's all-time average.
- Rules see the user's 100 most recent transactions plus all channels ever used.
- Layout: `app/ingestion.py` (submit, history), `app/rules.py` (API to engine adapter), `app/engine/` (rules, scoring; see `app/engine/README.md`),
  `app/review.py` (review, search), `app/db.py` (schema, migration), `scripts/` and `data/` (sample data).

## Limits
Single-process SQLite; no authentication; the first transaction of a new user can only be judged by the absolute-amount fallback;
rules are heuristics, not a trained model.
