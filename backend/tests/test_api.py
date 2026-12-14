from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_schema_endpoints():
    data = client.get("/api/schema").json()
    assert data["dataset"] == "VoxQuery" and len(data["tables"]) == 11
    prompt = client.get("/api/schema/prompt").text
    assert "TABLE `test-project.VoxQuery.listings`" in prompt
    assert "user_utterance" not in prompt
