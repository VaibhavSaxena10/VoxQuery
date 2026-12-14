import pytest

from app.catalog import TableNameError, load_catalog
from app.config import Settings


@pytest.fixture(scope="module")
def catalog():
    return load_catalog(Settings())


FQ = "`test-project.VoxQuery"


def test_physical_names_never_reach_the_llm(catalog):
    assert "joseph_carter" not in catalog.to_prompt()
    assert "joseph_carter" not in str(catalog.to_public_dict())


def test_physical_ids(catalog):
    assert catalog.physical_id("listings") == "test-project.VoxQuery.joseph_carter_listings"
    assert catalog.physical_id("agent_conversation_logs") == "test-project.VoxQuery.joseph_carter_agent_logs"


def test_rewrite_joins_subqueries_and_ctes(catalog):
    sql = f"""
        WITH listings AS (SELECT property_id FROM {FQ}.listings` WHERE bhk = 3)
        SELECT l.property_id, COUNT(*) AS n
        FROM listings AS l
        JOIN {FQ}.nearby_amenities` AS a ON a.property_id = l.property_id
        WHERE a.property_id IN (SELECT property_id FROM {FQ}.visit_slots`)
          AND EXISTS (SELECT 1 FROM {FQ}.agent_conversation_logs` g WHERE g.property_id = l.property_id)
        GROUP BY l.property_id LIMIT 10"""
    out = catalog.to_physical_sql(sql)
    for logical, physical in [("listings", "joseph_carter_listings"),
                              ("nearby_amenities", "joseph_carter_nearby_amenities"),
                              ("visit_slots", "joseph_carter_visit_slots"),
                              ("agent_conversation_logs", "joseph_carter_agent_logs")]:
        assert f"test-project.VoxQuery.{physical}" in out, logical
    assert "FROM listings AS l" in out  # the CTE named 'listings' is left alone


def test_every_example_rewrites(catalog):
    for ex in catalog.examples:
        out = catalog.to_physical_sql(ex.sql)
        assert "joseph_carter_" in out
        assert f"{FQ}." not in out.replace("`test-project.VoxQuery.joseph_carter_", "")


@pytest.mark.parametrize("sql, message", [
    ("SELECT 1 FROM listings", "fully qualified"),
    ("SELECT 1 FROM `other-project.VoxQuery.listings`", "fully qualified"),
    ("SELECT 1 FROM `test-project.OtherDataset.listings`", "fully qualified"),
    ("SELECT 1 FROM `test-project.VoxQuery.secret_table`", "unknown table"),
    ("SELECT 1 FROM `test-project.VoxQuery.joseph_carter_listings`", "unknown table"),
    ("SELEC nonsense FROM", "parse"),
])
def test_bad_table_references_are_rejected(catalog, sql, message):
    with pytest.raises(TableNameError, match=message):
        catalog.to_physical_sql(sql)
