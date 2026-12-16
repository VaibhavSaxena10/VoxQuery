"""Step 8: the eval comparator and the golden set (offline: no BigQuery, no LLM)."""
import pytest

from app.catalog import load_catalog
from app.config import Settings
from app.evals import Table, compare, load_cases, output_columns, prepare


@pytest.fixture(scope="module")
def catalog():
    return load_catalog(Settings())


GOLD = Table(["city", "n", "avg_price"], [["Pune", 3, 12.345], ["Mumbai", 5, 20.0]])


# ----------------------------------------------------------------------------- compare
def test_identical_results_match():
    assert compare(GOLD, GOLD).ok


def test_column_names_order_and_extra_columns_do_not_matter():
    got = Table(["listings", "x_city", "extra", "price"], [[5, "Mumbai", "a", 20.0], [3, "Pune", "b", 12.345]])
    assert compare(GOLD, got).ok


def test_rounding_by_either_side_is_tolerated():
    got = Table(["city", "n", "p"], [["Pune", 3, 12.3], ["Mumbai", 5, 20]])
    assert compare(GOLD, got).ok
    off = Table(["city", "n", "p"], [["Pune", 3, 12.5], ["Mumbai", 5, 20]])
    v = compare(GOLD, off)
    assert not v.ok and "avg_price" in v.reason


def test_row_count_mismatch():
    v = compare(GOLD, Table(["city", "n", "avg_price"], [["Pune", 3, 12.345]]))
    assert not v.ok and "row count" in v.reason


def test_columns_must_line_up_row_by_row():
    # every column has the right values, but they are paired with the wrong cities
    got = Table(["city", "n", "avg_price"], [["Pune", 5, 20.0], ["Mumbai", 3, 12.345]])
    v = compare(GOLD, got)
    assert not v.ok and "row by row" in v.reason


def test_match_restricts_the_columns_checked():
    got = Table(["city", "n"], [["Pune", 3], ["Mumbai", 5]])
    assert not compare(GOLD, got).ok
    assert compare(GOLD, got, match=["city", "n"]).ok


def test_ordered_cases_check_row_order():
    got = Table(["city", "n", "avg_price"], [["Mumbai", 5, 20.0], ["Pune", 3, 12.345]])
    assert compare(GOLD, got).ok
    assert not compare(GOLD, got, ordered=True).ok


def test_truncated_result_is_inconclusive_not_wrong():
    v = compare(GOLD, Table(GOLD.columns, GOLD.rows, truncated=True))
    assert not v.ok and v.reason.startswith("inconclusive")


def test_nulls_dates_and_empty_results():
    g = Table(["d", "v"], [["2026-10-01T00:00:00", None]])
    assert compare(g, Table(["d", "v"], [["2026-10-01 00:00:00+00:00", None]])).ok
    assert not compare(g, Table(["d", "v"], [["2026-10-01T00:00:00", 0]])).ok
    assert compare(Table(["a"], []), Table(["b"], [])).ok


def test_verdicts_never_contain_result_values():
    secret = "Secret-Value-77"
    g = Table(["c"], [[secret], ["x"]])
    for got in (Table(["c"], [["y"], ["x"]]), Table(["c"], [[secret]]), Table(["c"], [["x"], [secret]])):
        assert secret not in compare(g, got).reason
        assert secret not in compare(g, got, ordered=True).reason


# -------------------------------------------------------------------------- golden set
def test_golden_set_loads_and_every_golden_query_passes_the_guard(catalog):
    cases = load_cases(catalog)
    assert len(cases) == 13
    for c in cases:
        assert c.expect in ("sql", "clarify")
        for sql in c.golden:
            prepare(sql, catalog, keep_limit=c.keep_limit)  # raises GuardError if not allowed
        if c.match:  # every `match` column exists in the primary golden query's output
            assert set(c.match) <= set(output_columns(c.golden[0])), c.id
    assert sum(c.expect == "clarify" for c in cases) >= 1


def test_prepare_drops_the_outer_limit_unless_kept(catalog):
    sql = f"SELECT city FROM {catalog.fq('listings')} ORDER BY city LIMIT 5"
    assert "LIMIT" not in prepare(sql, catalog, keep_limit=False)
    assert "LIMIT 5" in prepare(sql, catalog, keep_limit=True)
    # the real (physical) table name is used, as for any query the app runs
    assert catalog.tables["listings"].physical_name in prepare(sql, catalog, keep_limit=False)
