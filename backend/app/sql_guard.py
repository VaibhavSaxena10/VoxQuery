"""The SQL guard: decides whether a piece of SQL is allowed to run. Independent of who wrote it.

It runs on the LLM's SQL and again on whatever the human approves (they may have edited it), and
it is the last check before BigQuery. The read-only service account is the backstop behind it.

Allowed: one SELECT (optionally WITH ..., UNION / INTERSECT / EXCEPT) over catalog tables only,
using visible columns only, with a LIMIT.
Rejected, among others:
  - DML / DDL / scripting: INSERT, UPDATE, DELETE, MERGE, CREATE, DROP, ALTER, GRANT, DECLARE, SET,
    EXECUTE IMMEDIATE, CALL, EXPORT DATA, LOAD DATA, BEGIN TRANSACTION
  - tables outside the catalog: INFORMATION_SCHEMA (exposes other users' query text), other datasets
    or projects, wildcard tables (`dataset.*`, `list*`)
  - table functions: EXTERNAL_QUERY(...), ML.PREDICT(...), VECTOR_SEARCH(...)
  - user-defined / remote functions (`dataset.fn(...)`) and non-builtin namespaces (ML., AI., AEAD., KEYS.)
  - hidden columns, SELECT * / t.* (would include hidden columns), whole-row values (SELECT t, TO_JSON_STRING(t))
  - placeholders (@id_1) that weren't produced by redaction
"""
from __future__ import annotations

from dataclasses import dataclass, field

import sqlglot
from sqlglot import expressions as exp

from .catalog import Catalog

MAX_SQL_CHARS = 20_000
ALLOWED_ROOTS = (exp.Select, exp.Union, exp.Intersect, exp.Except)
FORBIDDEN_NODES = (exp.DDL, exp.DML, exp.Command, exp.Set, exp.Transaction, exp.Export,
                   exp.LoadData, exp.Grant, exp.Declare)
# Builtin BigQuery function namespaces that are safe (SAFE.DIVIDE, NET.HOST, HLL_COUNT.MERGE, ...).
SAFE_NAMESPACES = {"SAFE", "NET", "HLL_COUNT", "KLL_QUANTILES"}
FORBIDDEN_FUNCTIONS = {"EXTERNAL_QUERY", "VECTOR_SEARCH", "EXTERNAL_OBJECT_TRANSFORM"}


class GuardError(ValueError):
    """SQL rejected. .problems lists every reason; safe to show the reviewer and to send to the LLM."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("; ".join(problems))


@dataclass
class GuardResult:
    sql: str                      # logical SQL, normalised, LIMIT enforced: what the reviewer approves
    physical_sql: str             # same query with real table names: what BigQuery runs
    tables: list[str]             # logical tables used
    sensitive_tables: list[str]   # of those, tables flagged sensitive (customer data)
    parameters: list[str]         # @placeholders used
    notes: list[str] = field(default_factory=list)  # changes the guard made, e.g. "LIMIT 100 added"


def check_sql(
    sql: str,
    catalog: Catalog,
    *,
    allowed_parameters: set[str] = frozenset(),
    default_limit: int = 100,
    max_rows: int = 500,
) -> GuardResult:
    problems: list[str] = []
    if len(sql) > MAX_SQL_CHARS:
        raise GuardError([f"SQL is longer than {MAX_SQL_CHARS} characters"])

    try:
        statements = [s for s in sqlglot.parse(sql, read="bigquery", error_level=sqlglot.ErrorLevel.RAISE)
                      if s is not None]
    except sqlglot.errors.ParseError as e:
        raise GuardError([f"SQL does not parse: {str(e).splitlines()[0]}"]) from e
    if len(statements) != 1:
        raise GuardError([f"expected exactly one SQL statement, got {len(statements)}"])
    tree = statements[0]

    if not isinstance(tree, ALLOWED_ROOTS):
        raise GuardError([f"only SELECT queries are allowed (got {tree.key.upper()})"])
    for node in tree.find_all(*FORBIDDEN_NODES):
        problems.append(f"{node.key.upper()} is not allowed inside a query")

    # --- tables -------------------------------------------------------------------------
    cte_names = {c.alias_or_name for c in tree.find_all(exp.CTE)}
    used_tables: set[str] = set()
    aliases: set[str] = set(cte_names)
    for t in tree.find_all(exp.Table):
        if not isinstance(t.this, exp.Identifier):
            problems.append(f"table functions are not allowed: {t.this.sql(dialect='bigquery')[:60]}")
            continue
        if t.alias:
            aliases.add(t.alias)
        if not t.catalog and not t.db and t.name in cte_names:
            continue
        if t.catalog != catalog.project or t.db != catalog.dataset:
            problems.append(f"table {t.sql(dialect='bigquery')} is outside "
                            f"`{catalog.project}.{catalog.dataset}`")
        elif t.name not in catalog.tables:
            problems.append(f"unknown table '{t.name}'")
        else:
            used_tables.add(t.name)
            aliases.add(t.name)

    # --- functions ----------------------------------------------------------------------
    for f in tree.find_all(exp.Anonymous):
        name = str(f.name).upper()
        parent = f.parent
        if "." in name:
            problems.append(f"user-defined functions are not allowed: {f.name}")
        elif name in FORBIDDEN_FUNCTIONS:
            problems.append(f"function {name} is not allowed")
        elif isinstance(parent, exp.Dot) and parent.expression is f:
            ns = parent.this.sql(dialect="bigquery").upper()
            if ns not in SAFE_NAMESPACES:
                problems.append(f"function {ns}.{name} is not allowed")

    # --- columns ------------------------------------------------------------------------
    hidden = {c: t for t, cols in _hidden(catalog).items() for c in cols}
    for star in tree.find_all(exp.Star):
        if not isinstance(star.parent, exp.Count):
            problems.append("SELECT * is not allowed; list the columns you need")
            break
    for col in tree.find_all(exp.Column):
        if isinstance(col.this, exp.Star):
            problems.append("SELECT t.* is not allowed; list the columns you need")
        elif col.name in hidden:
            problems.append(f"column '{col.name}' is not available")
        elif not col.table and col.name in aliases:
            problems.append(f"'{col.name}' refers to a whole row; select individual columns instead")

    # --- parameters ---------------------------------------------------------------------
    params = sorted({p.name for p in tree.find_all(exp.Parameter)})
    unknown = [p for p in params if p not in allowed_parameters]
    if unknown:
        problems.append(f"unknown query parameters: {', '.join('@' + p for p in unknown)}")

    if problems:
        raise GuardError(list(dict.fromkeys(problems)))  # de-duplicate, keep order

    # --- LIMIT --------------------------------------------------------------------------
    notes: list[str] = []
    limit = tree.args.get("limit")
    current = _int_literal(limit.expression) if isinstance(limit, exp.Limit) else None
    if limit is None:
        tree.set("limit", exp.Limit(expression=exp.Literal.number(default_limit)))
        notes.append(f"LIMIT {default_limit} added")
    elif current is None or current > max_rows:
        tree.set("limit", exp.Limit(expression=exp.Literal.number(max_rows)))
        notes.append(f"LIMIT capped at {max_rows}")

    logical = tree.sql(dialect="bigquery", pretty=True)
    return GuardResult(
        sql=logical,
        physical_sql=catalog.to_physical_sql(logical),
        tables=sorted(used_tables),
        sensitive_tables=sorted(used_tables & catalog.sensitive_tables()),
        parameters=params,
        notes=notes,
    )


def _hidden(catalog: Catalog) -> dict[str, list[str]]:
    return {t.name: t.hidden_columns for t in catalog.tables.values()}


def _int_literal(node: exp.Expression | None) -> int | None:
    if isinstance(node, exp.Literal) and not node.is_string:
        try:
            return int(node.this)
        except ValueError:
            return None
    return None
