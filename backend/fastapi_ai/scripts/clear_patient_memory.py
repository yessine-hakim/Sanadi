#!/usr/bin/env python3
"""
Delete patient episodic memory rows (table psychology_patientmemory).

Usage (from repo):
  cd backend/fastapi_ai
  python scripts/clear_patient_memory.py --patient-id 42 --yes
  python scripts/clear_patient_memory.py --all --yes

  # Preview only (counts rows, deletes nothing):
  python scripts/clear_patient_memory.py --all --dry-run

Requires DATABASE_URL (backend/.env or the environment) pointing at the migrated database.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_FASTAPI_ROOT = Path(__file__).resolve().parents[1]
_BACKEND_ROOT = _FASTAPI_ROOT.parent

if str(_FASTAPI_ROOT) not in sys.path:
    sys.path.insert(0, str(_FASTAPI_ROOT))

from dotenv import load_dotenv

load_dotenv(_BACKEND_ROOT / ".env")


def main() -> int:
    parser = argparse.ArgumentParser(description="Delete patient episodic memory rows.")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--patient-id", type=int, help="Delete this patient's memories only.")
    target.add_argument("--all", action="store_true", help="Delete every patient's memories.")
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Confirm the destructive delete (required unless --dry-run).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print how many rows would be deleted; change nothing.",
    )
    args = parser.parse_args()

    if not args.dry_run and not args.yes:
        parser.error("refusing to delete without --yes (use --dry-run to preview)")

    from core.db import get_connection_pool

    pool = get_connection_pool()
    if pool is None:
        print(
            "error: no database connection pool (check DATABASE_URL in backend/.env and that Postgres is running)",
            file=sys.stderr,
        )
        return 1

    scope = "all patients" if args.all else f"patient {args.patient_id}"
    with pool.connection() as conn, conn.cursor() as cur:
        if args.dry_run:
            if args.all:
                cur.execute("SELECT count(*) FROM psychology_patientmemory")
            else:
                cur.execute(
                    "SELECT count(*) FROM psychology_patientmemory WHERE patient_id = %s",
                    (args.patient_id,),
                )
            print(f"Dry run: would delete {int(cur.fetchone()[0])} memory rows for {scope}.")
            return 0
        if args.all:
            cur.execute("DELETE FROM psychology_patientmemory")
        else:
            cur.execute(
                "DELETE FROM psychology_patientmemory WHERE patient_id = %s",
                (args.patient_id,),
            )
        print(f"Deleted {cur.rowcount} memory rows for {scope}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
