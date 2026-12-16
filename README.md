# VoxQuery

Ask questions about a real estate dataset in BigQuery in plain English. An LLM writes the SQL from the **schema only**, a human reviews and approves it, and only then does it run, read-only.

## Status
- [x] Step 1: project skeleton, read-only connection check
- [x] Step 2: catalog (what the LLM is allowed to know) + `/api/schema`
- [x] Step 3: SQL generation via OpenRouter (privacy-strict free models, redaction, self-repair)
- [x] Step 4: SQL guard (SELECT-only, catalog tables and visible columns only, no UDFs/table functions, LIMIT enforced)
- [x] Step 5: execution (read-only, bytes cap, parameters bound not pasted), dry-run repair loop, CLI ask → approve → run
- [x] Step 6: web API, SQLite audit log (SQL only, never results), single-use approval tied to the reviewed SQL, rule + AI critic warnings, local-only request protection
- [x] Step 7: review screen (React + Vite in `frontend/`): ask, review (editable SQL, explanation, assumptions, warnings, cost against the cap, disclosure of what the AI saw), approve with confirmation and a reason for customer data, reject and rewrite, clarify, results with CSV, history, and "What the AI sees". Desktop and phone. Design system in `DESIGN.md`.
- [x] Step 8: evals: 13 held-out questions with golden SQL (`backend/evals/golden.yaml`), an execution-accuracy runner that compares results in memory and prints verdicts only, and an end-to-end privacy test that plants marker values in results, errors and PII and checks none reach the AI

## Setup
```bash
python -m venv .venv
.venv/Scripts/pip install -r backend/requirements.txt      # Windows (use .venv/bin on macOS/Linux)
cp .env.example .env        # then set GCP_PROJECT
gcloud auth application-default login \
  --impersonate-service-account=voxquery-reader@YOUR_PROJECT_ID.iam.gserviceaccount.com
```

Run from `backend/`:

| Command | What it does |
|---|---|
| `python -m scripts.check_connection` | confirms you're connected as the read-only service account |
| `python -m scripts.export_schema` | refreshes `catalog/schema_snapshot.json` from BigQuery metadata (no rows) |
| `python -m scripts.suggest_values > values_review.txt` | distinct category values **for you to curate**; don't share the output |
| `python -m scripts.ask "question" --dry-run` | shows the SQL the AI writes; dry run validates it without reading data |
| `python -m scripts.run_evals --check-golden` | checks every golden query with the guard and a dry run (reads no data) |
| `python -m scripts.run_evals` | accuracy per model on `evals/golden.yaml` (`--models a,b`, `--cases id1,id2`); runs queries read-only, prints and saves verdicts only, never values |
| `python -m scripts.run "question"` | the full flow in the terminal: SQL → checks → **you approve** → results (`--csv`, `--sql-file`) |
| `python -m app` | API + review screen on http://127.0.0.1:8000 (localhost only; serves `frontend/dist` once built) |
| `cd frontend && npm install && npm run build` | build the review screen once (FastAPI then serves it) |
| `cd frontend && npm run dev` | live-reloading screen on http://127.0.0.1:5173 while you change it (needs `python -m app` running too) |
| `python -m pytest` | tests |

Endpoints (state-changing ones need the header `X-VoxQuery: 1`):

| Method | Path | Does |
|---|---|---|
| GET | `/api/health` | read-only connection report |
| GET | `/api/schema`, `/api/schema/prompt` | what the AI is allowed to know |
| POST | `/api/queries` `{question}` | AI writes SQL → guard → dry run → critic; returns it for review (nothing runs) |
| GET | `/api/queries`, `/api/queries/{id}` | history / one request (audit log) |
| POST | `/api/queries/{id}/check` `{sql}` | guard + dry run of edited SQL (nothing runs) |
| POST | `/api/queries/{id}/approve` `{sql, review_hash, confirm_explanation, reason?}` | re-check, run once, return results |
| POST | `/api/queries/{id}/reject` `{reason, regenerate?}` | reject; optionally regenerate using your (redacted) feedback |
| POST | `/api/queries/{id}/clarify` `{answer}` | answer the AI's clarifying question |
| GET | `/api/queries/{id}/results.csv` | CSV of results you just ran (in memory for 30 min) |

## What the LLM sees
Only `backend/catalog/schema_snapshot.json` (column names, types, descriptions) combined with `backend/catalog/semantic_layer.yaml` (descriptions, allowed values, join keys, rules, examples). Columns marked `hidden` are left out of the prompt entirely. Check `/api/schema/prompt` after any change.

## Which LLM, and why
`OPENROUTER_DATA_COLLECTION=deny` routes only to providers that don't store or train on prompts. On the free tier that rules out
Nemotron and (in practice) Gemma, so the defaults are `meta/muse-ember-1.1:free` with `recursive/flint-v1.1:free` as fallback.
Even so, IDs, emails and phone numbers in a question are replaced with `@placeholders` before sending (`app/redact.py`);
their values stay on the server and are bound as BigQuery query parameters.
