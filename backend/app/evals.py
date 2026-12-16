"""Step 8: execution-accuracy evals.

A model's answer is correct when its SQL returns the same result as the golden SQL. Both results are
compared here, in memory, and only a verdict comes out ("pass", "row count differs", ...). Result values
are never printed, logged, stored or sent to an LLM.

Comparison rules (the usual "execution accuracy" idea, made tolerant of harmless differences):
  - column names and column order don't matter; the model may return extra columns
  - each golden column in `match` must equal some distinct column of the model's result
  - rows are compared as a multiset (order ignored) unless the case is `ordered`
  - numbers are equal if they agree to the precision of the less precise one (12.3 == 12.345)
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from itertools import permutations
from pathlib import Path

import sqlglot
import yaml
from sqlglot import exp

from .catalog import Catalog
from .sql_guard import check_sql

GOLDEN_PATH = Path(__file__).resolve().parents[1] / "evals" / "golden.yaml"


# ------------------------------------------------------------------------------- cases
@dataclass
class Case:
    id: str
    question: str
    expect: str                         # "sql" | "clarify"
    accept_clarify: bool = False
    golden: list[str] = field(default_factory=list)   # golden SQL (logical, fully qualified); first is primary
    match: list[str] | None = None
    ordered: bool = False
    keep_limit: bool = False
    check: str = ""


def load_cases(catalog: Catalog, path: Path = GOLDEN_PATH) -> list[Case]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))["cases"]
    names = {t: catalog.fq(t) for t in catalog.tables}
    cases = []
    for c in raw:
        if c["expect"] not in ("sql", "clarify"):
            raise ValueError(f"{c['id']}: expect must be 'sql' or 'clarify'")
        golden = [s.format(**names).strip() for s in ([c["sql"]] if c.get("sql") else []) + c.get("alternatives", [])]
        if c["expect"] == "sql" and not golden:
            raise ValueError(f"{c['id']}: expect: sql needs golden sql")
        cases.append(Case(id=c["id"], question=c["question"], expect=c["expect"],
                          accept_clarify=bool(c.get("accept_clarify")), golden=golden, match=c.get("match"),
                          ordered=bool(c.get("ordered")), keep_limit=bool(c.get("keep_limit")),
                          check=c.get("check", "")))
    if len({c.id for c in cases}) != len(cases):
        raise ValueError("duplicate case ids")
    return cases


def prepare(sql: str, catalog: Catalog, *, keep_limit: bool, parameters: set[str] = frozenset()) -> str:
    """Guard-check SQL (golden SQL obeys the same rules as the model's) and return the physical SQL to run.

    Unless keep_limit, the outer LIMIT is dropped so a list cut off at 100 rows can't fail a correct answer.
    """
    gr = check_sql(sql, catalog, allowed_parameters=set(parameters), default_limit=100, max_rows=500)
    if keep_limit:
        return gr.physical_sql
    tree = sqlglot.parse_one(gr.physical_sql, read="bigquery")
    tree.set("limit", None)
    return tree.sql(dialect="bigquery")


def output_columns(sql: str) -> list[str]:
    """Names of the columns a SELECT returns (for picking `match` columns per golden query)."""
    tree = sqlglot.parse_one(sql, read="bigquery")
    return [e.alias_or_name for e in tree.selects]


# --------------------------------------------------------------------------- comparison
@dataclass
class Table:
    columns: list[str]
    rows: list[list]
    truncated: bool = False


@dataclass
class Verdict:
    ok: bool
    reason: str      # never contains result values: only counts and column names


def compare(golden: Table, got: Table, *, match: list[str] | None = None, ordered: bool = False) -> Verdict:
    if golden.truncated or got.truncated:
        return Verdict(False, "inconclusive: a result was cut off at the row cap")
    wanted = [c for c in (match or golden.columns) if c in golden.columns] or golden.columns
    gi = [golden.columns.index(c) for c in wanted]
    if len(golden.rows) != len(got.rows):
        return Verdict(False, f"row count differs ({len(got.rows)} vs {len(golden.rows)} expected)")
    if not golden.rows:
        return Verdict(True, "match (both empty)")

    gcols = [[r[i] for r in golden.rows] for i in gi]
    pcols = [[r[j] for r in got.rows] for j in range(len(got.columns))]
    # Candidate model columns for each golden column: same values (as a multiset, or in order).
    cands = []
    for name, g in zip(wanted, gcols):
        c = [j for j, p in enumerate(pcols) if _same_column(g, p, ordered)]
        if not c:
            return Verdict(False, f"no column matches golden column '{name}'")
        cands.append(c)

    for mapping in _mappings(cands):
        g_rows = [tuple(r[i] for i in gi) for r in golden.rows]
        p_rows = [tuple(r[j] for j in mapping) for r in got.rows]
        if _same_rows(g_rows, p_rows, ordered):
            return Verdict(True, "match")
    return Verdict(False, "columns match one by one, but not row by row" if not ordered
                   else "same values, different row order")


def _mappings(cands: list[list[int]], limit: int = 5000):
    """Assignments of distinct model columns to golden columns (small search; columns are few)."""
    count = 0

    def rec(k, used, acc):
        nonlocal count
        if count >= limit:
            return
        if k == len(cands):
            count += 1
            yield list(acc)
            return
        for j in cands[k]:
            if j not in used:
                yield from rec(k + 1, used | {j}, acc + [j])

    yield from rec(0, frozenset(), [])


def _same_column(g: list, p: list, ordered: bool) -> bool:
    if not ordered:
        g, p = sorted(g, key=_key), sorted(p, key=_key)
    return all(_close(a, b) for a, b in zip(g, p))


def _same_rows(g: list[tuple], p: list[tuple], ordered: bool) -> bool:
    if not ordered:
        g = sorted(g, key=lambda r: tuple(_key(v) for v in r))
        p = sorted(p, key=lambda r: tuple(_key(v) for v in r))
    return all(all(_close(a, b) for a, b in zip(rg, rp)) for rg, rp in zip(g, p))


def _key(v):
    if v is None:
        return (0, 0.0, "")
    if isinstance(v, (bool, int, float)):
        return (1, float(v), "")
    return (2, 0.0, str(v))


def _decimals(x: float) -> int:
    if float(x).is_integer():
        return 0
    s = repr(float(x))
    if "e" in s or "E" in s:
        return 15
    return len(s.split(".")[1])


def _close(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    num = (bool, int, float)
    if isinstance(a, num) and isinstance(b, num):
        a, b = float(a), float(b)
        if math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9):
            return True
        d = min(_decimals(a), _decimals(b))
        if d >= 6:
            return math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-6)
        return abs(a - b) <= 0.5 * 10 ** -d + 1e-9   # rounded to d decimals by one side
    return _norm_text(a) == _norm_text(b)


def _norm_text(v) -> str:
    s = str(v)
    # 2026-10-01T00:00:00 vs 2026-10-01 00:00:00+00:00
    s = re.sub(r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})(?:\.0+)?(?:\+00:00|Z)?$", r"\1 \2", s)
    return s
