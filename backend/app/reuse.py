"""Reuse approved SQL for a question that was asked before: no AI call at all.

Only SQL is reused, never results (results are not stored anywhere). The key is the question AFTER
redaction, so "visits for CUS00123" and "visits for CUS00456" share the approved SQL
(`... WHERE customer_id = @id_1`) and each runs with its own value bound as a parameter.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata


def normalise(redacted_question: str) -> str:
    """Case, spacing, trailing punctuation and "3bhk" vs "3 BHK" don't change the meaning."""
    s = unicodedata.normalize("NFKC", redacted_question).casefold()
    s = re.sub(r"(\d)([^\W\d_])", r"\1 \2", s)          # 3bhk -> 3 bhk
    s = re.sub(r"[^\w@\s.]", " ", s)                      # punctuation -> space (keeps @placeholders, 1.5)
    s = re.sub(r"\.(?!\d)", " ", s)                       # full stops, but not decimal points
    return " ".join(s.split())


def cache_key(redacted_question: str) -> str:
    return hashlib.sha256(normalise(redacted_question).encode("utf-8")).hexdigest()
