"""List the distinct values of low-cardinality text columns so YOU can decide which to add to semantic_layer.yaml.

    python -m scripts.suggest_values > values_review.txt

This reads real data. Its output is for your eyes only: don't paste it into a chat with an AI.
Only values you copy into semantic_layer.yaml are ever shared with the LLM.
"""
from google.cloud import bigquery

from app.bq import get_client
from app.catalog import load_catalog
from app.config import get_settings

MAX_DISTINCT = 30
SKIP_SUFFIXES = ("_id", "_name", "name", "_line", "landmark", "pincode", "_rera_id", "amenities")

s = get_settings()
catalog = load_catalog(s)
client = get_client(s)
cfg = bigquery.QueryJobConfig(maximum_bytes_billed=200 * 1024 * 1024)

for t in catalog.tables.values():
    for c in t.visible_columns:
        if c.type != "STRING" or c.values or c.name.endswith(SKIP_SUFFIXES):
            continue
        sql = (f"SELECT {c.name} AS v, COUNT(*) AS n FROM `{catalog.physical_id(t.name)}` "
               f"WHERE {c.name} IS NOT NULL GROUP BY v ORDER BY n DESC LIMIT {MAX_DISTINCT + 1}")
        rows = list(client.query(sql, job_config=cfg).result())
        if len(rows) > MAX_DISTINCT:
            print(f"# {t.name}.{c.name}: more than {MAX_DISTINCT} values, skipped")
            continue
        print(f"{t.name}.{c.name}: {{values: [{', '.join(str(r.v) for r in rows)}]}}")
