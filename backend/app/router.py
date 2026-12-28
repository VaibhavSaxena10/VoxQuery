"""The orchestrator: a small, quick model reads the question and picks which model writes the SQL.

    small = one simple lookup, count or filter        -> OPENROUTER_SMALL_MODELS first
    large = rankings, rates, comparisons, many tables -> OPENROUTER_MODELS first

It sees the redacted question only: no schema, no data. It can't approve or run anything. If it fails, is
slow or replies with nonsense, the large model is used. A wrong "small" is caught later: SQL that fails the
guard or the dry run, or gets a high warning, moves up to the large model (llm.py, service.py).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Literal

import openai

from .config import Settings
from .openrouter import LLMError, complete_json, parse_models

Size = Literal["small", "large"]

ROUTER_PROMPT = """You sort questions about a real estate database by how hard the SQL is to write. Do not answer the question.
small: one simple list, count, average or filter, probably from one table.
large: any ranking of rates or growth, shares or percentages, comparisons between groups or periods, conditions
such as "most of", distances to places, several kinds of data combined, or a vague or unclear question.
Questions may be in English, Hindi or Hinglish. Words like @id_1 are hidden values; ignore them.
If unsure, choose large.
Reply with ONE JSON object and nothing else: {"size": "small" | "large", "reason": "<at most 8 plain words>"}"""


@dataclass
class Route:
    size: Size                    # what the orchestrator chose
    reason: str
    escalated: str | None = None  # why the question later moved up to the large model

    def to_dict(self) -> dict:
        return asdict(self)


class Router:
    def __init__(self, settings: Settings, client: openai.OpenAI):
        self.settings, self.client = settings, client
        self.small = parse_models(settings.openrouter_small_models)
        self.large = parse_models(settings.openrouter_models)
        self.models = parse_models(settings.router_models) or self.small

    @property
    def enabled(self) -> bool:
        return bool(self.small)

    def order(self, size: Size) -> list[str]:
        """Models to try, best first. The other size stays as a last resort: a checked answer beats none."""
        first, then = (self.small, self.large) if size == "small" else (self.large, self.small)
        return list(dict.fromkeys(first + then))

    def route(self, redacted_question: str) -> Route:
        from .llm import extract_json  # local import: llm imports this module
        messages = [{"role": "system", "content": ROUTER_PROMPT}, {"role": "user", "content": redacted_question}]
        try:
            raw, _ = complete_json(self.client, self.settings, messages, self.models, [],
                                   max_tokens=400, timeout=self.settings.router_timeout_s, job="route")
            reply = extract_json(raw)
            size = str(reply.get("size", "")).strip().lower()
        except (LLMError, ValueError, AttributeError):
            return Route("large", "The orchestrator didn't answer")
        if size not in ("small", "large"):
            return Route("large", "The orchestrator's answer was unclear")
        return Route(size, str(reply.get("reason") or "").strip()[:80])  # type: ignore[arg-type]
