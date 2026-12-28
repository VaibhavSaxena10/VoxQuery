"""Prompt text for the SQL writer.

build_messages() is the ONLY way a prompt is assembled. It accepts the catalog, the redacted question
and (later) reviewer feedback / previous SQL. It has no parameter through which rows or results could
be passed, which is how "the LLM never sees data" is enforced in code.
"""
from __future__ import annotations

from .amounts import prompt_note
from .catalog import Catalog
from .redact import RedactedText

SYSTEM_INTRO = """You are the SQL writer for VoxQuery. You turn a user's question about a real estate \
database into ONE BigQuery Standard SQL query.
You never see the data: you only know the schema below. A human reviews your SQL before it runs, \
so be explicit about every filter and assumption."""

PLACEHOLDER_RULES = """PLACEHOLDERS:
Words like @id_1, @email_1, @phone_1 in the question stand for values the user gave that are hidden from you.
Use them exactly as written, as BigQuery query parameters, e.g. WHERE customer_id = @id_1.
Never quote them, never invent a value for them, never use a placeholder that is not in the question."""

OUTPUT_FORMAT = """OUTPUT:
Reply with ONE JSON object and nothing else (no markdown, no code fences).
When you can answer:
{"status": "ok",
 "sql": "<one SELECT statement>",
 "explanation": "<1-3 plain-English sentences for a non-technical reviewer: what each row is and every filter applied>",
 "assumptions": ["<each interpretation you made, e.g. 'under 1.5 crore' = price <= 15000000>"],
 "tables_used": ["<logical table names>"]}
When the question is ambiguous or cannot be answered from these tables:
{"status": "clarify",
 "clarifying_question": "<one short question to the user>",
 "assumptions": []}"""


def system_prompt(catalog: Catalog) -> str:
    return "\n\n".join([SYSTEM_INTRO, catalog.to_prompt().rstrip(), PLACEHOLDER_RULES, OUTPUT_FORMAT])


def build_messages(
    catalog: Catalog,
    question: RedactedText,
    *,
    previous_sql: str | None = None,
    reviewer_feedback: str | None = None,
) -> list[dict[str, str]]:
    user = f"Question: {question.text}"
    if note := prompt_note(question.text):
        user += f"\n\n{note}"
    if previous_sql:
        user += f"\n\nYour previous SQL:\n{previous_sql}"
    if reviewer_feedback:
        user += f"\n\nThe human reviewer rejected it with this feedback: {reviewer_feedback}"
    return [
        {"role": "system", "content": system_prompt(catalog)},
        {"role": "user", "content": user},
    ]
