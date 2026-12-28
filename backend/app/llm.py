"""Turn a question into SQL with an LLM on OpenRouter.

    question -> redact() -> orchestrator (router.py) picks small or large models -> build_messages() -> OpenRouter (model fallback) -> parse JSON -> SQL guard
                                                    ^                                          -> BigQuery dry run
                                                    +---- repair: send back the error only ----+

Every SQL answer goes through the SQL guard (sql_guard.py) and, when configured, a BigQuery dry run.
Their rejection reasons (cleaned of values) are what the repair round sends back to the model.
When a small model's SQL is rejected, the repair goes to the large model instead.
"""
from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

import openai
from pydantic import BaseModel, ValidationError

from .bq import error_for_llm
from .catalog import Catalog
from .config import Settings
from .openrouter import LLMError, complete_json, make_client, parse_models
from .prompts import build_messages
from .redact import RedactedText, redact
from .router import Route, Router
from .sql_guard import GuardError, GuardResult, check_sql
from .trace import record

__all__ = ["LLMError", "InvalidAnswer", "SqlAnswer", "Generation", "SqlGenerator", "parse_answer"]

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)

# Checks guard-approved SQL against BigQuery without running it; returns bytes it would scan.
DryRun = Callable[[GuardResult, dict[str, str]], int]


class InvalidAnswer(ValueError):
    """The model's answer was malformed; the message is safe to send back to the model."""


class SqlAnswer(BaseModel):
    status: Literal["ok", "clarify"]
    sql: str = ""
    explanation: str = ""
    assumptions: list[str] = []
    tables_used: list[str] = []
    clarifying_question: str = ""


@dataclass
class Generation:
    answer: SqlAnswer
    model: str
    attempts: int                      # LLM calls, including repairs
    latency_ms: int
    redacted_question: str             # exactly what the LLM saw of the question
    parameters: dict[str, str]         # placeholder -> real value; server side only, bound at run time
    guard: GuardResult | None = None   # None when the model asked a clarifying question
    estimated_bytes: int | None = None # from the BigQuery dry run, when one is configured
    errors: list[str] = field(default_factory=list)  # model/repair problems along the way
    route: Route | None = None         # the orchestrator's choice; None when it is off or was skipped


def extract_json(raw: str | None) -> dict:
    if not raw or not raw.strip():
        raise InvalidAnswer("empty reply")
    text = _FENCE.sub("", raw.strip())
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise InvalidAnswer("reply did not contain a JSON object")
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError as e:
        raise InvalidAnswer(f"reply was not valid JSON ({e.msg})") from e


def parse_answer(raw: str | None) -> SqlAnswer:
    try:
        return SqlAnswer.model_validate(extract_json(raw))
    except ValidationError as e:
        raise InvalidAnswer(f"JSON did not match the required format: {e.errors()[0]['msg']}") from e


def validate_answer(answer: SqlAnswer, catalog: Catalog, question: RedactedText,
                    settings: Settings) -> GuardResult | None:
    """Run the SQL guard on the model's SQL; raise InvalidAnswer with its reasons if rejected."""
    if answer.status == "clarify":
        if not answer.clarifying_question.strip():
            raise InvalidAnswer("status is 'clarify' but clarifying_question is empty")
        return None
    if not answer.sql.strip():
        raise InvalidAnswer("status is 'ok' but sql is empty")
    try:
        return check_sql(answer.sql, catalog, allowed_parameters=question.placeholders,
                         default_limit=settings.default_limit, max_rows=settings.max_rows)
    except GuardError as e:
        raise InvalidAnswer("; ".join(e.problems)) from e


class SqlGenerator:
    def __init__(self, settings: Settings, catalog: Catalog, client: openai.OpenAI | None = None,
                 dry_run: DryRun | None = None):
        self.settings = settings
        self.catalog = catalog
        self.dry_run = dry_run
        self.models = parse_models(settings.openrouter_models)
        self.client = client or make_client(settings)
        self.router = Router(settings, self.client)

    def generate(
        self,
        question: str,
        *,
        model: str | None = None,
        previous_sql: str | None = None,
        reviewer_feedback: str | None = None,
    ) -> Generation:
        """previous_sql / reviewer_feedback: regenerate after a human rejected the earlier SQL.

        The feedback is free text typed by a person who has seen results, so it is redacted too.
        previous_sql is logical SQL with @placeholders only, never values.
        """
        started = time.monotonic()
        q = redact(question)
        feedback = redact(reviewer_feedback, base=q.values) if reviewer_feedback else None
        redacted = RedactedText(q.text, {**q.values, **(feedback.values if feedback else {})})
        messages = build_messages(self.catalog, redacted, previous_sql=previous_sql,
                                  reviewer_feedback=feedback.text if feedback else None)
        route: Route | None = None
        if model:
            models = [model]
        elif not self.router.enabled:
            models = self.models
        elif previous_sql is not None or reviewer_feedback:
            models = self.router.order("large")  # the first try wasn't good enough: no need to ask
        else:
            route = self.router.route(redacted.text)
            models = self.router.order(route.size)
        errors: list[str] = []

        for attempt in range(1, self.settings.llm_max_repairs + 2):
            raw, used_model = complete_json(self.client, self.settings, messages, models, errors)
            try:
                checked = time.monotonic()
                try:
                    answer = parse_answer(raw)
                    guard = validate_answer(answer, self.catalog, redacted, self.settings)
                except InvalidAnswer as e:
                    record("guard", checked, ok=False, note=str(e))
                    raise
                if guard is not None:
                    record("guard", checked)
                estimated = self._check_with_bigquery(guard, redacted)
            except InvalidAnswer as e:
                errors.append(f"attempt {attempt} ({used_model}): {e}")
                # Repair: the model sees its own reply and the error, never any data.
                messages = messages + [
                    {"role": "assistant", "content": raw or ""},
                    {"role": "user", "content": f"That reply was invalid: {e}. "
                                                "Reply again with the corrected JSON object only."},
                ]
                if model is None and self.is_small(used_model):
                    if route:
                        route.escalated = "The small model's SQL failed a check"
                    models = self.router.order("large")
                else:
                    models = [used_model]  # keep the repair conversation on the same model
                continue
            if route and self.is_small(used_model):
                route.escalated = None  # no large model answered; the small one fixed its own SQL
            return Generation(
                answer=answer, model=used_model, attempts=attempt,
                latency_ms=int((time.monotonic() - started) * 1000),
                redacted_question=redacted.text, parameters=redacted.values,
                guard=guard, estimated_bytes=estimated, errors=errors, route=route,
            )
        raise LLMError("no valid answer after repairs: " + "; ".join(errors))

    def is_small(self, model: str) -> bool:
        return model in self.router.small and model not in self.models

    def _check_with_bigquery(self, guard: GuardResult | None, redacted: RedactedText) -> int | None:
        if guard is None or self.dry_run is None:
            return None
        started = time.monotonic()
        try:
            estimated = self.dry_run(guard, redacted.values)
        except Exception as e:  # noqa: BLE001 - BigQuery's verdict, cleaned, goes to the repair round
            reason = error_for_llm(str(e), self.catalog.physical_to_logical())
            record("dry_run", started, ok=False, note=reason)
            raise InvalidAnswer(f"BigQuery rejected the SQL: {reason}") from e
        record("dry_run", started)
        return estimated
