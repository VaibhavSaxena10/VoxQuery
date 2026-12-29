"""Copy your laptop's history (SQLite) into Firestore, for the deployed app.

Why: approved SQL is reused for repeated questions, so what you approved locally becomes free, instant
answers online (no AI call, no visitor limit used). Your history also carries on in one place.

    python -m scripts.copy_history                 # shows what would be copied, writes nothing
    python -m scripts.copy_history --yes           # copies (requests already in Firestore are skipped)
    python -m scripts.copy_history --yes --owner you@gmail.com
        # also records "local-user" requests as yours, so the deployed app shows them as the owner's

Copies SQL and metadata only, exactly what the audit log holds: results were never stored anywhere.
Uses your usual read-only identity (voxquery-reader), which needs Firestore access (see README).
"""
from __future__ import annotations

import argparse
import sys

from app.config import get_settings
from app.store import Store, make_store


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--yes", action="store_true", help="actually write to Firestore")
    ap.add_argument("--owner", help="your Google email: requests by the local user are recorded as yours")
    args = ap.parse_args()

    settings = get_settings()
    local = Store(settings.db_path)
    rows = local.list(limit=100_000)
    print(f"{len(rows)} requests in {settings.db_path}")
    if not rows:
        return 0
    if not args.yes:
        print("Nothing written. Run again with --yes to copy them to Firestore "
              f"(project {settings.gcp_project}, database {settings.firestore_database}, "
              f"collection {settings.firestore_collection}).")
        return 0

    cloud = make_store(settings.model_copy(update={"store_backend": "firestore"}))
    copied = skipped = 0
    for rec in reversed(rows):  # oldest first
        if cloud.get(rec["id"]) is not None:
            skipped += 1
            continue
        if args.owner:
            owner = args.owner.strip().lower()
            for field in ("requested_by", "reviewer"):
                if rec.get(field) == settings.local_user:
                    rec[field] = owner
        cloud.insert(rec)
        copied += 1
    print(f"Copied {copied}, skipped {skipped} already in Firestore.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
