"""
scripts/backfill_cross_source_dedup.py
───────────────────────────────────────
Fingerprint existing jobs and link cross-board duplicates to their
canonical (earliest) copy. Additive only: it fills the dedup_* and
canonical_job_id columns and never deletes or edits other data.

New jobs are linked automatically on insert; run this once after deploying,
and again with --relink after changing the rules in src/cross_source_dedup.py.

Usage:
    python scripts/backfill_cross_source_dedup.py            # Serving DB
    python scripts/backfill_cross_source_dedup.py --free     # Free DB
    python scripts/backfill_cross_source_dedup.py --dry-run  # report only
    python scripts/backfill_cross_source_dedup.py --relink   # recompute all
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.cross_source_dedup import backfill  # noqa: E402
from src.storage import db  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--free", action="store_true", help="run against the Free DB instead of Serving")
    parser.add_argument("--dry-run", action="store_true", help="compute and report, then roll back")
    parser.add_argument("--relink", action="store_true", help="recompute every row, not only new ones")
    args = parser.parse_args()

    conn = db.get_free_connection() if args.free else db.get_connection()
    try:
        stats = backfill(conn, relink=args.relink)
        groups = conn.execute(
            "SELECT COUNT(DISTINCT canonical_job_id) FROM jobs WHERE canonical_job_id IS NOT NULL"
        ).fetchone()[0]
        print(
            f"processed={stats['processed']} exact={stats['exact']} fuzzy={stats['fuzzy']} "
            f"canonical_jobs_with_duplicates={groups}"
        )
        if args.dry_run:
            conn.rollback()
            print("dry run: rolled back, nothing written")
        else:
            conn.commit()
    finally:
        conn.close()


if __name__ == "__main__":
    main()
