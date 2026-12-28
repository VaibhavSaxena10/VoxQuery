"""What happened while a request was handled: one small entry per AI call and per check.

Metadata only (job, model, time, tokens, cost, outcome). Never prompts, replies, values or results:
notes are limited to text that is already safe to send to the model.
"""
from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

_events: ContextVar[list[dict] | None] = ContextVar("trace_events", default=None)


@contextmanager
def collect() -> Iterator[list[dict]]:
    """Everything recorded inside the block lands in the returned list."""
    events: list[dict] = []
    token = _events.set(events)
    try:
        yield events
    finally:
        _events.reset(token)


def record(job: str, started: float, *, ok: bool = True, note: str | None = None, **facts) -> None:
    """started: time.monotonic() before the work. Does nothing outside collect() (scripts, evals)."""
    events = _events.get()
    if events is not None:
        entry = {"job": job, "ms": int((time.monotonic() - started) * 1000), "ok": ok,
                 "note": note[:300] if note else None, **facts}
        events.append({k: v for k, v in entry.items() if v is not None})
