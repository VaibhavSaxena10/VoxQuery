import os

# Tests never use your real .env project: fixed values, set before app modules are imported.
os.environ["GCP_PROJECT"] = "test-project"
os.environ["BQ_DATASET"] = "VoxQuery"
os.environ["EXPECTED_SERVICE_ACCOUNT"] = ""
os.environ["OPENROUTER_SMALL_MODELS"] = ""  # orchestrator off unless a test turns it on
# Sign-in off unless a test turns it on, whatever your own .env says
os.environ["AUTH_MODE"] = "local"
for _name in ("GOOGLE_CLIENT_ID", "OWNER_EMAILS", "SESSION_SECRET", "ALLOWED_HOSTS"):
    os.environ[_name] = ""
