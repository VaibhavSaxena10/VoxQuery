"""Strip identifying values out of a question before it is sent to the LLM.

"Show visits for customer CUS00123" becomes "Show visits for customer @id_1", and {"id_1": "CUS00123"}
stays on the server. The LLM writes `WHERE customer_id = @id_1`; at run time the value is bound as a
BigQuery query parameter (never pasted into the SQL text, so it cannot cause SQL injection).

Deliberately does NOT redact ordinary numbers (budgets, BHK, dates, distances): the LLM needs them.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# Order matters: emails contain ID-like text, so they are replaced first.
_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("email", re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")),
    # Indian mobile numbers, with or without +91 / spaces / dashes.
    ("phone", re.compile(r"(?<![\w@])(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\w)")),
    # Record IDs and registration numbers: letters followed by 3+ digits (CUS00123, P52100012345, LST-0042).
    ("id", re.compile(r"(?<![\w@])[A-Za-z]{1,6}[-_]?\d{3,}[A-Za-z0-9_-]*\b")),
    # The same IDs as speech-to-text often writes them: "CUS 00123". Capital-letter prefix only, so
    # "under 30000" stays; currency and unit words are excluded so budgets and areas stay visible.
    ("id", re.compile(r"(?<![\w@])(?!(?:INR|RS|BHK|SQFT|KM|AND|OR|IN|TO)\b)[A-Z]{2,6} \d{3,}\b")),
]


@dataclass
class RedactedText:
    text: str                                          # what the LLM sees
    values: dict[str, str] = field(default_factory=dict)  # placeholder name -> original value (server only)

    @property
    def placeholders(self) -> set[str]:
        return set(self.values)


def redact(text: str, base: dict[str, str] | None = None) -> RedactedText:
    """base: placeholders already issued (e.g. for the question) so feedback text continues the
    numbering and reuses the same placeholder for a value seen before. .values holds only the
    newly issued placeholders."""
    base = base or {}
    values: dict[str, str] = {}
    seen: dict[str, str] = {v: k for k, v in base.items()}  # same value twice -> same placeholder
    counters: dict[str, int] = {}
    for name in base:
        kind, _, n = name.rpartition("_")
        if n.isdigit():
            counters[kind] = max(counters.get(kind, 0), int(n))

    for kind, pattern in _PATTERNS:
        def replace(m: re.Match[str], kind: str = kind) -> str:
            original = m.group(0)
            if original not in seen:
                counters[kind] = counters.get(kind, 0) + 1
                name = f"{kind}_{counters[kind]}"
                seen[original] = name
                values[name] = (re.sub(r"[\s-]", "", original) if kind == "phone"
                                else re.sub(r"\s", "", original))  # "CUS 00123" -> CUS00123
            return "@" + seen[original]

        text = pattern.sub(replace, text)
    return RedactedText(text=text, values=values)
