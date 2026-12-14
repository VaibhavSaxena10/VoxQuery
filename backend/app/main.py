"""VoxQuery API. Steps 1-2: health check and the catalog inspection endpoints."""
from fastapi import FastAPI
from fastapi.responses import PlainTextResponse

from .bq import check_connection
from .catalog import load_catalog
from .config import get_settings

settings = get_settings()
catalog = load_catalog(settings)  # fails fast at startup if the semantic layer is inconsistent

app = FastAPI(title="VoxQuery", version="0.1.0")


@app.get("/api/health")
def health() -> dict:
    """Which identity the app runs as and whether it is read-only. Reads no table data."""
    return check_connection(settings, catalog.physical_id("listings")).to_dict()


@app.get("/api/schema")
def schema() -> dict:
    """Everything the LLM is allowed to know about the data, as structured JSON."""
    return catalog.to_public_dict()


@app.get("/api/schema/prompt", response_class=PlainTextResponse)
def schema_prompt() -> str:
    """The exact schema text that will be placed in the LLM prompt."""
    return catalog.to_prompt()
