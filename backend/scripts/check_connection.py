"""Step 1 check: am I connected as the read-only service account?  python -m scripts.check_connection"""
import sys

from app.bq import check_connection
from app.catalog import load_catalog
from app.config import get_settings

s = get_settings()
r = check_connection(s, load_catalog(s).physical_id("listings"))
print(f"project / dataset : {s.gcp_project} / {s.bq_dataset}")
print(f"connected as      : {r.identity or '-'}")
print(f"expected          : {r.expected_identity}")
print(f"can read dataset  : {'yes' if r.can_read else 'no'}")
print(f"write access      : {', '.join(r.write_permissions) or 'none'}")
for p in r.problems:
    print(f"PROBLEM: {p}")
print("OK: connected read-only" if r.ok else "NOT OK")
sys.exit(0 if r.ok else 1)
