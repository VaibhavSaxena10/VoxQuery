"""BigQuery access. Step 1: client creation and a connection / least-privilege check."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

import google.auth
from google.auth.exceptions import DefaultCredentialsError
from google.cloud import bigquery

from .config import REPO_ROOT, Settings

SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]
READ_PERMISSIONS = ["bigquery.tables.getData"]
# If the app's identity holds any of these, it could change or delete data: refuse to run.
WRITE_PERMISSIONS = [
    "bigquery.tables.updateData",
    "bigquery.tables.update",
    "bigquery.tables.delete",
    "bigquery.tables.setIamPolicy",
]
IMPERSONATE_HINT = (
    "gcloud auth application-default login "
    "--impersonate-service-account={sa}"
)


def get_credentials(settings: Settings, scopes=SCOPES):
    """The read-only identity: a credentials file if configured, else Application Default Credentials
    (your impersonated sign-in locally, the service's own account on Cloud Run)."""
    if settings.google_application_credentials:
        cred_path = settings.google_application_credentials
        if not cred_path.is_absolute():
            cred_path = REPO_ROOT / cred_path
        credentials, _ = google.auth.load_credentials_from_file(str(cred_path), scopes=scopes)
    else:
        credentials, _ = google.auth.default(scopes=scopes)
    return credentials


def get_client(settings: Settings) -> bigquery.Client:
    credentials = get_credentials(settings)
    return bigquery.Client(
        project=settings.gcp_project, credentials=credentials, location=settings.bq_location
    )


@dataclass
class ConnectionReport:
    ok: bool = False
    identity: str | None = None
    expected_identity: str = ""
    can_read: bool = False
    write_permissions: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def check_connection(
    settings: Settings, probe_table: str, client: bigquery.Client | None = None
) -> ConnectionReport:
    """Who are we connected as, can we read the dataset, and can we (wrongly) write to it?

    probe_table is a real table ID (project.dataset.table) used for the permission check.
    Reads no table data: SESSION_USER() scans 0 bytes, and the permission check is metadata only.
    """
    report = ConnectionReport(expected_identity=settings.expected_service_account)
    hint = IMPERSONATE_HINT.format(sa=settings.expected_service_account)
    try:
        client = client or get_client(settings)
    except DefaultCredentialsError:
        report.problems.append(f"No Google credentials found. Run: {hint}")
        return report

    try:
        row = next(iter(client.query("SELECT SESSION_USER() AS who").result()))
        report.identity = row.who
    except Exception as exc:  # noqa: BLE001 - surface any auth/API error to the operator
        report.problems.append(f"Could not run a test query: {exc}")
        return report

    if report.identity != settings.expected_service_account:
        report.problems.append(
            f"Connected as {report.identity}, not the read-only service account. Run: {hint}"
        )

    table = probe_table
    try:
        held = client.test_iam_permissions(table, READ_PERMISSIONS + WRITE_PERMISSIONS)
        held = set(held.get("permissions", []))
    except Exception as exc:  # noqa: BLE001
        report.problems.append(f"Could not check permissions on {table}: {exc}")
        return report

    report.can_read = all(p in held for p in READ_PERMISSIONS)
    report.write_permissions = sorted(p for p in WRITE_PERMISSIONS if p in held)
    if not report.can_read:
        report.problems.append(
            f"{report.identity} cannot read {settings.bq_dataset}. "
            "Grant roles/bigquery.dataViewer on the dataset."
        )
    if report.write_permissions:
        report.problems.append(
            f"{report.identity} can modify data ({', '.join(report.write_permissions)}). "
            "Use an identity with read-only access."
        )

    report.ok = not report.problems
    return report


def query_parameters(values: dict[str, str]) -> list[bigquery.ScalarQueryParameter]:
    """Placeholder values from redact() become typed query parameters, never SQL text."""
    return [bigquery.ScalarQueryParameter(name, "STRING", value) for name, value in values.items()]


def dry_run(client: bigquery.Client, sql: str, params: dict[str, str] | None = None) -> int:
    """Validate SQL and return the bytes it would scan. Reads no data. Raises on invalid SQL."""
    cfg = bigquery.QueryJobConfig(
        dry_run=True, use_query_cache=False, query_parameters=query_parameters(params or {})
    )
    return client.query(sql, job_config=cfg).total_bytes_processed


# ---------------------------------------------------------------------------------------------
# Step 5: execution
# ---------------------------------------------------------------------------------------------
class QueryError(RuntimeError):
    """A query failed in BigQuery. For the human only: never sent to the LLM (it may quote data)."""


@dataclass
class QueryResult:
    columns: list[dict[str, str]]   # [{"name": ..., "type": ...}]
    rows: list[list]                # JSON-safe values
    row_count: int                  # rows returned
    total_rows: int                 # rows the query produced (more than row_count if truncated)
    bytes_processed: int
    bytes_billed: int
    cache_hit: bool
    job_id: str
    duration_ms: int

    @property
    def truncated(self) -> bool:
        return self.total_rows > self.row_count


def execute(
    client: bigquery.Client,
    physical_sql: str,
    params: dict[str, str] | None = None,
    *,
    max_bytes_billed: int,
    max_rows: int,
    timeout_s: float,
) -> QueryResult:
    """Run an APPROVED, guard-checked query. BigQuery itself refuses to scan past max_bytes_billed."""
    import time

    cfg = bigquery.QueryJobConfig(
        maximum_bytes_billed=max_bytes_billed,
        query_parameters=query_parameters(params or {}),
        use_query_cache=True,
        labels={"app": "voxquery"},
    )
    started = time.monotonic()
    try:
        job = client.query(physical_sql, job_config=cfg)
        it = job.result(timeout=timeout_s, max_results=max_rows)
        rows = [[_jsonable(v) for v in row.values()] for row in it]
    except Exception as e:  # noqa: BLE001 - any BigQuery/API/timeout failure goes to the human
        try:
            job.cancel()  # type: ignore[possibly-undefined]
        except Exception:  # noqa: BLE001
            pass
        raise QueryError(first_line(str(e))) from e
    return QueryResult(
        columns=[{"name": f.name, "type": f.field_type} for f in it.schema],
        rows=rows,
        row_count=len(rows),
        total_rows=it.total_rows or len(rows),
        bytes_processed=job.total_bytes_processed or 0,
        bytes_billed=job.total_bytes_billed or 0,
        cache_hit=bool(job.cache_hit),
        job_id=job.job_id,
        duration_ms=int((time.monotonic() - started) * 1000),
    )


def _jsonable(v):
    import base64
    import datetime as dt
    import decimal

    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, decimal.Decimal):
        return float(v)
    if isinstance(v, (dt.datetime, dt.date, dt.time)):
        return v.isoformat()
    if isinstance(v, bytes):
        return base64.b64encode(v).decode()
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    return str(v)


def first_line(msg: str) -> str:
    # "400 POST https://bigquery.googleapis.com/...: Unrecognized name: x" -> "Unrecognized name: x"
    line = msg.strip().splitlines()[0] if msg.strip() else msg
    return re.sub(r"^\d{3} \w+ https?://\S+: ", "", line)


def error_for_llm(msg: str, physical_to_logical: dict[str, str]) -> str:
    """Make a BigQuery *dry-run* error safe to show the LLM.

    Quoted text is blanked (it can contain parameter values such as a redacted customer ID), and real
    table names are mapped back to the logical names the LLM knows. Execution errors never use this:
    they are never sent to the LLM at all.
    """
    line = first_line(msg)
    line = re.sub(r"'[^']*'", "'…'", line)
    line = re.sub(r'"[^"]*"', '"…"', line)
    for physical in sorted(physical_to_logical, key=len, reverse=True):
        line = re.sub(rf"\b{re.escape(physical)}\b", physical_to_logical[physical], line)
    return line[:300]
