"""Second opinion on SQL that already passed the guard: is it *right*, not just *safe*?

Two sources of warnings, both advisory only (they can never approve, block or change anything):
  - rule checks: deterministic, cheap, always on (mixed sale/rent prices, duplicate rows from joins)
  - AI critic:   a second LLM call that sees the same things the SQL writer saw (catalog, redacted
                 question) plus the SQL and its explanation. Never data or results.
A critic failure is itself just a low-severity warning; it never stops the flow.
"""
from __future__ import annotations

import json
from typing import Literal

import openai
from pydantic import BaseModel, ValidationError
from sqlglot import exp, parse_one

from .amounts import missing_from_sql
from .catalog import Catalog
from .config import Settings
from .openrouter import LLMError, complete_json, make_client, parse_models

MAX_AI_WARNINGS = 5
# Tables with many rows per listing: joining them directly repeats each listing.
MANY_PER_LISTING = {"nearby_amenities", "visit_slots"}


class Warning_(BaseModel):
    source: Literal["rule", "critic"]
    severity: Literal["high", "medium", "low"]
    message: str


# ------------------------------------------------------------------------------------- rules
def rule_checks(sql: str) -> list[Warning_]:
    """sql: logical SQL that passed the guard."""
    tree = parse_one(sql, read="bigquery")
    columns = {c.name for c in tree.find_all(exp.Column)}
    out: list[Warning_] = []

    if {"price", "monthly_rent"} <= columns:
        out.append(Warning_(source="rule", severity="medium",
                            message="Uses both sale price and monthly rent; check they aren't being mixed."))

    aggregated = {c.name for agg in tree.find_all(exp.AggFunc) for c in agg.find_all(exp.Column)}
    if aggregated & {"price", "monthly_rent"} and "listing_type" not in columns:
        out.append(Warning_(source="rule", severity="high",
                            message="Aggregates prices without filtering listing_type (sale vs rent)."))

    for select in tree.find_all(exp.Select):
        joined = {j.this.name for j in select.args.get("joins") or [] if isinstance(j.this, exp.Table)}
        many = joined & MANY_PER_LISTING
        has_agg = any(True for _ in select.find_all(exp.AggFunc))
        if many and not select.args.get("group") and not select.args.get("distinct") and not has_agg:
            out.append(Warning_(source="rule", severity="medium",
                                message=f"Joins {', '.join(sorted(many))} without grouping: "
                                        "the same property may appear several times."))
    return out


def amount_checks(question: str, sql: str) -> list[Warning_]:
    """The question says "डेढ़ करोड़" but the SQL uses another number: almost certainly a misreading."""
    return [Warning_(source="rule", severity="high",
                     message=f"The question says {words}, which is {_indian(value)}, but the SQL doesn't use that number.")
            for words, value in missing_from_sql(question, sql)]


def _indian(n: int) -> str:
    """15000000 -> 1,50,00,000"""
    s, tail = str(n)[:-3], str(n)[-3:]
    while s:
        s, tail = s[:-2], f"{s[-2:]},{tail}"
    return tail


# ---------------------------------------------------------------------------------- AI critic
CRITIC_INTRO = """You review SQL written by another AI for VoxQuery, before a human decides whether to run it.
You never see the data. You know only the schema below, the user's question, the SQL and its explanation.
Look only for problems that would make the result WRONG or MISLEADING for the question:
- filters missing, wrong, or stricter/looser than asked (e.g. < vs <=, wrong status values)
- duplicate counting from one-to-many joins; wrong denominators in rates
- mixing sale prices and rents; unit mistakes (1 lakh = 100000, 1 crore = 10000000)
- the explanation or assumptions not matching what the SQL actually does
- the SQL not answering the question that was asked
Do NOT comment on style, formatting, performance or safety. If the SQL is fine, return no warnings."""

CRITIC_FORMAT = """Reply with ONE JSON object and nothing else:
{"warnings": [{"severity": "high" | "medium" | "low", "message": "<one sentence a non-technical reviewer understands>"}]}
high = the answer is likely wrong; medium = may be wrong or misleading; low = worth a look. At most 5 warnings."""


class _CriticReply(BaseModel):
    warnings: list[dict] = []


class Critic:
    def __init__(self, settings: Settings, catalog: Catalog, client: openai.OpenAI | None = None):
        self.settings = settings
        self.catalog = catalog
        self.models = parse_models(settings.critic_models or settings.openrouter_models)
        self.client = client if client is not None else (make_client(settings) if settings.critic_enabled else None)

    def review(self, *, redacted_question: str, sql: str, explanation: str,
               assumptions: list[str]) -> list[Warning_]:
        warnings = amount_checks(redacted_question, sql) + rule_checks(sql)
        if self.settings.critic_enabled and self.client is not None:
            warnings += self._ai_review(redacted_question, sql, explanation, assumptions)
        return warnings

    def _ai_review(self, question: str, sql: str, explanation: str, assumptions: list[str]) -> list[Warning_]:
        messages = [
            {"role": "system", "content": "\n\n".join([CRITIC_INTRO, self.catalog.to_prompt().rstrip(), CRITIC_FORMAT])},
            {"role": "user", "content": f"Question: {question}\n\nSQL:\n{sql}\n\nExplanation: {explanation}\n\n"
                                        "Assumptions:\n" + "\n".join(f"- {a}" for a in assumptions)},
        ]
        try:
            raw, _ = complete_json(self.client, self.settings, messages, self.models, [], max_tokens=1500, job="review")
            reply = _CriticReply.model_validate(_loads(raw))
        except (LLMError, ValueError, ValidationError) as e:
            return [Warning_(source="critic", severity="low",
                             message=f"AI critic unavailable ({str(e)[:120]}); review the SQL yourself.")]
        out = []
        for w in reply.warnings[:MAX_AI_WARNINGS]:
            sev = str(w.get("severity", "medium")).lower()
            msg = str(w.get("message", "")).strip()[:300]
            if msg:
                out.append(Warning_(source="critic", severity=sev if sev in ("high", "medium", "low") else "medium",
                                    message=msg))
        return out


def _loads(raw: str | None) -> dict:
    from .llm import extract_json  # local import: llm imports bq/guard; keep this module light
    data = extract_json(raw)
    if not isinstance(data, dict):
        raise ValueError("critic reply is not a JSON object")
    return data
