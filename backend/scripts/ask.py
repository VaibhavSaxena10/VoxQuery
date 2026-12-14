"""Ask one question and see the SQL the AI writes (nothing is executed).

    python -m scripts.ask "3 BHK flats for sale under 1 crore"
    python -m scripts.ask "..." --model google/gemma-4-31b-it:free --dry-run

--dry-run asks BigQuery to validate the SQL and estimate its cost. It reads no data.
"""
import argparse
import sys

from app.catalog import load_catalog
from app.config import get_settings
from app.llm import LLMError, SqlGenerator

ap = argparse.ArgumentParser()
ap.add_argument("question")
ap.add_argument("--model", help="use only this model (no fallback)")
ap.add_argument("--dry-run", action="store_true", help="validate with BigQuery (reads no data)")
args = ap.parse_args()

s = get_settings()
catalog = load_catalog(s)
try:
    g = SqlGenerator(s, catalog).generate(args.question, model=args.model)
except LLMError as e:
    sys.exit(f"LLM error: {e}")

a = g.answer
print(f"sent to AI : {g.redacted_question}")
if g.parameters:
    print(f"kept local : {', '.join(g.parameters)}  (values never sent)")
print(f"model      : {g.model}   attempts: {g.attempts}   {g.latency_ms} ms")
for err in g.errors:
    print(f"  note: {err}")
print()
if a.status == "clarify":
    print(f"AI asks: {a.clarifying_question}")
    sys.exit(0)
print(a.sql.strip(), "\n")
print(f"explanation: {a.explanation}")
for x in a.assumptions:
    print(f"assumption : {x}")

if args.dry_run:
    from app.bq import dry_run, get_client
    try:
        n = dry_run(get_client(s), g.physical_sql, g.parameters)
        print(f"\ndry run    : valid, would scan {n / 1e6:.2f} MB")
    except Exception as e:  # noqa: BLE001
        print(f"\ndry run    : INVALID: {str(e).splitlines()[0][:300]}")
