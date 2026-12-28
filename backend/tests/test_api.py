from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_schema_endpoints():
    data = client.get("/api/schema").json()
    assert data["dataset"] == "VoxQuery" and len(data["tables"]) == 11
    prompt = client.get("/api/schema/prompt").text
    assert "TABLE `test-project.VoxQuery.listings`" in prompt
    assert "user_utterance" not in prompt


def test_limits_endpoint():
    body = client.get("/api/limits").json()
    assert body["max_bytes_billed"] > 0 and body["max_rows"] > 0 and body["results_ttl_s"] > 0


def _try(text):
    return client.post("/api/try", json={"text": text}, headers={"X-VoxQuery": "1"}).json()


def test_try_refuses_unsafe_sql():
    for sql in ("DROP TABLE listings", "SELECT 1; DELETE FROM listings WHERE true",
                "SELECT user_utterance FROM `test-project.VoxQuery.agent_conversation_logs`"):
        body = _try(sql)
        assert body["kind"] == "sql" and body["ok"] is False and body["problems"]


def test_try_accepts_safe_sql():
    body = _try("SELECT city FROM `test-project.VoxQuery.listings`")
    assert body["ok"] is True and body["notes"] == ["LIMIT 100 added"]


def test_try_hides_identifiers_and_never_returns_them():
    body = _try("Visits by CUS00123, mail asha@example.com")
    assert body["hidden"] == 2 and "CUS00123" not in str(body) and "asha" not in str(body)


def test_try_needs_the_header():
    assert client.post("/api/try", json={"text": "hi"}).status_code == 403
