# VoxQuery

Ask questions about a real estate dataset in BigQuery in plain English. An LLM writes the SQL from the **schema only**, a human reviews and approves it, and only then does it run, read-only.

## Status
- [x] Step 1: project skeleton, read-only connection check
- [x] Step 2: catalog (what the LLM is allowed to know) + `/api/schema`
- [ ] Step 3: SQL generation via OpenRouter
- [ ] Steps 4–8: SQL guard, dry run / execute, API + audit log, review UI, evals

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
| `python -m app` | API on http://127.0.0.1:8000 (localhost only) |
| `python -m pytest` | tests |

Endpoints: `/api/health`, `/api/schema` (JSON), `/api/schema/prompt` (the exact text the LLM receives).

## What the LLM sees
Only `backend/catalog/schema_snapshot.json` (column names, types, descriptions) combined with `backend/catalog/semantic_layer.yaml` (descriptions, allowed values, join keys, rules, examples). Columns marked `hidden` are left out of the prompt entirely. Check `/api/schema/prompt` after any change.
