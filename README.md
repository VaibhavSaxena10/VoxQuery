<div align="center">

# 🎙️ VoxQuery

**Ask a real estate database questions in plain English or Hindi, typed or spoken.
An AI writes the SQL. A human approves it. The AI never sees your data.**

![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React_18-20232A?logo=react&logoColor=61DAFB)
![Vite](https://img.shields.io/badge/Vite-646CFF?logo=vite&logoColor=white)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?logo=typescript&logoColor=white)
![BigQuery](https://img.shields.io/badge/Google_BigQuery-4285F4?logo=googlecloud&logoColor=white)
![OpenRouter](https://img.shields.io/badge/LLMs_via-OpenRouter-6566F1)
![Tests](https://img.shields.io/badge/tests-280_passing-2ea44f)

<img src="docs/images/ask.png" alt="VoxQuery ask screen: a question box with Speak, English / Hindi toggle and example questions, beside an isometric city of listings" width="900">

</div>

---

## Contents
- [Why VoxQuery](#why-voxquery)
- [How it works](#how-it-works)
- [Screenshots](#screenshots)
- [Privacy by construction](#privacy-by-construction)
- [Features](#features)
- [Models and accuracy](#models-and-accuracy)
- [Architecture](#architecture)
- [Sign-in and visitor limits](#sign-in-and-visitor-limits)
- [Getting started](#getting-started)
- [Run in Docker](#run-in-docker)
- [Commands](#commands)
- [API](#api)
- [Testing and evals](#testing-and-evals)
- [Project structure](#project-structure)
- [Roadmap](#roadmap)

---

## Why VoxQuery

Most text-to-SQL tools run whatever the model writes, and many send your rows back to the model to "explain" them. That's a problem when the data is about real customers.

VoxQuery puts a **human between the AI and the data**, and gives the AI only a **description** of the data:

| | Typical text-to-SQL | **VoxQuery** |
|---|---|---|
| What the AI sees | schema, often sample rows and results | **catalog only**: table and column descriptions, rules, examples |
| IDs, emails, phones in the question | sent to the AI | **replaced with `@placeholders`** and bound as query parameters |
| Who decides what runs | the model | **a person**, who approves the exact SQL they reviewed |
| Database access | often read-write | **read-only service account**, bytes cap, row limit |
| Results | often logged or cached | **shown once, never stored**, never sent to the AI |

---

## How it works

```mermaid
flowchart LR
    U(["🧑 You<br/>type or speak"]) --> R["🔒 Redact<br/>IDs · emails · phones<br/>→ #64;placeholders"]
    R --> C{"♻️ Asked and<br/>approved before?"}
    C -- yes --> G
    C -- no --> O["🧭 Orchestrator<br/>simple or hard?"]
    O --> L["🤖 LLM writes SQL<br/>from the catalog only"]
    L --> G["🛡️ SQL guard<br/>SELECT only · allowlist · LIMIT"]
    G --> D["🔍 BigQuery dry run<br/>validates · estimates cost<br/>reads no data"]
    D -- "error (values blanked)" --> L
    D --> K["🧐 Rule checks +<br/>AI critic warnings"]
    K --> H{"👤 Human review"}
    H -- "reject + feedback" --> L
    H -- approve --> E["▶️ Run read-only<br/>bytes cap · params bound"]
    E --> V(["📊 Results to you only<br/>table + CSV"])

    style H fill:#f5c518,stroke:#333,color:#111
    style V fill:#1f6f4a,stroke:#333,color:#fff
    style L fill:#2b2b6b,stroke:#333,color:#fff
```

**One request, step by step**

```mermaid
sequenceDiagram
    autonumber
    actor You
    participant UI as Review screen
    participant API as FastAPI backend
    participant AI as LLM (OpenRouter)
    participant BQ as BigQuery (read-only)

    You->>UI: "3 BHK flats for sale in Pune under 1.5 crore"
    UI->>API: POST /api/queries
    API->>API: redact PII, parse "1.5 crore" → 15000000
    API->>AI: catalog + redacted question (no rows, ever)
    AI-->>API: SQL + explanation + assumptions
    API->>API: SQL guard
    API->>BQ: dry run (no data read)
    BQ-->>API: valid, ~0.3 MB
    API->>AI: critic reviews the SQL (still no data)
    API-->>UI: SQL, explanation, warnings, cost
    You->>UI: read it, tick "the explanation matches my question", Approve
    UI->>API: POST /approve {sql, review_hash}
    API->>BQ: run once, read-only, parameters bound
    BQ-->>API: rows
    API-->>UI: rows (to you only, not stored, not sent to the AI)
```

**Every request ends in one of these states**

```mermaid
stateDiagram-v2
    [*] --> pending_review: SQL written and checked
    [*] --> needs_clarification: question is ambiguous
    [*] --> generation_failed: models unavailable
    needs_clarification --> pending_review: you answer
    pending_review --> rejected: you reject
    rejected --> pending_review: regenerate with feedback
    pending_review --> executing: you approve (once)
    executing --> executed: results shown
    executing --> failed: BigQuery error (never sent to the AI)
    executed --> [*]
    failed --> [*]
```

---

## Screenshots

<table>
<tr>
<td width="60%"><b>Review and audit trail.</b> Each step is timed: asked → SQL written → checks passed → approved → ran read-only. The explanation, your reason and the exact SQL that ran are kept. Results aren't.<br><br><img src="docs/images/review.png" alt="Request VQ-0001 showing a five-step timeline, row count, bytes billed, a plain-English explanation and the SQL that ran"></td>
<td width="40%"><b>Phone.</b> Ask, review and approve on a phone too.<br><br><img src="docs/images/phone.png" alt="The same request on a phone-sized screen" width="300"></td>
</tr>
<tr>
<td colspan="2"><b>What the AI sees.</b> The complete description sent to the model: 11 tables, the rules, and nothing else. Sensitive tables are marked 🔒 and hidden columns are left out entirely.<br><br><img src="docs/images/what-the-ai-sees.png" alt="Catalog page listing 11 tables with column names, types and meanings; customer tables marked with a lock"></td>
</tr>
<tr>
<td colspan="2"><b>History.</b> Every question, which tables it touched, estimated and billed bytes, and what you decided. English and Hindi side by side.<br><br><img src="docs/images/history.png" alt="History table with seven requests, statuses, tables, customer data badges, scanned and billed MB"></td>
</tr>
</table>

---

## Privacy by construction

```mermaid
flowchart TB
    subgraph LOCAL["🖥️ Your machine: trusted"]
        direction TB
        Q["Your question"] --> RED["Redactor"]
        RED -->|"values kept here"| VAL[("#64;cust_id = CUS…<br/>#64;email = …")]
        UI["Review screen"]
        DB[("Audit log: SQLite or Firestore<br/>SQL + metadata only<br/>no results")]
    end

    subgraph CLOUD_AI["☁️ LLM provider: untrusted"]
        LLM["Model<br/>data_collection = deny"]
    end

    subgraph GCP["☁️ Google BigQuery"]
        SA["voxquery-reader<br/>read-only service account<br/>no key file"]
        DATA[("Real estate dataset")]
    end

    RED -->|"catalog + redacted question"| LLM
    LLM -->|"SQL with #64;placeholders"| UI
    UI -->|"approved SQL + bound values"| SA
    SA --> DATA
    DATA -->|"rows"| UI
    UI -.->|"❌ never"| LLM

    style CLOUD_AI fill:#3a1f1f,stroke:#c44,color:#fff
    style LOCAL fill:#1f3a2a,stroke:#4c8,color:#fff
    style GCP fill:#1f2a3a,stroke:#48c,color:#fff
```

| Risk | What stops it |
|---|---|
| The AI sees rows or results | The prompt builder only accepts the catalog, the redacted question, earlier SQL, a cleaned error and your feedback. An end-to-end test plants marker values in results, errors and PII, and fails if any reach the AI. |
| Personal details typed into the question | `redact.py` swaps IDs (including spoken ones like "CUS 00123"), emails and phone numbers for `@placeholders`. The values stay on the server and are bound as BigQuery parameters, never pasted into the SQL. |
| Error messages quote data | Dry-run errors have quoted text blanked before going back to the AI. Execution errors never go to the AI. |
| The AI writes something dangerous | A `sqlglot` guard allows a single SELECT only. Tables and columns must be in the catalog. No `INFORMATION_SCHEMA`, wildcard tables, UDFs, scripting, `EXTERNAL_QUERY` or `EXPORT DATA`. A LIMIT is always enforced. |
| A query scans too much | `maximum_bytes_billed` of 200 MB: BigQuery refuses a bigger query before it runs. |
| SQL changes after you reviewed it | Approval is single-use and tied to a SHA-256 of the exact SQL you saw. Edited SQL is re-checked first. |
| Customer data gets approved without thought | Sensitive tables are flagged. Approving needs a ticked "explanation matches my question" and a stated reason. |
| Credentials leak | No key files at all: the app impersonates a read-only service account through Application Default Credentials and checks at start-up that it has no write permissions. The OpenRouter key lives only in `.env`, which is git-ignored, and never reaches the browser. |
| Someone else uses your server | Online, everyone signs in with Google, and visitors get a few questions a day. On your laptop it binds to 127.0.0.1 only. Host and Origin headers are checked, and every change needs an `X-VoxQuery: 1` header. |
| Prompts are stored by the provider | `OPENROUTER_DATA_COLLECTION=deny` routes only to providers that don't store or train on prompts. |

---

## Features

| | Feature | How |
|---|---|---|
| 🗣️ | **Voice input** in English (India) and Hindi | Browser speech recognition (Chrome, Edge, Safari). The transcript lands in the box for you to check; nothing is sent until you press Ask. |
| 🇮🇳 | **Hindi and Hinglish** questions and Indian amounts | `amounts.py` turns "डेढ़ करोड़", "saadhe teen lakh" or "1.5 crore" into digits in code, then checks the SQL uses them. A mismatch is a high warning. |
| 🧭 | **Orchestrator** | A small, fast model sorts each question. Simple questions go to a cheap model, hard ones to a stronger one. SQL is escalated if the guard, dry run or critic objects. |
| 🔁 | **Self-repair** | Dry-run errors, with values blanked, go back to the model for up to 2 fixes. |
| 🧐 | **Rule checks and an AI critic** | They flag join fan-out, mixed sale and rent prices, NULL-sensitive averages, unasked filters and more, by severity. |
| ❓ | **Clarifying questions** | For ambiguous questions ("cheap flats near metro") the AI asks instead of guessing. |
| ✏️ | **Edit, reject, regenerate** | Edit the SQL and re-check it, or reject with feedback and the AI tries again (your feedback is redacted too). |
| ♻️ | **Reuse of approved SQL** | A repeated question gets the SQL you approved last time with no AI call, still re-checked and still needing approval. Results are never cached. "Ask the AI instead" gets fresh SQL. |
| ⏱️ | **Timeline** | Every AI call and check is recorded with model, time, tokens, cost and outcome, but never prompts, values or results. |
| 📊 | **Results and CSV** | Shown once after the run. The CSV stays in memory for 30 minutes and is never written to disk. |
| 📱 | **Desktop and phone** | One responsive React app, served by FastAPI. |

---

## Models and accuracy

All models are called through [OpenRouter](https://openrouter.ai) with `data_collection=deny`. Measured on the golden set (`backend/evals/golden.yaml`) on 28 Dec 2026:

| Job | Model | Result |
|---|---|---|
| Hard questions, critic | `anthropic/claude-haiku-5.5` | **13 of 14 correct**, 4.6 s average |
| Simple questions | `deepseek/deepseek-v4.1-flash-1214` | 7 of 7 answered correctly, 1.7 s average |
| Fallbacks | `z-ai/glm-5.3`, then `recursive/flint-v1.1:free` | 4 of 4; 8 of 8 but slow |

"Correct" means **execution accuracy**: the AI's SQL and the golden SQL are both run, and their results are compared in memory. Column names, column order and row order (unless it matters) are ignored, and numbers are compared at sensible precision. The runner prints verdicts only, never values.

> Models are set in `.env` (`OPENROUTER_MODELS`, `OPENROUTER_SMALL_MODELS`). Free models come and go, so re-run `python -m scripts.run_evals` whenever you change one.

---

## Architecture

```mermaid
flowchart LR
    subgraph FE["frontend/ · React + Vite + TS"]
        APP["App.tsx<br/>routes #/ #/q/:id<br/>#/history #/schema"]
        RV["RequestView · SqlPane<br/>StepDetail · ResultsTable"]
        VO["voice.ts<br/>Web Speech API"]
    end

    subgraph BE["backend/app · FastAPI"]
        MAIN["main.py<br/>routes · local-only checks"]
        SVC["service.py<br/>workflow"]
        RED["redact.py"]
        AMT["amounts.py"]
        REU["reuse.py"]
        RT["router.py"]
        LLM["llm.py · prompts.py<br/>openrouter.py"]
        CR["critic.py"]
        GU["sql_guard.py"]
        BQ["bq.py"]
        CAT["catalog.py"]
        ST["store.py<br/>SQLite audit"]
        TR["trace.py"]
    end

    FE <-->|"JSON · X-VoxQuery: 1"| MAIN
    MAIN --> SVC
    SVC --> RED & AMT & REU & RT & LLM & CR & GU & BQ & ST & TR
    LLM --> CAT
    GU --> CAT
    LLM <--> OR(("OpenRouter"))
    BQ <--> GBQ(("BigQuery"))
```

| Layer | Tech |
|---|---|
| Frontend | React 18, Vite 5, TypeScript, lucide-react, Web Speech API |
| Backend | Python, FastAPI, uvicorn, pydantic-settings |
| SQL safety | `sqlglot` (BigQuery dialect) |
| LLM | `openai` SDK pointed at OpenRouter |
| Data | Google BigQuery, read-only service account through ADC impersonation |
| Storage | Audit log (SQL and metadata only): SQLite on your laptop, Firestore on Cloud Run (`STORE_BACKEND`) |
| Tests | pytest: 280 tests, including an end-to-end privacy test |

---

## Sign-in and visitor limits

The live demo is protected so it can sit on a resume without inviting spam or running up API bills.

```mermaid
flowchart LR
    V(["Visitor opens the link"]) --> L["/login<br/>public page, no app code"]
    L -->|"Sign in with Google"| G["Google ID token"]
    G --> S["Server checks the token<br/>signature · client ID · expiry · verified email"]
    S --> C["HttpOnly, Secure session cookie<br/>signed, 8 hours"]
    C --> R{"Email in OWNER_EMAILS?"}
    R -- yes --> O["Owner<br/>everything, sees all requests"]
    R -- no --> VI["Visitor<br/>5 questions a day, 30 for all visitors<br/>sees only their own requests"]
```

| | Owner (you) | Visitor (anyone with a Google account) |
|---|---|---|
| Ask, review, approve, run, CSV | ✅ | ✅ (the dataset is demo data) |
| AI questions per day | 200 (a safety ceiling) | **5**, and **30** across all visitors together |
| History | everyone's, kept | only their own, deleted after 30 days |

- **What counts:** asking, regenerating after a rejection, and answering a clarifying question all count, because they call the AI. Reused approved SQL is free, and so are rejecting, editing and checking SQL.
- **App code is locked:** before signing in, a browser gets only the small login page. The app's code returns `401`, so nobody can download it without signing in. There are no source maps, and the API docs pages (`/docs`, `/openapi.json`) are turned off.
- **Headers:** a strict Content-Security-Policy (only our own scripts and Google's sign-in), no framing, HSTS and `nosniff`.
- **On your laptop:** `AUTH_MODE=local` (the default) needs no sign-in, and refuses to run on anything but 127.0.0.1.

<details>
<summary><b>Turn on sign-in</b></summary>

1. Google Cloud console → **APIs & Services → OAuth consent screen**: set it up as *External*, then publish it.
2. **Credentials → Create credentials → OAuth client ID → Web application.** Under *Authorized JavaScript origins*, add `http://localhost:8000`, `http://localhost`, and later your deployed URL. No client secret is needed.
3. In `.env` (or as environment variables in production):
   ```bash
   AUTH_MODE=google
   GOOGLE_CLIENT_ID=1234-abc.apps.googleusercontent.com
   OWNER_EMAILS=you@gmail.com
   SESSION_SECRET=<python -c "import secrets; print(secrets.token_urlsafe(48))">
   ALLOWED_HOSTS=localhost          # plus your deployed host name
   ```
4. Run `python -m app` and open http://localhost:8000. Use `localhost`, not `127.0.0.1`, because Google only accepts origins you registered.

</details>

---

## Getting started

### Prerequisites
- Python 3.11+ and Node 18+
- [Google Cloud CLI](https://cloud.google.com/sdk/docs/install), and a BigQuery dataset you can read
- An [OpenRouter](https://openrouter.ai) API key

### 1. Create the read-only service account (once)
```bash
gcloud iam service-accounts create voxquery-reader --project YOUR_PROJECT_ID
# run jobs, nothing else
gcloud projects add-iam-policy-binding YOUR_PROJECT_ID \
  --member=serviceAccount:voxquery-reader@YOUR_PROJECT_ID.iam.gserviceaccount.com --role=roles/bigquery.jobUser
# let your own account act as it (no key file is ever created)
gcloud iam service-accounts add-iam-policy-binding voxquery-reader@YOUR_PROJECT_ID.iam.gserviceaccount.com \
  --member=user:YOU@EXAMPLE.COM --role=roles/iam.serviceAccountTokenCreator
```
Then let it read the dataset only: in the BigQuery console, open the `VoxQuery` dataset → **Share** → add the service account as **BigQuery Data Viewer**. Don't give it any write role. `check_connection` fails if it can write.

### 2. Install
```bash
git clone https://github.com/VaibhavSaxena10/VoxQuery.git && cd VoxQuery
python -m venv .venv
.venv/Scripts/pip install -r backend/requirements-dev.txt   # app + test tools; macOS/Linux: .venv/bin/pip
cd frontend && npm install && npm run build && cd ..
```

### 3. Configure
```bash
cp .env.example .env     # set GCP_PROJECT and OPENROUTER_API_KEY
gcloud auth application-default login \
  --impersonate-service-account=voxquery-reader@YOUR_PROJECT_ID.iam.gserviceaccount.com
```

### 4. Run
```bash
cd backend
../.venv/Scripts/python -m scripts.check_connection   # confirms you're read-only
../.venv/Scripts/python -m app                        # http://127.0.0.1:8000
```

> **Windows:** if you see `ModuleNotFoundError: No module named 'fastapi'`, you're using the system Python. Use `..\.venv\Scripts\python`, or activate the venv first.

---

## Run in Docker

One image holds the backend and the built screen. Secrets and credentials are never baked in: `.dockerignore` keeps `.env` and every credentials file out, and you pass them when the container starts. Inside a container the app always uses Sign in with Google.

```powershell
docker build -t voxquery .
docker run --rm -p 8000:8080 --env-file .env `
  -v "$env:APPDATA\gcloud:/home/app/.config/gcloud:ro" `
  voxquery
```

Then open http://localhost:8000 (`localhost`, which is registered with Google).

| | |
|---|---|
| Image | Node 20 builds the React screen, then Python 3.12-slim runs it as a normal user (not root) |
| Google access | your gcloud sign-in folder is mounted **read-only**, so the container impersonates `voxquery-reader` just like your laptop does. On Cloud Run the service runs as that account, with no files at all. |
| History | `/app/data/voxquery.db` in the container: add `-v voxquery-data:/app/data` to keep it between runs, or set `STORE_BACKEND=firestore` |
| Health | `docker ps` shows *healthy* once the app answers |

On macOS/Linux, mount `~/.config/gcloud` instead of `%APPDATA%\gcloud`.

---

## Commands

Run from `backend/`:

| Command | What it does |
|---|---|
| `python -m app` | API and review screen on http://127.0.0.1:8000 (localhost only) |
| `python -m scripts.check_connection` | confirms you're connected as the read-only service account |
| `python -m scripts.export_schema` | refreshes `catalog/schema_snapshot.json` from BigQuery metadata (no rows) |
| `python -m scripts.suggest_values > values_review.txt` | distinct category values **for you to curate**; don't share the output |
| `python -m scripts.ask "question" --dry-run` | shows the SQL the AI writes; the dry run validates it without reading data |
| `python -m scripts.run "question"` | the full flow in the terminal: SQL → checks → **you approve** → results (`--csv`, `--sql-file`) |
| `python -m scripts.run_evals --check-golden` | checks every golden query with the guard and a dry run (reads no data) |
| `python -m scripts.run_evals` | accuracy per model (`--models a,b` or `orchestrator`, `--cases id1,id2`); verdicts only |
| `python -m scripts.copy_history` | copies your history to Firestore for the deployed app (`--yes` to write, `--owner you@gmail.com`); approved SQL becomes free answers online |
| `python -m pytest` | the test suite |
| `cd frontend && npm run dev` | live-reloading UI on http://127.0.0.1:5173 (needs `python -m app` running too) |

<details>
<summary><b>Settings</b> (in <code>.env</code>, see <code>.env.example</code>)</summary>

| Variable | Default | Meaning |
|---|---|---|
| `GCP_PROJECT` | (required) | your Google Cloud project |
| `BQ_DATASET` / `BQ_LOCATION` | `VoxQuery` / `US` | the dataset |
| `OPENROUTER_API_KEY` | (required) | never commit it |
| `OPENROUTER_MODELS` | Haiku 5.5, GLM-5.3, Flint | hard questions and critic, tried in order |
| `OPENROUTER_SMALL_MODELS` | DeepSeek V4.1 Flash | simple questions; empty turns the orchestrator off |
| `OPENROUTER_DATA_COLLECTION` | `deny` | only providers that don't store prompts |
| `CRITIC_ENABLED` | `true` | second AI check of the SQL |
| `REUSE_APPROVED_SQL` | `true` | reuse approved SQL for repeated questions |
| `MAX_BYTES_BILLED` | 200 MB | BigQuery refuses anything bigger |
| `MAX_ROWS` / `DEFAULT_LIMIT` | 500 / 100 | row limits |

</details>

---

## API

With `AUTH_MODE=google`, everything except the first three routes needs you to be signed in. Every state-changing request needs the header `X-VoxQuery: 1`.

| Method | Path | Does |
|---|---|---|
| GET | `/api/auth/config` | sign-in mode and Google client ID (public) |
| POST | `/api/auth/login` `{credential}` | swap a Google ID token for a session cookie (public) |
| POST | `/api/auth/logout` | sign out |
| GET | `/api/auth/me` | who you are and your questions left today |
| GET | `/api/health` | read-only connection report |
| GET | `/api/schema`, `/api/schema/prompt` | what the AI is allowed to know (the exact prompt text) |
| GET | `/api/limits` | bytes cap, row limits, CSV lifetime |
| POST | `/api/try` `{text}` | runs the real guard or redactor on any text; no AI, no BigQuery |
| POST | `/api/queries` `{question, fresh?}` | AI writes SQL → guard → dry run → critic; returned for review, nothing runs |
| GET | `/api/queries`, `/api/queries/{id}` | history, or one request |
| POST | `/api/queries/{id}/check` `{sql}` | guard and dry run of edited SQL |
| POST | `/api/queries/{id}/approve` `{sql, review_hash, confirm_explanation, reason?}` | re-check, run once, return results |
| POST | `/api/queries/{id}/reject` `{reason, regenerate?}` | reject; optionally regenerate with your redacted feedback |
| POST | `/api/queries/{id}/clarify` `{answer}` | answer the AI's clarifying question |
| GET | `/api/queries/{id}/results.csv` | CSV of results you just ran (in memory for 30 minutes) |

---

## Testing and evals

```mermaid
flowchart LR
    GY["golden.yaml<br/>14 questions + golden SQL<br/>+ accepted alternatives"] --> RUN["run_evals.py"]
    RUN -->|"question"| AI["Model under test"]
    AI -->|"SQL"| RUN
    RUN -->|"both queries, read-only"| BQ[("BigQuery")]
    BQ -->|"rows stay in memory"| CMP["compare()<br/>ignores names, order<br/>numeric tolerance"]
    CMP --> OUT["PASS / WRONG / CLARIFIED / INVALID<br/>accuracy · latency · repairs<br/>no values printed"]
```

- **280 pytest tests**, covering: sign-in (forged and expired sessions, privacy between users, daily limits, locked app files), the SQL guard and its bypass attempts, redaction (including spoken IDs and Hindi), amounts, catalog and table-name mapping, the approval workflow and its single-use hash, reuse, the router, trace, the API's local-only checks, and the eval comparator.
- **End-to-end privacy test** (`tests/test_privacy_e2e.py`): plants marker values in query results, dry-run errors, execution errors and PII, drives a full ask → repair → approve → reject → regenerate → clarify → CSV journey, and asserts no marker ever appears in what the LLM or critic received, or in the audit log. It was mutation-tested: switching off redaction or error cleaning makes it fail.
- **Execution-accuracy evals**: see [Models and accuracy](#models-and-accuracy).

---

## Project structure

```
VoxQuery/
├── backend/
│   ├── app/                 FastAPI app
│   │   ├── main.py          routes, sign-in checks, security headers
│   │   ├── auth.py          Sign in with Google, sessions, daily limits
│   │   ├── login/           the public sign-in page (no app code)
│   │   ├── service.py       ask → guard → dry run → critic → review → run
│   │   ├── catalog.py       builds what the AI is allowed to know
│   │   ├── llm.py           prompts, model fallback, repair loop
│   │   ├── router.py        orchestrator: simple vs hard questions
│   │   ├── critic.py        AI review of the SQL
│   │   ├── sql_guard.py     sqlglot allowlist guard
│   │   ├── redact.py        PII → @placeholders
│   │   ├── amounts.py       lakh / crore / डेढ़ करोड़ → digits
│   │   ├── reuse.py         reuse of approved SQL
│   │   ├── bq.py            dry run and read-only execution
│   │   ├── store.py         SQLite audit log (no results)
│   │   ├── trace.py         per-step timeline
│   │   └── evals.py         result comparator
│   ├── catalog/             schema_snapshot.json + semantic_layer.yaml (the AI's whole view)
│   ├── evals/golden.yaml    golden questions and SQL
│   ├── scripts/             CLI: check_connection, ask, run, run_evals, …
│   └── tests/               280 tests
├── frontend/src/            React review screen and voice input
├── docs/images/             screenshots for this README
├── PRODUCT.md · DESIGN.md   product brief and design system
└── .env.example             settings template (copy to .env)
```

---

## Roadmap

- [x] Read-only connection, catalog, SQL generation, guard, dry-run repair
- [x] Human review screen, audit log, single-use approval, rule and AI critic
- [x] Execution-accuracy evals and an end-to-end privacy test
- [x] Voice input (English and Hindi), Hindi and Hinglish amounts
- [x] Reuse of approved SQL, orchestrator, per-step timeline
- [x] Sign in with Google: owner and visitor roles, daily limits, app code only after sign-in
- [ ] Larger benchmark (60–100 questions) and a model leaderboard, with an ablation of few-shot, repair and critic
- [ ] Conversational follow-ups ("now only the 2 BHK ones")
- [ ] Auto-charts computed locally (the AI picks a chart from column names only)
- [ ] Docker, GitHub Actions CI with evals, and deployment on Cloud Run with Secret Manager
- [ ] BigQuery column-level security and authorized views for customer tables

---

<div align="center">
Built by <a href="https://github.com/VaibhavSaxena10">Vaibhav Saxena</a> · human-in-the-loop text-to-SQL without exposing data
</div>
