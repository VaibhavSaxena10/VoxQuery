from types import SimpleNamespace

from app.bq import check_connection
from app.config import Settings

SA = Settings().expected_service_account


class FakeClient:
    def __init__(self, who, perms):
        self.who, self.perms = who, perms

    def query(self, sql):
        assert sql == "SELECT SESSION_USER() AS who"  # never touches table data
        return SimpleNamespace(result=lambda: [SimpleNamespace(who=self.who)])

    def test_iam_permissions(self, table, permissions):
        return {"permissions": [p for p in permissions if p in self.perms]}


def test_read_only_service_account_is_ok():
    r = check_connection(Settings(), "test-project.VoxQuery.t", FakeClient(SA, {"bigquery.tables.getData"}))
    assert r.ok and r.can_read and not r.write_permissions


def test_personal_owner_account_is_rejected():
    r = check_connection(Settings(), "test-project.VoxQuery.t", FakeClient("me@gmail.com", {
        "bigquery.tables.getData", "bigquery.tables.updateData", "bigquery.tables.delete"}))
    assert not r.ok
    assert r.write_permissions == ["bigquery.tables.delete", "bigquery.tables.updateData"]
    assert any("not the read-only service account" in p for p in r.problems)


def test_missing_read_access_is_reported():
    r = check_connection(Settings(), "test-project.VoxQuery.t", FakeClient(SA, set()))
    assert not r.ok and not r.can_read
