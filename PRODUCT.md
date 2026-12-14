# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

React + Vite frontend (user's choice, for a strong UI) in `frontend/`, talking to the existing FastAPI backend (`backend/`, Python) over its JSON API. In development Vite proxies `/api` to FastAPI on 127.0.0.1:8000; for a single-process run FastAPI serves the built files.

## Users

All of these, confirmed:
- **The builder** (primary today): asks questions about the real estate dataset and reviews every query before it runs.
- **Non-technical analysts**: ask questions in plain English; they judge a query by its plain-English explanation, assumptions and warnings, not by reading SQL.
- **SQL-literate reviewers / data team**: read and edit the SQL, then approve or reject it.
- **Demo viewers** (recruiters, interviewers): see the tool as a portfolio project; the human-in-the-loop and privacy design must be legible at a glance.

## Product Purpose

VoxQuery turns a plain-English question about a real estate dataset in BigQuery into SQL, and puts a human between the AI and the data. The AI only ever sees a curated description of the data (schema, rules, examples), never rows or results. A person reviews the SQL, its explanation and any warnings, then approves (it runs read-only) or rejects (optionally sending feedback so the AI tries again). Success: correct answers, fast, with the reviewer confident about what is about to run and nothing reaching the AI that shouldn't.

## Positioning

Most text-to-SQL tools run what the model writes. VoxQuery's mechanism is review-before-run with privacy by construction: metadata-only prompts, identifiers redacted to `@placeholders`, a deterministic SQL guard, a read-only service account, a single-use approval tied to a fingerprint of the exact SQL reviewed, and an audit log that never stores results.

## Operating Context

- Flow per request: ask → AI writes SQL → guard → BigQuery dry run (cost estimate) → rule + AI critic warnings → human review → approve (with confirmation, plus a reason for sensitive tables) or reject/regenerate → results table and CSV.
- Requests can also end in a clarifying question from the AI, or a generation failure (free models get rate-limited).
- Generation takes roughly 4–10 s on the main model; up to a minute or more on fallback.
- Desktop and phone. Desktop is where SQL is edited and wide result tables are read; phone must still allow asking, reviewing and approving.
- Runs on localhost only (no login yet); approver identity comes from server config.

## Capabilities and Constraints

- API: `POST /api/queries`, `GET /api/queries[/{id}]`, `POST /api/queries/{id}/check|approve|reject|clarify`, `GET /api/queries/{id}/results.csv`, `GET /api/health`, `GET /api/schema[/prompt]`. Every state-changing request must send the header `X-VoxQuery: 1`.
- Request statuses: `pending_review`, `needs_clarification`, `generation_failed`, `rejected`, `executing`, `executed`, `failed`.
- Warnings have a source (`rule` or `critic`) and severity (`high`, `medium`, `low`); they are advisory and never block.
- Sensitive tables (customer data): `customers`, `site_visits`, `agent_conversation_logs`, `support_tickets`, `customer_documents`.
- Results: at most 500 rows; CSV available for 30 minutes after running; results are never stored.
- Dataset: 11 tables (listings, localities, builders, nearby amenities, visit slots, site visits, customers, agent conversation logs, support tickets, customer documents, property transactions) across 6 Indian cities; money in INR (lakh / crore).
- Undecided: login and roles (phase 2), voice input (phase 2, mic button may be stubbed), charts (phase 2).

## Brand Commitments

Name: **VoxQuery** ("vox" = voice; voice input is planned). No logo or other brand assets exist yet.

## Evidence on Hand

No real users, testimonials or metrics exist. Do not fabricate usage numbers, accuracy figures or customers. Any example questions shown in the UI must come from the dataset's real domain (listings, rents, site visits, agent logs).

## Product Principles

1. Nothing runs without a person seeing it first: the approval moment must be deliberate and unmistakable.
2. Explain before showing code: plain-English explanation, assumptions and warnings lead; SQL is there for those who read it.
3. Show what the AI saw and what will run: redacted question, sensitive tables, cost, and any guard changes are visible, not buried.
4. Honest about uncertainty: warnings, clarifications and failures are first-class states, never hidden or softened.
5. Privacy is the product: never display or send more data than the step needs.

## Accessibility & Inclusion

Must work on phone and desktop. No specific standard was set; aim for WCAG 2.2 AA (keyboard operable approval flow, visible focus, sufficient contrast, status not conveyed by color alone).
