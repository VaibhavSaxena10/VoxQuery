"""Shared OpenRouter call used by the SQL writer and the critic: JSON reply, model fallback, privacy routing."""
from __future__ import annotations

import logging
import time

import openai

from .config import Settings
from .trace import record

# Errors worth trying the next model for: rate limit, provider down, no endpoint matching our data policy.
log = logging.getLogger("voxquery.openrouter")

FALLBACK_STATUS = {402, 404, 408, 429, 500, 502, 503, 504}


class LLMError(RuntimeError):
    """No model produced a usable answer."""


def make_client(settings: Settings) -> openai.OpenAI:
    if not settings.openrouter_api_key:
        raise LLMError("OPENROUTER_API_KEY is not set in .env")
    return openai.OpenAI(
        base_url=settings.openrouter_base_url,
        api_key=settings.openrouter_api_key,
        timeout=settings.llm_timeout_s,
        max_retries=0,  # we handle retries by falling back to the next model
        default_headers={"X-Title": "VoxQuery"},
    )


def parse_models(value: str) -> list[str]:
    return [m.strip() for m in value.split(",") if m.strip()]


def complete_json(
    client: openai.OpenAI,
    settings: Settings,
    messages: list[dict],
    models: list[str],
    errors: list[str],
    *,
    max_tokens: int | None = None,
    timeout: float | None = None,
    job: str = "write",
) -> tuple[str | None, str]:
    """Ask each model in turn until one answers. Returns (reply text, model used)."""
    for model in models:
        started = time.monotonic()
        try:
            resp = client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=0,
                max_tokens=max_tokens or settings.llm_max_tokens,
                response_format={"type": "json_object"},
                **({"timeout": timeout} if timeout else {}),
                extra_body={
                    # Only route to providers that do not store or train on prompts (if set to "deny").
                    "provider": {"data_collection": settings.openrouter_data_collection,
                                 **({"sort": settings.openrouter_provider_sort} if settings.openrouter_provider_sort else {})},
                    "reasoning": {"effort": "low"},
                    "usage": {"include": True},  # tokens and cost, for the request's timeline
                },
            )
            usage = getattr(resp, "usage", None)
            record(job, started, model=model, tokens_in=getattr(usage, "prompt_tokens", None),
                   tokens_out=getattr(usage, "completion_tokens", None), cost=getattr(usage, "cost", None))
            return resp.choices[0].message.content, model
        except openai.APIStatusError as e:
            record(job, started, model=model, ok=False, note=f"HTTP {e.status_code} {_short(e)}")
            errors.append(f"{model}: HTTP {e.status_code} {_short(e)}")
            # OpenRouter's own explanation (never contains the key or any data rows), for the server logs
            log.warning("OpenRouter refused %s: HTTP %s %s", model, e.status_code, _detail(e))
            if e.status_code not in FALLBACK_STATUS:
                raise LLMError("; ".join(errors)) from e
        except (openai.APIConnectionError, openai.APITimeoutError) as e:
            record(job, started, model=model, ok=False,
                   note="Took too long" if isinstance(e, openai.APITimeoutError) else "Could not connect")
            errors.append(f"{model}: {type(e).__name__}")
    raise LLMError("all models failed: " + "; ".join(errors))


def _detail(e: openai.APIStatusError) -> str:
    """The whole error body OpenRouter sent, including the provider's own message in metadata."""
    body = e.body if e.body is not None else getattr(e.response, "text", "")
    return str(body)[:1500]


def _short(e: openai.APIStatusError) -> str:
    try:
        return str(e.body.get("message") or e.body)[:200]  # type: ignore[union-attr]
    except Exception:  # noqa: BLE001
        return str(e)[:200]
