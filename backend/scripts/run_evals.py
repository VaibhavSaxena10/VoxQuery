"""Step 8: how often does each model write SQL that returns the RIGHT answer?

    python -m scripts.run_evals --check-golden        # golden SQL passes the guard + a dry run (reads no data)
    python -m scripts.run_evals                       # accuracy of OPENROUTER_MODELS on evals/golden.yaml
    python -m scripts.run_evals --models orchestrator # the small/large routing, as the app uses it
    python -m scripts.run_evals --models a:free,b:free --cases rent_2bhk_ready,builder_delay

For each case the model's SQL and the golden SQL both run (read-only, under the bytes cap) and their
results are compared in memory by app/evals.py. Only verdicts are printed and saved: never result values.
BigQuery error text can quote values, so it is hidden unless you pass --show-errors.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from app.bq import check_connection, dry_run, execute, first_line, get_client
from app.catalog import load_catalog
from app.config import get_settings
from app.evals import Case, Table, compare, load_cases, prepare
from app.llm import LLMError, SqlGenerator

sys.stdout.reconfigure(line_buffering=True)
RESULTS_DIR = Path(__file__).resolve().parents[1] / "evals" / "results"
ROW_CAP = 10_000
ORCHESTRATOR = "orchestrator"  # as a model name: let the app choose, as it does for real questions

ap = argparse.ArgumentParser()
ap.add_argument("--models", help="comma-separated; default: OPENROUTER_MODELS")
ap.add_argument("--cases", help="comma-separated case ids; default: all")
ap.add_argument("--pause", type=float, default=4.0, help="seconds between LLM calls (free-tier rate limits)")
ap.add_argument("--check-golden", action="store_true", help="only validate the golden SQL; runs nothing")
ap.add_argument("--show-errors", action="store_true", help="print BigQuery error text (may quote data values)")
args = ap.parse_args()

s = get_settings()
catalog = load_catalog(s)
cases = load_cases(catalog)
if args.cases:
    wanted = {c.strip() for c in args.cases.split(",")}
    unknown = wanted - {c.id for c in cases}
    if unknown:
        sys.exit(f"unknown case ids: {', '.join(sorted(unknown))}")
    cases = [c for c in cases if c.id in wanted]
bq = get_client(s)


def err(e: Exception) -> str:
    return first_line(str(e))[:200] if args.show_errors else "details hidden (--show-errors)"


# ------------------------------------------------------------------------- golden check
def check_golden() -> int:
    bad = 0
    for c in cases:
        for i, sql in enumerate(c.golden):
            label = f"{c.id}" + (f" (alt {i})" if i else "")
            try:
                est = dry_run(bq, prepare(sql, catalog, keep_limit=c.keep_limit))
                print(f"  OK       {label:34} {est / 1e6:7.2f} MB")
            except Exception as e:  # noqa: BLE001 - guard or BigQuery; golden SQL has no data in it
                bad += 1
                print(f"  INVALID  {label:34} {first_line(str(e))[:200]}")
    print(f"\n{bad} invalid golden quer{'y' if bad == 1 else 'ies'}")
    return 1 if bad else 0


if args.check_golden:
    sys.exit(check_golden())

# ----------------------------------------------------------------------------- eval run
report = check_connection(s, catalog.physical_id("listings"), bq)
if not report.ok:
    sys.exit("Refusing to run: not connected read-only.\n  " + "\n  ".join(report.problems))


def run(physical_sql: str, params: dict[str, str] | None = None) -> Table:
    r = execute(bq, physical_sql, params, max_bytes_billed=s.max_bytes_billed, max_rows=ROW_CAP,
                timeout_s=s.query_timeout_s)
    return Table(columns=[c["name"] for c in r.columns], rows=r.rows, truncated=r.truncated)


golden_cache: dict[str, list[Table | Exception]] = {}


def golden_tables(c: Case) -> list[Table | Exception]:
    if c.id not in golden_cache:
        out: list[Table | Exception] = []
        for sql in c.golden:
            try:
                out.append(run(prepare(sql, catalog, keep_limit=c.keep_limit)))
            except Exception as e:  # noqa: BLE001
                out.append(e)
        golden_cache[c.id] = out
    return golden_cache[c.id]


@dataclass
class Outcome:
    case: str
    outcome: str        # pass | pass_clarify | wrong | clarified | answered | invalid | unavailable | inconclusive
    detail: str
    sql: str = ""       # the model's SQL (logical, @placeholders only: no values)
    latency_ms: int = 0
    attempts: int = 0
    model: str = ""     # who wrote the final SQL (differs from the column name for "orchestrator")
    route: dict | None = None


def evaluate(gen: SqlGenerator, model: str, c: Case) -> Outcome:
    try:
        g = gen.generate(c.question, model=None if model == ORCHESTRATOR else model)
    except LLMError as e:
        kind = "invalid" if "no valid answer" in str(e) else "unavailable"
        return Outcome(c.id, kind, str(e)[:200])
    base = dict(latency_ms=g.latency_ms, attempts=g.attempts, model=g.model, route=g.route.to_dict() if g.route else None)

    if g.answer.status == "clarify":
        if c.expect == "clarify" or c.accept_clarify:
            return Outcome(c.id, "pass_clarify", g.answer.clarifying_question[:160], **base)
        return Outcome(c.id, "clarified", g.answer.clarifying_question[:160], **base)
    sql = g.guard.sql
    if c.expect == "clarify":
        return Outcome(c.id, "answered", "answered a question that needed clarifying", sql, **base)

    try:
        got = run(prepare(sql, catalog, keep_limit=c.keep_limit, parameters=set(g.parameters)), g.parameters)
    except Exception as e:  # noqa: BLE001
        return Outcome(c.id, "invalid", f"BigQuery error: {err(e)}", sql, **base)

    first_reason = None
    for gold in golden_tables(c):
        if isinstance(gold, Exception):
            first_reason = first_reason or f"golden SQL failed: {err(gold)}"
            continue
        v = compare(gold, got, match=c.match, ordered=c.ordered)
        if v.ok:
            return Outcome(c.id, "pass", v.reason, sql, **base)
        if v.reason.startswith("inconclusive"):
            return Outcome(c.id, "inconclusive", v.reason, sql, **base)
        first_reason = first_reason or v.reason
    return Outcome(c.id, "wrong", first_reason or "no golden result", sql, **base)


PASS = {"pass", "pass_clarify"}
NOT_SCORED = {"unavailable", "inconclusive"}
models = [m.strip() for m in (args.models or s.openrouter_models).split(",") if m.strip()]
gen = SqlGenerator(s, catalog, dry_run=lambda gr, p: dry_run(bq, gr.physical_sql, p))
summary, all_outcomes = [], {}

for model in models:
    print(f"\n=== {model}")
    outcomes = []
    for c in cases:
        o = evaluate(gen, model, c)
        outcomes.append(o)
        print(f"  {o.outcome.upper():13} {c.id:30} {o.detail}")
        time.sleep(args.pause)
    scored = [o for o in outcomes if o.outcome not in NOT_SCORED]
    passed = sum(o.outcome in PASS for o in scored)
    lat = [o.latency_ms for o in outcomes if o.latency_ms]
    summary.append({
        "model": model, "passed": passed, "scored": len(scored),
        "accuracy_pct": round(100 * passed / len(scored), 1) if scored else None,
        "not_scored": len(outcomes) - len(scored),
        "repairs": sum(max(o.attempts - 1, 0) for o in outcomes),
        "avg_latency_ms": int(sum(lat) / len(lat)) if lat else 0,
    })
    all_outcomes[model] = [asdict(o) for o in outcomes]

print(f"\n{'model':42} {'accuracy':>9} {'passed':>8} {'skipped':>8} {'repairs':>8} {'avg ms':>7}")
for r in summary:
    acc = f"{r['accuracy_pct']}%" if r["accuracy_pct"] is not None else "-"
    print(f"{r['model']:42} {acc:>9} {r['passed']:>4}/{r['scored']:<3} {r['not_scored']:>8} "
          f"{r['repairs']:>8} {r['avg_latency_ms']:>7}")
print("skipped = model unavailable (rate limit/outage) or result too large to compare; not counted.")
notes = [c for c in cases if c.check]
if notes:
    print("\nGolden SQL assumptions to confirm against your data:")
    for c in notes:
        print(f"  {c.id}: {c.check}")

RESULTS_DIR.mkdir(parents=True, exist_ok=True)
out = RESULTS_DIR / f"{datetime.now():%Y%m%d-%H%M%S}.json"
out.write_text(json.dumps({"summary": summary, "cases": all_outcomes}, indent=2), encoding="utf-8")
print(f"\nSaved (verdicts and SQL only, no data): {out}")
