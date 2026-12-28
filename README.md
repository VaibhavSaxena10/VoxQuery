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
- [x] Voice input: mic button with English (India) / Hindi, using the browser's speech recognition (Chrome, Edge, Safari). The transcript goes into the question box for you to check; nothing is sent until you press Ask. Spoken IDs like "CUS 00123" are redacted too.
- [x] Reuse of approved SQL: a repeated question (matched after redaction, ignoring case, spacing and punctuation) gets the SQL you last approved for it, with no AI call. It still needs approval, is re-checked by the guard and a dry run, and runs on today's data. Results are never cached. A rejection stops the reuse; "Ask the AI instead" always gets fresh SQL. Off switch: `REUSE_APPROVED_SQL=false`.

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
`OPENROUTER_DATA_COLLECTION=deny` routes only to providers that don't store or train on prompts. Free models that passed this were
overloaded (HTTP 429) or took about a minute, so the defaults are low cost paid models, chosen by running `evals/golden.yaml` on 28 Dec 2026:

| Job | Model | Measured |
|---|---|---|
| Sorting, simple questions | `deepseek/deepseek-v4.1-flash-1214` | 7 of 7 answered were right, 1.7 s average (7 more were refused for lack of credit) |
| Hard questions, critic | `anthropic/claude-haiku-5.5` | 13 of 14, 4.6 s average |
| Backups | `z-ai/glm-5.3`, then `recursive/flint-v1.1:free` | 4 of 4 answered; 8 of 8 but slow |

**Timeline** (`app/trace.py`): every AI call and check is saved with its model, time, tokens, cost and outcome. Prompts, values and results are not. Click a step on a request to see it.

**Amounts** (`app/amounts.py`): "डेढ़ करोड़", "saadhe teen lakh" or "1.5 crore" are turned into digits by code, given to the model, and checked against the SQL. A mismatch is a high warning.
**Speed**: `OPENROUTER_PROVIDER_SORT=throughput` (default) asks OpenRouter for the fastest provider of each model.

**Orchestrator** (`app/router.py`): a small model sorts each redacted question. Simple ones go to `OPENROUTER_SMALL_MODELS` first, the rest to `OPENROUTER_MODELS`.
SQL from a small model moves up to the large one if the guard or dry run rejects it, or the critic gives a high warning. If the orchestrator fails, the large model is used.
Set `OPENROUTER_SMALL_MODELS=` (empty) to turn it off, `ROUTER_MODELS` to sort with a different model, and measure it with `python -m scripts.run_evals --models orchestrator`.
Free models come and go: if asking gets slow, check the request's model in History, and re-test with `python -m scripts.ask "..." --model <id> --dry-run`.
Even so, IDs, emails and phone numbers in a question are replaced with `@placeholders` before sending (`app/redact.py`);
their values stay on the server and are bound as BigQuery query parameters.
