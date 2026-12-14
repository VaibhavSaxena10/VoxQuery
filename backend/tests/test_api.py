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
