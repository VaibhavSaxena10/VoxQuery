import json
from types import SimpleNamespace

import httpx
import openai
import pytest

from app.catalog import load_catalog
from app.config import Settings
from app.llm import InvalidAnswer, LLMError, SqlGenerator, parse_answer

FQ = "`test-project.VoxQuery"


class FakeOpenRouter:
    """Stands in for the OpenAI SDK client. Records every request; replies from a script."""

    def __init__(self, replies):
        self.replies = list(replies)  # str -> content; int -> raise APIStatusError with that status
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.requests.append(kwargs)
        reply = self.replies.pop(0)
        if isinstance(reply, int):
            resp = httpx.Response(reply, request=httpx.Request("POST", "http://x"))
            raise openai.APIStatusError("err", response=resp, body={"message": f"status {reply}"})
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=reply))])


def ok(sql, **extra):
    return json.dumps({"status": "ok", "sql": sql, "explanation": "e", "assumptions": [], **extra})


@pytest.fixture(scope="module")
def catalog():
    return load_catalog(Settings())


def make(catalog, replies, **settings):
    fake = FakeOpenRouter(replies)
    s = Settings(openrouter_models="model-a,model-b", **settings)
    return SqlGenerator(s, catalog, client=fake), fake


def test_happy_path_and_physical_names(catalog):
    gen, fake = make(catalog, [ok(f"SELECT city FROM {FQ}.listings` LIMIT 5")])
    g = gen.generate("cities with listings")
    assert g.answer.status == "ok" and g.model == "model-a" and g.attempts == 1
    assert "joseph_carter_listings" in g.guard.physical_sql
    req = fake.requests[0]
    assert req["temperature"] == 0
    assert req["extra_body"]["provider"]["data_collection"] == "deny"


def test_privacy_nothing_but_catalog_and_redacted_question_is_sent(catalog):
    question = "documents for customer CUS00123, email raj@x.com, phone 9876543210"
    gen, fake = make(catalog, [
        "not json at all",  # forces a repair round-trip too
        ok(f"SELECT doc_type FROM {FQ}.customer_documents` WHERE customer_id = @id_1 LIMIT 50"),
    ])
    g = gen.generate(question)
    assert g.parameters == {"email_1": "raj@x.com", "phone_1": "9876543210", "id_1": "CUS00123"}
    sent = json.dumps(fake.requests)
    for secret in ("CUS00123", "raj@x.com", "9876543210", "joseph_carter", "user_utterance", "assigned_rm"):
        assert secret not in sent, secret
    # Only the expected request fields leave the machine.
    assert set(fake.requests[0]) == {"model", "messages", "temperature", "max_tokens",
                                     "response_format", "extra_body"}
    roles = [m["role"] for m in fake.requests[1]["messages"]]
    assert roles == ["system", "user", "assistant", "user"]


def test_fallback_on_rate_limit(catalog):
    gen, fake = make(catalog, [429, ok(f"SELECT 1 AS x FROM {FQ}.builders` LIMIT 1")])
    g = gen.generate("anything")
    assert g.model == "model-b" and "HTTP 429" in g.errors[0]
    assert [r["model"] for r in fake.requests] == ["model-a", "model-b"]


def test_no_fallback_on_auth_error(catalog):
    gen, _ = make(catalog, [401])
    with pytest.raises(LLMError, match="401"):
        gen.generate("anything")


def test_all_models_down(catalog):
    gen, _ = make(catalog, [503, 503])
    with pytest.raises(LLMError, match="all models failed"):
        gen.generate("anything")


def test_repair_on_unknown_table_then_success(catalog):
    gen, fake = make(catalog, [
        ok(f"SELECT 1 FROM {FQ}.properties` LIMIT 1"),
        ok(f"SELECT 1 AS x FROM {FQ}.listings` LIMIT 1"),
    ])
    g = gen.generate("anything")
    assert g.attempts == 2 and "unknown table" in g.errors[0]
    assert fake.requests[1]["model"] == "model-a"  # repair stays on the same model
    assert "unknown table 'properties'" in fake.requests[1]["messages"][-1]["content"]


def test_gives_up_after_max_repairs(catalog):
    gen, fake = make(catalog, ["{}", "{}", "{}"], llm_max_repairs=2)
    with pytest.raises(LLMError, match="no valid answer"):
        gen.generate("anything")
    assert len(fake.requests) == 3


def test_invented_placeholder_is_rejected(catalog):
    gen, _ = make(catalog, [
        ok(f"SELECT 1 AS x FROM {FQ}.customers` WHERE customer_id = @id_7 LIMIT 1"),
        ok(f"SELECT 1 AS x FROM {FQ}.customers` LIMIT 1"),
    ])
    g = gen.generate("customers")
    assert "unknown query parameters: @id_7" in g.errors[0]


def test_multiple_statements_rejected(catalog):
    gen, _ = make(catalog, [
        ok(f"SELECT 1 AS x FROM {FQ}.builders` LIMIT 1; SELECT 2 AS y FROM {FQ}.builders` LIMIT 1"),
        ok(f"SELECT 1 AS x FROM {FQ}.builders` LIMIT 1"),
    ])
    assert "exactly one SQL statement" in gen.generate("x").errors[0]


def test_clarify(catalog):
    gen, _ = make(catalog, [json.dumps({"status": "clarify", "clarifying_question": "Which city?"})])
    g = gen.generate("cheap flats near metro")
    assert g.answer.status == "clarify" and g.guard is None


@pytest.mark.parametrize("raw", [
    '```json\n{"status": "clarify", "clarifying_question": "Which city?"}\n```',
    'Sure! {"status": "clarify", "clarifying_question": "Which city?"} Hope that helps.',
])
def test_parse_tolerates_fences_and_chatter(raw):
    assert parse_answer(raw).clarifying_question == "Which city?"


@pytest.mark.parametrize("raw", [None, "", "no json", '{"status": "maybe"}'])
def test_parse_rejects_bad_replies(raw):
    with pytest.raises(InvalidAnswer):
        parse_answer(raw)


def test_openrouter_refusals_are_logged_with_their_reason(caplog):
    import httpx
    import openai

    from app.config import Settings
    from app.openrouter import complete_json

    class Refusing:
        class chat:
            class completions:
                @staticmethod
                def create(**kw):
                    resp = httpx.Response(400, request=httpx.Request("POST", "https://openrouter.ai/api/v1/x"))
                    raise openai.BadRequestError("Error code: 400", response=resp,
                                                 body={"message": "Provider returned error",
                                                       "metadata": {"raw": "max_tokens is too large"}})
    errors: list[str] = []
    with caplog.at_level("WARNING", logger="voxquery.openrouter"), pytest.raises(Exception):
        complete_json(Refusing(), Settings(), [{"role": "user", "content": "hi"}], ["m"], errors)
    assert "max_tokens is too large" in caplog.text and "m: HTTP 400" in errors[0]
