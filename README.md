# VoxQuery

Ask questions about a real estate dataset in BigQuery in plain English. An LLM writes the SQL from the **schema only**, a human reviews and approves it, and only then does it run, read-only.

## Status
- [x] Step 1: project skeleton, read-only connection check
- [x] Step 2: catalog (what the LLM is allowed to know) + `/api/schema`
- [x] Step 3: SQL generation via OpenRouter (privacy-strict free models, redaction, self-repair)
- [x] Step 4: SQL guard (SELECT-only, catalog tables and visible columns only, no UDFs/table functions, LIMIT enforced)
- [x] Step 5: execution (read-only, bytes cap, parameters bound not pasted), dry-run repair loop, CLI ask → approve → run
- [ ] Step 6: API + audit log, plus an AI critic that adds warnings (never approves)
- [ ] Steps 7–8: review UI, evals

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
| `python -m scripts.compare_models` | runs `evals/questions.yaml` through each model: valid / clarify / invalid / speed |
| `python -m scripts.run "question"` | the full flow in the terminal: SQL → checks → **you approve** → results (`--csv`, `--sql-file`) |
| `python -m app` | API on http://127.0.0.1:8000 (localhost only) |
| `python -m pytest` | tests |

Endpoints: `/api/health`, `/api/schema` (JSON), `/api/schema/prompt` (the exact text the LLM receives).

## What the LLM sees
Only `backend/catalog/schema_snapshot.json` (column names, types, descriptions) combined with `backend/catalog/semantic_layer.yaml` (descriptions, allowed values, join keys, rules, examples). Columns marked `hidden` are left out of the prompt entirely. Check `/api/schema/prompt` after any change.

## Which LLM, and why
`OPENROUTER_DATA_COLLECTION=deny` routes only to providers that don't store or train on prompts. On the free tier that rules out
Nemotron and (in practice) Gemma, so the defaults are `meta/muse-ember-1.1:free` with `recursive/flint-v1.1:free` as fallback.
Even so, IDs, emails and phone numbers in a question are replaced with `@placeholders` before sending (`app/redact.py`);
their values stay on the server and are bound as BigQuery query parameters.
