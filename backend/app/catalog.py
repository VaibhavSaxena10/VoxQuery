"""The catalog: the complete, and only, description of the data the LLM is given.

Built from metadata (schema_snapshot.json: names, types, descriptions) plus the hand-curated
semantic_layer.yaml. It never reads table rows.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import sqlglot
import yaml
from sqlglot import expressions as exp

from .config import Settings

MAX_VALUES_PER_COLUMN = 50
_PLACEHOLDER = re.compile(r"\{(\w+)\}")
_JOIN = re.compile(r"^\s*(\w+)\.(\w+)\s*=\s*(\w+)\.(\w+)\s*$")


class CatalogError(ValueError):
    """The semantic layer and the schema disagree. Raised on load so mistakes surface immediately."""


class TableNameError(ValueError):
    """Generated SQL refers to a table that is not in the catalog, or not fully qualified."""


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    required: bool
    description: str
    values: tuple[str, ...] = ()
    note: str = ""
    hidden: bool = False


@dataclass
class Table:
    name: str
    description: str
    primary_key: list[str]
    sensitive: bool
    columns: list[Column]
    physical_name: str = ""  # real BigQuery table name; never shown to the LLM

    @property
    def visible_columns(self) -> list[Column]:
        return [c for c in self.columns if not c.hidden]

    @property
    def hidden_columns(self) -> list[str]:
        return [c.name for c in self.columns if c.hidden]


@dataclass
class Example:
    question: str
    sql: str  # fully qualified


@dataclass
class Catalog:
    project: str
    dataset: str
    tables: dict[str, Table]
    joins: list[str]
    json_fields: dict[str, dict[str, str]]
    rules: list[str]
    examples: list[Example]
    snapshot_source: str = ""
    warnings: list[str] = field(default_factory=list)

    def fq(self, table: str) -> str:
        """Logical, fully qualified name: what the LLM sees and writes."""
        return f"`{self.project}.{self.dataset}.{table}`"

    def physical_id(self, table: str) -> str:
        """Real BigQuery table ID (project.dataset.table), for the backend only."""
        return f"{self.project}.{self.dataset}.{self.tables[table].physical_name}"

    def physical_to_logical(self) -> dict[str, str]:
        return {t.physical_name: t.name for t in self.tables.values()}

    def to_physical_sql(self, sql: str) -> str:
        """Swap the logical table names in LLM-written SQL for the real BigQuery names.

        Every table must be written fully qualified (`project.dataset.table`) with a catalog table name;
        anything else (unknown table, other dataset, bare name that is not a CTE) raises TableNameError.
        """
        try:
            tree = sqlglot.parse_one(sql, read="bigquery")
        except sqlglot.errors.ParseError as e:
            raise TableNameError(f"could not parse SQL: {e}") from e
        ctes = {c.alias_or_name for c in tree.find_all(exp.CTE)}
        for t in tree.find_all(exp.Table):
            if not t.catalog and not t.db and t.name in ctes:
                continue
            if t.catalog != self.project or t.db != self.dataset:
                raise TableNameError(f"table '{t.sql(dialect='bigquery')}' is not a fully qualified "
                                     f"`{self.project}.{self.dataset}.<table>` name")
            if t.name not in self.tables:
                raise TableNameError(f"unknown table '{t.name}'")
            t.set("this", exp.to_identifier(self.tables[t.name].physical_name))
        return tree.sql(dialect="bigquery")

    # Used by the SQL guard in step 4.
    def allowed_columns(self) -> dict[str, set[str]]:
        return {t.name: {c.name for c in t.visible_columns} for t in self.tables.values()}

    def sensitive_tables(self) -> set[str]:
        return {t.name for t in self.tables.values() if t.sensitive}

    def to_prompt(self) -> str:
        """The exact schema text placed in the LLM prompt."""
        out = [
            f"BigQuery dataset `{self.project}.{self.dataset}`. Tables and columns you may use:",
            "",
        ]
        for t in self.tables.values():
            out.append(f"TABLE {self.fq(t.name)}: {t.description} Primary key: {', '.join(t.primary_key)}.")
            for c in t.visible_columns:
                line = f"  - {c.name} {c.type}"
                if c.description:
                    line += f": {c.description}"
                if c.note:
                    line += f". {c.note}"
                if c.values:
                    line += f" [values: {', '.join(c.values)}]"
                out.append(line)
            out.append("")
        out.append("JOIN KEYS:")
        out += [f"  - {j}" for j in self.joins]
        if self.json_fields:
            out += ["", "JSON FIELDS:"]
            for col, fields in self.json_fields.items():
                out.append(f"  {col}: " + ", ".join(f"{k} ({v})" for k, v in fields.items()))
        out += ["", "RULES:"]
        out += [f"  - {r}" for r in self.rules]
        out += ["", "EXAMPLES:"]
        for ex in self.examples:
            out += [f"Q: {ex.question}", f"SQL:\n{ex.sql.strip()}", ""]
        return "\n".join(out).rstrip() + "\n"

    def to_public_dict(self) -> dict:
        return {
            "project": self.project,
            "dataset": self.dataset,
            "snapshot_source": self.snapshot_source,
            "warnings": self.warnings,
            "tables": {
                t.name: {
                    "description": t.description,
                    "primary_key": t.primary_key,
                    "sensitive": t.sensitive,
                    "columns": [
                        {k: v for k, v in {
                            "name": c.name, "type": c.type, "description": c.description,
                            "note": c.note or None, "values": list(c.values) or None,
                        }.items() if v is not None}
                        for c in t.visible_columns
                    ],
                    "hidden_columns": t.hidden_columns,
                }
                for t in self.tables.values()
            },
            "joins": self.joins,
            "json_fields": self.json_fields,
            "rules": self.rules,
            "examples": [{"question": e.question, "sql": e.sql} for e in self.examples],
        }


def _read_yaml(path: Path) -> dict:
    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    if not isinstance(data, dict) or "tables" not in data:
        raise CatalogError(f"{path.name}: expected a top-level 'tables' mapping")
    return data


def load_catalog(settings: Settings) -> Catalog:
    snapshot = json.loads(settings.schema_snapshot_path.read_text(encoding="utf-8"))
    schema: dict[str, list[dict]] = snapshot["tables"]
    layer = _read_yaml(settings.semantic_layer_path)
    errors: list[str] = []
    warnings: list[str] = []

    tables: dict[str, Table] = {}
    for tname, tconf in layer["tables"].items():
        tconf = tconf or {}
        if tname not in schema:
            errors.append(f"table '{tname}' is in the semantic layer but not in the schema snapshot")
            continue
        overrides: dict = tconf.get("columns") or {}
        known = {f["name"] for f in schema[tname]}
        for cname in overrides:
            if cname not in known:
                errors.append(f"{tname}.{cname}: column not in schema snapshot")
        columns = []
        for f in schema[tname]:
            o = overrides.get(f["name"]) or {}
            values = tuple(str(v) for v in (o.get("values") or ()))
            if len(values) > MAX_VALUES_PER_COLUMN:
                errors.append(f"{tname}.{f['name']}: {len(values)} values (max {MAX_VALUES_PER_COLUMN})")
            columns.append(Column(
                name=f["name"], type=f["type"], required=f.get("mode") == "REQUIRED",
                description=f.get("description", ""), values=values,
                note=str(o.get("note", "")), hidden=bool(o.get("hidden", False)),
            ))
        table = Table(
            name=tname, description=str(tconf.get("description", "")),
            primary_key=list(tconf.get("primary_key") or []),
            sensitive=bool(tconf.get("sensitive", False)), columns=columns,
            physical_name=str(tconf.get("physical_name") or tname),
        )
        visible = {c.name for c in table.visible_columns}
        for pk in table.primary_key:
            if pk not in visible:
                errors.append(f"{tname}: primary key '{pk}' is missing or hidden")
        tables[tname] = table

    physical = [t.physical_name for t in tables.values()]
    for name in {n for n in physical if physical.count(n) > 1}:
        errors.append(f"physical_name '{name}' is used by more than one table")

    not_exposed = sorted(set(schema) - set(tables))
    if not_exposed:
        warnings.append(f"tables in BigQuery but not exposed to the LLM: {', '.join(not_exposed)}")

    def visible(table: str, col: str) -> bool:
        return table in tables and col in {c.name for c in tables[table].visible_columns}

    joins = [str(j) for j in layer.get("joins") or []]
    for j in joins:
        m = _JOIN.match(j)
        if not m:
            errors.append(f"join '{j}': expected 'table.col = table.col'")
            continue
        lt, lc, rt, rc = m.groups()
        for t, c in ((lt, lc), (rt, rc)):
            if not visible(t, c):
                errors.append(f"join '{j}': {t}.{c} is not a visible column")

    json_fields = {str(k): {str(a): str(b) for a, b in (v or {}).items()}
                   for k, v in (layer.get("json_fields") or {}).items()}
    for key in json_fields:
        t, _, c = key.partition(".")
        if not visible(t, c):
            errors.append(f"json_fields '{key}' is not a visible column")
        elif next(col for col in tables[t].columns if col.name == c).type != "JSON":
            errors.append(f"json_fields '{key}' is not a JSON column")

    hidden_names = {c for t in tables.values() for c in t.hidden_columns}
    fq_names = {name: f"`{settings.gcp_project}.{settings.bq_dataset}.{name}`" for name in tables}
    examples = []
    for i, ex in enumerate(layer.get("examples") or [], start=1):
        raw = str(ex.get("sql", ""))
        unknown = sorted(set(_PLACEHOLDER.findall(raw)) - set(fq_names))
        if unknown:
            errors.append(f"example {i}: unknown table(s) {unknown}")
            continue
        leaked = sorted(h for h in hidden_names if re.search(rf"\b{h}\b", raw))
        if leaked:
            errors.append(f"example {i}: uses hidden column(s) {leaked}")
        examples.append(Example(
            question=str(ex.get("question", "")),
            sql=_PLACEHOLDER.sub(lambda m: fq_names[m.group(1)], raw),
        ))

    if errors:
        raise CatalogError("semantic layer problems:\n  - " + "\n  - ".join(errors))

    return Catalog(
        project=settings.gcp_project, dataset=settings.bq_dataset, tables=tables,
        joins=joins, json_fields=json_fields, rules=[str(r) for r in layer.get("rules") or []],
        examples=examples, snapshot_source=str(snapshot.get("_source", "")), warnings=warnings,
    )
