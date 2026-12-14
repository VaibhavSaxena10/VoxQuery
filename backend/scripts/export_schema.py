"""Refresh catalog/schema_snapshot.json from BigQuery table metadata (names, types, descriptions; no rows).

Tables are stored under their logical names, using physical_name from semantic_layer.yaml.
Types and modes come from BigQuery. A column whose BigQuery description is blank keeps the
description already in the snapshot, so hand-written descriptions are not lost.

    python -m scripts.export_schema
"""
import json

import yaml

from app.bq import get_client
from app.config import get_settings

s = get_settings()
layer = yaml.safe_load(s.semantic_layer_path.read_text(encoding="utf-8"))
logical_by_physical = {
    (conf or {}).get("physical_name") or name: name for name, conf in layer["tables"].items()
}

previous = {}
if s.schema_snapshot_path.exists():
    old = json.loads(s.schema_snapshot_path.read_text(encoding="utf-8")).get("tables", {})
    previous = {(t, c["name"]): c.get("description", "") for t, cols in old.items() for c in cols}

client = get_client(s)
tables, unmapped = {}, []
for item in sorted(client.list_tables(f"{s.gcp_project}.{s.bq_dataset}"), key=lambda t: t.table_id):
    logical = logical_by_physical.get(item.table_id)
    if logical is None:
        unmapped.append(item.table_id)
        continue
    t = client.get_table(item.reference)
    tables[logical] = [
        {"name": f.name, "type": f.field_type, "mode": f.mode,
         "description": f.description or previous.get((logical, f.name), "")}
        for f in t.schema
    ]

missing = sorted(set(logical_by_physical.values()) - set(tables))
if missing:
    raise SystemExit(f"not found in BigQuery (check physical_name): {', '.join(missing)}")

out = {
    "_note": "Metadata only (names, types, descriptions). Refresh from BigQuery with: python -m scripts.export_schema",
    "_source": "exported from BigQuery table metadata",
    "tables": tables,
}
s.schema_snapshot_path.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
print(f"wrote {len(tables)} tables to {s.schema_snapshot_path}")
if unmapped:
    print(f"ignored (not in semantic_layer.yaml): {', '.join(unmapped)}")
