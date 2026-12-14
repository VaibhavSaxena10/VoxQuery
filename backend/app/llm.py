"""Turn a question into SQL with an LLM on OpenRouter.

    question -> redact() -> build_messages() -> OpenRouter (model fallback) -> parse JSON -> validate SQL
                                                    ^                                          |
                                                    +---- repair: send back the error only ----+

Every SQL answer goes through the SQL guard (sql_guard.py); its rejection reasons are what the
repair round sends back to the model.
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
from .prompts import build_messages
from .redact import RedactedText, redact
from .sql_guard import GuardError, GuardResult, check_sql

# Errors worth trying the next model for: rate limit, provider down, no endpoint matching our data policy.
_FALLBACK_STATUS = {402, 404, 408, 429, 500, 502, 503, 504}
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


class LLMError(RuntimeError):
    """No model produced a usable answer."""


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
    estimated_bytes: int | None = None # from the BigQuery dry run, when a validator is set
    errors: list[str] = field(default_factory=list)  # model/repair problems along the way


def parse_answer(raw: str | None) -> SqlAnswer:
    if not raw or not raw.strip():
        raise InvalidAnswer("empty reply")
    text = _FENCE.sub("", raw.strip())
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise InvalidAnswer("reply did not contain a JSON object")
    try:
        return SqlAnswer.model_validate(json.loads(text[start : end + 1]))
    except json.JSONDecodeError as e:
        raise InvalidAnswer(f"reply was not valid JSON ({e.msg})") from e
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


# Checks guard-approved SQL against BigQuery without running it; returns bytes it would scan.
DryRun = Callable[[GuardResult, dict[str, str]], int]


class SqlGenerator:
    def __init__(self, settings: Settings, catalog: Catalog, client: openai.OpenAI | None = None,
                 dry_run: DryRun | None = None):
        self.settings = settings
        self.catalog = catalog
        self.dry_run = dry_run
        self.models = [m.strip() for m in settings.openrouter_models.split(",") if m.strip()]
        if client is None:
            if not settings.openrouter_api_key:
                raise LLMError("OPENROUTER_API_KEY is not set in .env")
            client = openai.OpenAI(
                base_url=settings.openrouter_base_url,
                api_key=settings.openrouter_api_key,
                timeout=settings.llm_timeout_s,
                max_retries=0,  # we handle retries by falling back to the next model
                default_headers={"X-Title": "VoxQuery"},
            )
        self.client = client

    def _complete(self, messages: list[dict], models: list[str], errors: list[str]) -> tuple[str | None, str]:
        for model in models:
            try:
                resp = self.client.chat.completions.create(
                    model=model,
                    messages=messages,
                    temperature=0,
                    max_tokens=self.settings.llm_max_tokens,
                    response_format={"type": "json_object"},
                    extra_body={
                        # Only route to providers that do not store or train on prompts (if set to "deny").
                        "provider": {"data_collection": self.settings.openrouter_data_collection},
                        "reasoning": {"effort": "low"},
                    },
                )
                return resp.choices[0].message.content, model
            except openai.APIStatusError as e:
                errors.append(f"{model}: HTTP {e.status_code} {_short(e)}")
                if e.status_code not in _FALLBACK_STATUS:
                    raise LLMError("; ".join(errors)) from e
            except (openai.APIConnectionError, openai.APITimeoutError) as e:
                errors.append(f"{model}: {type(e).__name__}")
        raise LLMError("all models failed: " + "; ".join(errors))

    def generate(self, question: str, *, model: str | None = None) -> Generation:
        started = time.monotonic()
        redacted = redact(question)
        messages = build_messages(self.catalog, redacted)
        models = [model] if model else self.models
        errors: list[str] = []

        for attempt in range(1, self.settings.llm_max_repairs + 2):
            raw, used_model = self._complete(messages, models, errors)
            try:
                answer = parse_answer(raw)
                guard = validate_answer(answer, self.catalog, redacted, self.settings)
                estimated = self._check_with_bigquery(guard, redacted)
            except InvalidAnswer as e:
                errors.append(f"attempt {attempt} ({used_model}): {e}")
                # Repair: the model sees its own reply and the error, never any data.
                messages = messages + [
                    {"role": "assistant", "content": raw or ""},
                    {"role": "user", "content": f"That reply was invalid: {e}. "
                                                "Reply again with the corrected JSON object only."},
                ]
                models = [used_model]  # keep the repair conversation on the same model
                continue
            return Generation(
                answer=answer, model=used_model, attempts=attempt,
                latency_ms=int((time.monotonic() - started) * 1000),
                redacted_question=redacted.text, parameters=redacted.values,
                guard=guard, estimated_bytes=estimated, errors=errors,
            )
        raise LLMError("no valid answer after repairs: " + "; ".join(errors))

    def _check_with_bigquery(self, guard: GuardResult | None, redacted: RedactedText) -> int | None:
        if guard is None or self.dry_run is None:
            return None
        try:
            return self.dry_run(guard, redacted.values)
        except Exception as e:  # noqa: BLE001 - BigQuery's verdict, cleaned, goes to the repair round
            raise InvalidAnswer("BigQuery rejected the SQL: "
                                + error_for_llm(str(e), self.catalog.physical_to_logical())) from e


def _short(e: openai.APIStatusError) -> str:
    try:
        return str(e.body.get("message") or e.body)[:200]  # type: ignore[union-attr]
    except Exception:  # noqa: BLE001
        return str(e)[:200]
