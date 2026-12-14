"""Run the held-out questions through each model and compare: valid SQL, clarifications, speed.

    python -m scripts.compare_models
    python -m scripts.compare_models --models google/gemma-4-31b-it:free,nvidia/nemotron-3.5-lightning:free

Validity is checked with a BigQuery dry run (reads no data). Accuracy needs correct answers: step 8.
"""
import argparse
import sys
import time
from pathlib import Path

import yaml

from app.bq import dry_run, get_client
from app.catalog import load_catalog
from app.config import get_settings
from app.llm import LLMError, SqlGenerator

sys.stdout.reconfigure(line_buffering=True)  # show progress live, even when redirected to a file

ap = argparse.ArgumentParser()
ap.add_argument("--models", help="comma-separated; default: OPENROUTER_MODELS")
ap.add_argument("--pause", type=float, default=4.0, help="seconds between calls (free-tier rate limits)")
args = ap.parse_args()

s = get_settings()
catalog = load_catalog(s)
gen = SqlGenerator(s, catalog)
bq = get_client(s)
questions = yaml.safe_load(Path(__file__).resolve().parents[1].joinpath("evals/questions.yaml").read_text())["questions"]
models = [m.strip() for m in (args.models or s.openrouter_models).split(",") if m.strip()]

summary = []
for model in models:
    print(f"\n=== {model}")
    valid = clarify = invalid = failed = repairs = 0
    times = []
    for q in questions:
        try:
            g = gen.generate(q, model=model)
        except LLMError as e:
            failed += 1
            print(f"  FAIL     {q}\n           {str(e)[:160]}")
            time.sleep(args.pause)
            continue
        times.append(g.latency_ms)
        repairs += g.attempts - 1
        if g.answer.status == "clarify":
            clarify += 1
            print(f"  CLARIFY  {q}\n           -> {g.answer.clarifying_question}")
        else:
            try:
                dry_run(bq, g.guard.physical_sql, g.parameters)
                valid += 1
                print(f"  OK       {q}  ({g.latency_ms} ms)")
            except Exception as e:  # noqa: BLE001
                invalid += 1
                print(f"  INVALID  {q}\n           {str(e).splitlines()[0][:160]}")
        time.sleep(args.pause)
    avg = int(sum(times) / len(times)) if times else 0
    summary.append((model, valid, clarify, invalid, failed, repairs, avg))

print(f"\n{'model':45} {'valid':>5} {'clarify':>7} {'invalid':>7} {'failed':>6} {'repairs':>7} {'avg ms':>7}")
for m, v, c, i, f, r, a in summary:
    print(f"{m:45} {v:>5} {c:>7} {i:>7} {f:>6} {r:>7} {a:>7}")
print(f"({len(questions)} questions; 'cheap flats near metro' and the customer-ID one are fine as clarify)")
