"""Ask -> review -> approve -> run, in the terminal. The human approval step is not skippable.

    python -m scripts.run "average rent of 2 BHK flats by city"
    python -m scripts.run --sql-file my_query.sql          # run your own (edited) SQL; same checks apply
    python -m scripts.run "..." --csv results.csv           # also save all returned rows

Results are printed here / saved locally only. They are never sent to the AI.
"""
import argparse
import csv
import sys
from pathlib import Path

from app.bq import QueryError, check_connection, dry_run, execute, get_client
from app.catalog import load_catalog
from app.config import get_settings
from app.llm import LLMError, SqlGenerator
from app.sql_guard import GuardError, check_sql

ap = argparse.ArgumentParser()
src = ap.add_mutually_exclusive_group(required=True)
src.add_argument("question", nargs="?")
src.add_argument("--sql-file", type=Path, help="run SQL from a file (written with logical table names)")
ap.add_argument("--csv", type=Path, help="save the returned rows to this CSV file")
ap.add_argument("--show", type=int, default=20, help="rows to print (default 20)")
args = ap.parse_args()

s = get_settings()
catalog = load_catalog(s)
client = get_client(s)

conn = check_connection(s, catalog.physical_id("listings"), client)
if not conn.ok:
    sys.exit("Refusing to run: " + "; ".join(conn.problems))


def mb(n: int | None) -> str:
    return "?" if n is None else f"{n / 1e6:.2f} MB"


# 1. Get SQL --------------------------------------------------------------------------------
params: dict[str, str] = {}
if args.question:
    gen = SqlGenerator(s, catalog, dry_run=lambda g, p: dry_run(client, g.physical_sql, p))
    try:
        g = gen.generate(args.question)
    except LLMError as e:
        sys.exit(f"AI error: {e}")
    if g.answer.status == "clarify":
        sys.exit(f"The AI needs more detail: {g.answer.clarifying_question}")
    sql, params = g.guard.sql, g.parameters
    print(f"\nmodel: {g.model} ({g.latency_ms} ms, {g.attempts} attempt(s))")
    print(f"\n{sql}\n")
    print(f"explanation : {g.answer.explanation}")
    for a in g.answer.assumptions:
        print(f"assumption  : {a}")
else:
    sql = args.sql_file.read_text(encoding="utf-8")

# 2. Guard + dry run on exactly what will run (re-checked even for AI SQL) --------------------
try:
    guard = check_sql(sql, catalog, allowed_parameters=set(params),
                      default_limit=s.default_limit, max_rows=s.max_rows)
    estimate = dry_run(client, guard.physical_sql, params)
except GuardError as e:
    sys.exit("Blocked by the SQL guard:\n  - " + "\n  - ".join(e.problems))
except Exception as e:  # noqa: BLE001
    sys.exit(f"BigQuery rejected the SQL: {str(e).splitlines()[0]}")

if args.sql_file:
    print(f"\n{guard.sql}\n")
print(f"tables      : {', '.join(guard.tables)}")
if guard.sensitive_tables:
    print(f"SENSITIVE   : {', '.join(guard.sensitive_tables)} hold customer data")
for n in guard.notes:
    print(f"guard       : {n}")
if params:
    print(f"parameters  : {', '.join('@' + p for p in params)} (filled in from your question)")
print(f"will scan   : {mb(estimate)} (limit {mb(s.max_bytes_billed)})")

# 3. Human approval -------------------------------------------------------------------------
if input("\nRun this query? [y/N] ").strip().lower() not in ("y", "yes"):
    sys.exit("Not run.")

# 4. Execute --------------------------------------------------------------------------------
try:
    r = execute(client, guard.physical_sql, params, max_bytes_billed=s.max_bytes_billed,
                max_rows=s.max_rows, timeout_s=s.query_timeout_s)
except QueryError as e:
    sys.exit(f"Query failed: {e}")

names = [c["name"] for c in r.columns]
shown = r.rows[: args.show]
widths = [min(30, max(len(n), *(len(str(row[i])) for row in shown))) if shown else len(n)
          for i, n in enumerate(names)]
print()
print("  ".join(n.ljust(w)[:w] for n, w in zip(names, widths)))
print("  ".join("-" * w for w in widths))
for row in shown:
    print("  ".join(("" if v is None else str(v)).ljust(w)[:w] for v, w in zip(row, widths)))
more = f", showing {len(shown)}" if len(shown) < r.row_count else ""
print(f"\n{r.row_count} row(s){more}"
      + (f" (query produced {r.total_rows}; capped at {s.max_rows})" if r.truncated else "")
      + f" | scanned {mb(r.bytes_processed)}, billed {mb(r.bytes_billed)}"
      + (" (cached)" if r.cache_hit else "") + f" | {r.duration_ms} ms | job {r.job_id}")

if args.csv:
    with args.csv.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(names)
        w.writerows(r.rows)
    print(f"saved {r.row_count} rows to {args.csv}")
