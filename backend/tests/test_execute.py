import datetime as dt
import decimal
import json
from types import SimpleNamespace

import pytest

from app.bq import QueryError, error_for_llm, execute
from app.catalog import load_catalog
from app.config import Settings
from app.llm import SqlGenerator
from tests.test_llm import FakeOpenRouter, ok

FQ = "`test-project.VoxQuery"


@pytest.fixture(scope="module")
def catalog():
    return load_catalog(Settings())


# ------------------------------------------------------------------ error_for_llm
def test_dry_run_error_is_cleaned_for_the_llm(catalog):
    raw = ("400 POST https://bigquery.googleapis.com/bigquery/v2/projects/p/jobs: "
           "Could not cast literal 'CUS00123' to type INT64; "
           "Table test-project:VoxQuery.joseph_carter_agent_logs has no column \"raj@x.com\" at [3:7]\n"
           "second line with more detail")
    out = error_for_llm(raw, catalog.physical_to_logical())
    assert "CUS00123" not in out and "raj@x.com" not in out
    assert "joseph_carter" not in out and "agent_conversation_logs" in out
    assert "https://" not in out and "second line" not in out


# ------------------------------------------------------------------ execute
class FakeJob:
    def __init__(self, rows, schema, total_rows, fail=None):
        self._rows, self._schema, self._total, self.fail = rows, schema, total_rows, fail
        self.total_bytes_processed, self.total_bytes_billed = 1234, 10485760
        self.cache_hit, self.job_id, self.cancelled = False, "job_1", False

    def result(self, timeout, max_results):
        if self.fail:
            raise self.fail
        rows = [SimpleNamespace(values=lambda r=r: r) for r in self._rows[:max_results]]
        return _It(rows, self._schema, self._total)

    def cancel(self):
        self.cancelled = True


class _It:
    def __init__(self, rows, schema, total):
        self._rows, self.schema, self.total_rows = rows, schema, total

    def __iter__(self):
        return iter(self._rows)


class FakeBQ:
    def __init__(self, job):
        self.job, self.calls = job, []

    def query(self, sql, job_config):
        self.calls.append((sql, job_config))
        return self.job


SCHEMA = [SimpleNamespace(name=n, field_type=t) for n, t in
          [("city", "STRING"), ("avg", "NUMERIC"), ("d", "DATE"), ("j", "JSON")]]


def test_execute_converts_values_and_applies_limits():
    rows = [("Pune", decimal.Decimal("1.5"), dt.date(2026, 1, 2), {"a": [1, dt.datetime(2026, 1, 1)]})] * 3
    bq = FakeBQ(FakeJob(rows, SCHEMA, total_rows=7))
    r = execute(bq, "SELECT 1", {"id_1": "CUS00123"}, max_bytes_billed=999, max_rows=3, timeout_s=5)
    assert r.rows[0] == ["Pune", 1.5, "2026-01-02", {"a": [1, "2026-01-01T00:00:00"]}]
    json.dumps(r.rows)  # JSON-safe
    assert r.row_count == 3 and r.total_rows == 7 and r.truncated
    assert r.columns[1] == {"name": "avg", "type": "NUMERIC"}
    cfg = bq.calls[0][1]
    assert cfg.maximum_bytes_billed == 999 and cfg.labels == {"app": "voxquery"}
    p = cfg.query_parameters[0]
    assert (p.name, p.type_, p.value) == ("id_1", "STRING", "CUS00123")  # bound, not pasted into SQL
    assert "CUS00123" not in bq.calls[0][0]


def test_execute_failure_cancels_and_raises_query_error():
    job = FakeJob([], SCHEMA, 0, fail=RuntimeError("403 POST https://x: Query exceeded limit for bytes billed"))
    with pytest.raises(QueryError, match="^Query exceeded limit for bytes billed$"):
        execute(FakeBQ(job), "SELECT 1", max_bytes_billed=1, max_rows=1, timeout_s=1)
    assert job.cancelled


# ------------------------------------------------------------------ dry-run repair loop
def test_bigquery_rejection_is_repaired_with_a_clean_error(catalog):
    fake = FakeOpenRouter([
        ok(f"SELECT pricee FROM {FQ}.listings` WHERE property_id = @id_1 LIMIT 5"),
        ok(f"SELECT price FROM {FQ}.listings` WHERE property_id = @id_1 LIMIT 5"),
    ])
    calls = []

    def dry_run(guard, params):
        calls.append(params)
        if "pricee" in guard.sql:
            raise RuntimeError("400 POST https://x: Unrecognized name: pricee; "
                               "value 'LST0042' in test-project:VoxQuery.joseph_carter_listings")
        return 42

    gen = SqlGenerator(Settings(openrouter_models="m"), catalog, client=fake, dry_run=dry_run)
    g = gen.generate("price of LST0042")
    assert g.attempts == 2 and g.estimated_bytes == 42
    assert calls[0] == {"id_1": "LST0042"}  # BigQuery gets the real value as a parameter...
    repair = fake.requests[1]["messages"][-1]["content"]
    assert "Unrecognized name: pricee" in repair
    sent = json.dumps(fake.requests)
    assert "LST0042" not in sent and "joseph_carter" not in sent  # ...the LLM never does


def test_results_have_no_path_to_the_llm():
    """The generator's only inputs are the catalog, the question and BigQuery *dry-run* verdicts."""
    import inspect
    from app import prompts
    params = list(inspect.signature(prompts.build_messages).parameters)
    assert params == ["catalog", "question", "previous_sql", "reviewer_feedback"]
