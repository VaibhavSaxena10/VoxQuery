"""Settings, read from environment variables or the repo-root .env file."""
from functools import lru_cache
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore")

    # BigQuery
    gcp_project: str  # required: set GCP_PROJECT in .env
    bq_dataset: str = "VoxQuery"
    bq_location: str = "US"
    # Optional path to a credentials JSON file (relative to repo root or absolute).
    google_application_credentials: Path | None = None
    # The app must run as this read-only identity (never as your own account).
    # Defaults to voxquery-reader@<gcp_project>.iam.gserviceaccount.com
    expected_service_account: str = ""

    # Catalog: the only description of the data the LLM will ever see
    schema_snapshot_path: Path = BACKEND_DIR / "catalog" / "schema_snapshot.json"
    semantic_layer_path: Path = BACKEND_DIR / "catalog" / "semantic_layer.yaml"

    # LLM via OpenRouter
    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    # Tried in order; later ones are used only if earlier ones are rate-limited or down.
    openrouter_models: str = "anthropic/claude-haiku-5.5,z-ai/glm-5.3,recursive/flint-v1.1:free"
    # Orchestrator: simple questions go to these models first; everything else to openrouter_models.
    # Empty = orchestrator off, every question goes to openrouter_models.
    openrouter_small_models: str = "deepseek/deepseek-v4.1-flash-1214"
    router_models: str = ""  # who does the sorting; empty = the small models
    router_timeout_s: float = 8
    # "deny" = only providers that don't store/train on prompts. "allow" may be needed for some free models.
    openrouter_data_collection: str = "deny"
    # Which provider of a model OpenRouter picks: "throughput" = fastest writer, "latency" = quickest start, "price".
    openrouter_provider_sort: str = "throughput"
    llm_timeout_s: float = 120
    llm_max_tokens: int = 4000
    llm_max_repairs: int = 2

    # Reuse SQL a human approved (and that ran) when the same question is asked again: no AI call
    reuse_approved_sql: bool = True

    # AI critic: advisory warnings on generated SQL (rule checks always run)
    critic_enabled: bool = True
    critic_models: str = ""   # empty = same as openrouter_models

    # Audit log (SQLite, local, git-ignored) and in-memory results for CSV export
    db_path: Path = BACKEND_DIR / "voxquery.db"
    results_ttl_s: int = 1800
    # Who approves, until login exists (phase 2). Taken from config, never from the request.
    local_user: str = "local-user"

    # SQL guard: rows returned per query
    default_limit: int = 100
    max_rows: int = 500

    # Execution: BigQuery refuses (and doesn't bill) any query that would scan more than this
    max_bytes_billed: int = 200 * 1024 * 1024   # 200 MB; the whole dataset is ~30 MB
    query_timeout_s: float = 60

    # Server: localhost only until login exists (phase 2)
    host: str = "127.0.0.1"
    port: int = 8000

    @model_validator(mode="after")
    def _default_service_account(self) -> "Settings":
        if not self.expected_service_account:
            self.expected_service_account = f"voxquery-reader@{self.gcp_project}.iam.gserviceaccount.com"
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
