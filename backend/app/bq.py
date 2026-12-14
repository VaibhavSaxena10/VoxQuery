"""BigQuery access. Step 1: client creation and a connection / least-privilege check."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

import google.auth
from google.auth.exceptions import DefaultCredentialsError
from google.cloud import bigquery

from .config import Settings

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


def get_client(settings: Settings) -> bigquery.Client:
    credentials, _ = google.auth.default(scopes=SCOPES)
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
