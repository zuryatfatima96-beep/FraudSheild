"""Load transactions into a running FraudShield server and print the scores.

    python scripts/load_sample_data.py                       # data/sample_transactions.json
    python scripts/load_sample_data.py --file my.csv --base-url http://127.0.0.1:8000

Accepts .json (list of objects) or .csv (header row). Rows are sent oldest
first so each user's history builds up in time order. A 409 (duplicate
transaction_id) is reported, not fatal. Uses only the standard library.
"""
import argparse
import csv
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

FIELDS = ["transaction_id", "user_id", "amount", "timestamp", "location", "channel"]


def read_rows(path: Path) -> list[dict]:
    if path.suffix.lower() == ".csv":
        with path.open(newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))
    return json.loads(path.read_text(encoding="utf-8"))


CAMEL = {"transactionId": "transaction_id", "userId": "user_id"}


def normalize(row: dict) -> dict:
    """Accept camelCase keys (transactionId, userId) as well as snake_case."""
    return {CAMEL.get(k, k): v for k, v in row.items()}


def post(base_url: str, row: dict) -> tuple[int, dict]:
    body = {k: row.get(k) for k in FIELDS}
    try:
        body["amount"] = float(body["amount"])
    except (TypeError, ValueError):
        pass  # let the API report the validation error
    req = urllib.request.Request(
        base_url.rstrip("/") + "/transactions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw or b"{}")
        except ValueError:
            return e.code, {"detail": raw.decode(errors="replace")[:200]}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file", default=str(Path(__file__).resolve().parent.parent / "data" / "sample_transactions.json"))
    ap.add_argument("--base-url", default="http://127.0.0.1:8000")
    args = ap.parse_args()

    rows = [normalize(r) for r in read_rows(Path(args.file))]
    # Stable sort: duplicates keep their file order.
    rows.sort(key=lambda r: str(r.get("timestamp", "")))
    ok = rejected = 0
    for row in rows:
        try:
            status, body = post(args.base_url, row)
        except urllib.error.URLError as e:
            print(f"Cannot reach {args.base_url}: {e.reason}. Is the server running?", file=sys.stderr)
            return 1
        tid = row.get("transaction_id")
        if status == 201:
            ok += 1
            rules = ",".join(r["rule"] for r in body["reasons"]) or "-"
            print(f"201 {tid:<8} {row['user_id']:<7} {body['risk_level']:<6} score={body['score']:<3} {rules}")
        else:
            rejected += 1
            print(f"{status} {tid:<8} {row.get('user_id')!s:<7} {body.get('detail') or body.get('errors')}")
    print(f"\nLoaded {ok}, rejected {rejected}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
