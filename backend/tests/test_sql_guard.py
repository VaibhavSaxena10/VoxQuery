import pytest

from app.catalog import load_catalog
from app.config import Settings
from app.sql_guard import GuardError, check_sql

P = "test-project.VoxQuery"
L = f"`{P}.listings`"


@pytest.fixture(scope="module")
def catalog():
    return load_catalog(Settings())


def ok(sql, catalog, **kw):
    return check_sql(sql, catalog, **kw)


def rejected(sql, catalog, match, **kw):
    with pytest.raises(GuardError) as e:
        check_sql(sql, catalog, **kw)
    assert any(match in p for p in e.value.problems), e.value.problems
    return e.value


# ---------------------------------------------------------------- allowed
def test_all_semantic_layer_examples_pass(catalog):
    for ex in catalog.examples:
        r = ok(ex.sql, catalog)
        assert "joseph_carter_" in r.physical_sql and not r.notes, ex.question


@pytest.mark.parametrize("sql", [
    f"WITH t AS (SELECT city, price FROM {L} WHERE listing_type = 'sale') SELECT city, AVG(price) AS p FROM t GROUP BY city LIMIT 10",
    f"SELECT city FROM {L} UNION ALL SELECT city FROM `{P}.localities` LIMIT 10",
    f"SELECT COUNT(*) AS n FROM {L} LIMIT 1",
    f"SELECT x AS amenity, COUNT(*) AS n FROM {L}, UNNEST(SPLIT(amenities, ';')) AS x GROUP BY x LIMIT 50",
    f"SELECT SAFE.PARSE_DATE('%Y', '2026') AS d, SAFE_DIVIDE(price, area_sqft) AS psf FROM {L} LIMIT 5",
    f"SELECT LAX_FLOAT64(agent_log_json.asr_confidence) AS a, JSON_VALUE(agent_log_json, '$.error') AS e FROM `{P}.agent_conversation_logs` LIMIT 5",
    f"SELECT l.city FROM {L} AS l WHERE EXISTS (SELECT 1 FROM `{P}.nearby_amenities` a WHERE a.property_id = l.property_id) LIMIT 5",
])
def test_normal_queries_pass(catalog, sql):
    ok(sql, catalog)


def test_sensitive_tables_reported(catalog):
    r = ok(f"SELECT customer_type, COUNT(*) AS n FROM `{P}.customers` GROUP BY customer_type LIMIT 10", catalog)
    assert r.tables == ["customers"] and r.sensitive_tables == ["customers"]


def test_parameters(catalog):
    sql = f"SELECT doc_type FROM `{P}.customer_documents` WHERE customer_id = @id_1 LIMIT 10"
    assert ok(sql, catalog, allowed_parameters={"id_1"}).parameters == ["id_1"]
    rejected(sql, catalog, "unknown query parameters: @id_1")


# ---------------------------------------------------------------- LIMIT
def test_limit_added(catalog):
    r = ok(f"SELECT city FROM {L}", catalog, default_limit=100)
    assert r.notes == ["LIMIT 100 added"] and r.sql.rstrip().endswith("LIMIT 100")


def test_limit_capped(catalog):
    r = ok(f"SELECT city FROM {L} LIMIT 100000", catalog, max_rows=500)
    assert r.notes == ["LIMIT capped at 500"] and "LIMIT 500" in r.sql


def test_limit_on_union(catalog):
    r = ok(f"SELECT city FROM {L} UNION ALL SELECT city FROM `{P}.localities`", catalog)
    assert r.sql.rstrip().endswith("LIMIT 100")


def test_inner_limit_does_not_count(catalog):
    r = ok(f"SELECT city FROM (SELECT city FROM {L} LIMIT 5)", catalog)
    assert r.notes == ["LIMIT 100 added"]


# ---------------------------------------------------------------- rejected: statements
@pytest.mark.parametrize("sql, match", [
    (f"DELETE FROM {L} WHERE TRUE", "only SELECT"),
    (f"INSERT INTO {L} (bhk) VALUES (1)", "only SELECT"),
    (f"UPDATE {L} SET price = 1 WHERE TRUE", "only SELECT"),
    (f"MERGE {L} T USING {L} S ON T.property_id = S.property_id WHEN MATCHED THEN DELETE", "only SELECT"),
    (f"DROP TABLE {L}", "only SELECT"),
    (f"CREATE TABLE `{P}.x` AS SELECT 1 AS a", "only SELECT"),
    (f"TRUNCATE TABLE {L}", "only SELECT"),
    ("DECLARE x INT64 DEFAULT 1", "only SELECT"),
    ("EXECUTE IMMEDIATE 'DROP TABLE x'", "only SELECT"),
    ("CALL `p.d.proc`()", "only SELECT"),
    ("EXPORT DATA OPTIONS(uri='gs://b/*.csv', format='CSV') AS SELECT 1", "only SELECT"),
    ("LOAD DATA INTO `p.d.x` FROM FILES(uris=['gs://x'])", "only SELECT"),
    ("SET @@dataset_project_id = 'x'", "only SELECT"),
    ("BEGIN TRANSACTION", "only SELECT"),
    (f"GRANT `roles/bigquery.admin` ON SCHEMA `{P}` TO 'user:a@b.com'", "only SELECT"),
    (f"SELECT city FROM {L} LIMIT 1; DROP TABLE {L}", "exactly one"),
    (f"SELECT city FROM {L} LIMIT 1; SELECT city FROM {L} LIMIT 1", "exactly one"),
    ("SELEC city FRM", "does not parse"),
])
def test_non_select_statements(catalog, sql, match):
    rejected(sql, catalog, match)


# ---------------------------------------------------------------- rejected: tables & functions
@pytest.mark.parametrize("sql, match", [
    ("SELECT query FROM `region-us`.INFORMATION_SCHEMA.JOBS LIMIT 5", "outside"),
    (f"SELECT column_name FROM `{P}.INFORMATION_SCHEMA.COLUMNS` LIMIT 5", "unknown table"),
    (f"SELECT city FROM `{P}.list*` LIMIT 5", "unknown table"),
    (f"SELECT city FROM `{P}.joseph_carter_listings` LIMIT 5", "unknown table"),
    ("SELECT city FROM `other-project.VoxQuery.listings` LIMIT 5", "outside"),
    ("SELECT city FROM listings LIMIT 5", "outside"),
    ("SELECT a FROM EXTERNAL_QUERY('conn', 'SELECT 1') LIMIT 5", "table functions"),
    (f"SELECT a FROM ML.PREDICT(MODEL `{P}.m`, (SELECT 1 AS x)) LIMIT 5", "table functions"),
    (f"SELECT `{P}.myfn`(bhk) AS x FROM {L} LIMIT 5", "user-defined"),
    (f"SELECT AEAD.DECRYPT_STRING(k, c, '') AS x FROM {L} LIMIT 5", "AEAD.DECRYPT_STRING"),
    (f"SELECT ML.GENERATE_TEXT(city) AS x FROM {L} LIMIT 5", ""),  # rejected; sqlglot parses it oddly
    (f"SELECT city FROM {L} WHERE city IN (SELECT city FROM `{P}.secret`) LIMIT 5", "unknown table"),
])
def test_forbidden_tables_and_functions(catalog, sql, match):
    rejected(sql, catalog, match)


# ---------------------------------------------------------------- rejected: hidden data
@pytest.mark.parametrize("sql, match", [
    (f"SELECT user_utterance FROM `{P}.agent_conversation_logs` LIMIT 5", "user_utterance"),
    (f"SELECT g.agent_response FROM `{P}.agent_conversation_logs` g LIMIT 5", "agent_response"),
    (f"SELECT city FROM {L} WHERE address_line LIKE '%x%' LIMIT 5", "address_line"),
    (f"SELECT assigned_rm, COUNT(*) AS n FROM `{P}.customers` GROUP BY 1 LIMIT 5", "assigned_rm"),
    (f"SELECT * FROM `{P}.agent_conversation_logs` LIMIT 5", "SELECT *"),
    (f"SELECT * EXCEPT (agent_log_json) FROM `{P}.agent_conversation_logs` LIMIT 5", "SELECT *"),
    (f"SELECT g.* FROM `{P}.agent_conversation_logs` g LIMIT 5", "t.*"),
    (f"SELECT g FROM `{P}.agent_conversation_logs` AS g LIMIT 5", "whole row"),
    (f"SELECT TO_JSON_STRING(g) AS j FROM `{P}.agent_conversation_logs` g LIMIT 5", "whole row"),
    (f"SELECT ARRAY_AGG(c) AS a FROM `{P}.customers` c LIMIT 5", "whole row"),
    (f"WITH x AS (SELECT city FROM {L}) SELECT x FROM x LIMIT 5", "whole row"),
])
def test_hidden_data_cannot_be_selected(catalog, sql, match):
    rejected(sql, catalog, match)


def test_reports_every_problem(catalog):
    e = rejected(f"SELECT user_utterance, assigned_rm FROM `{P}.agent_conversation_logs`, `{P}.customers`, `{P}.nope`",
                 catalog, "user_utterance")
    assert len(e.problems) == 3
