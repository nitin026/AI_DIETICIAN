"""
Remove accounts the test suite left in a development database.

Until October 2026 the suite wrote into ./data/dietitian.db. Each run added
accounts with @example.com addresses (some with the clinician role and the
password printed in tests/conftest.py), and every demo activation added rows
under demo-* ids. This script deletes those accounts and every row they own.

Dry run by default. It prints what it would delete and changes nothing:

    python scripts/purge_test_fixtures.py
    python scripts/purge_test_fixtures.py --apply          # backs up first

Only SQLite is supported; refuse anything else rather than guess.
"""
from __future__ import annotations

import argparse
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

OWNED_TABLES = (
    "user_profiles",
    "chat_messages",
    "meal_feedback",
    "adherence_logs",
    "reminders",
    "communication_messages",
)
FIXTURE_EMAIL = "%@example.com"
DEMO_ID_PREFIX = "demo-%"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", default="data/dietitian.db", help="SQLite file (default: data/dietitian.db)")
    parser.add_argument("--apply", action="store_true", help="delete; without it this is a dry run")
    args = parser.parse_args()

    db_path = Path(args.db)
    if not db_path.is_file():
        print(f"No such database: {db_path}", file=sys.stderr)
        return 1

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}

    fixture_ids = [
        row["id"] for row in conn.execute("SELECT id FROM users WHERE email LIKE ?", (FIXTURE_EMAIL,))
    ]
    clinicians = conn.execute(
        "SELECT COUNT(*) FROM users WHERE email LIKE ? AND role = 'clinician'", (FIXTURE_EMAIL,)
    ).fetchone()[0]
    print(f"Fixture accounts (@example.com): {len(fixture_ids)}, of which clinicians: {clinicians}")

    plan: list[tuple[str, int]] = []
    for table in OWNED_TABLES:
        if table not in tables:
            continue
        count = 0
        for start in range(0, len(fixture_ids), 500):
            chunk = fixture_ids[start:start + 500]
            marks = ",".join("?" * len(chunk))
            count += conn.execute(f"SELECT COUNT(*) FROM {table} WHERE user_id IN ({marks})", chunk).fetchone()[0]
        count += conn.execute(f"SELECT COUNT(*) FROM {table} WHERE user_id LIKE ?", (DEMO_ID_PREFIX,)).fetchone()[0]
        plan.append((table, count))
        print(f"  {table}: {count} rows")

    if not args.apply:
        print("\nDry run. Nothing was changed. Re-run with --apply to delete.")
        return 0

    backup = db_path.with_name(f"{db_path.stem}.backup-{datetime.now():%Y%m%d-%H%M%S}{db_path.suffix}")
    conn.close()
    shutil.copy2(db_path, backup)
    print(f"\nBackup written to {backup}")

    conn = sqlite3.connect(db_path)
    with conn:
        for table, _ in plan:
            for start in range(0, len(fixture_ids), 500):
                chunk = fixture_ids[start:start + 500]
                marks = ",".join("?" * len(chunk))
                conn.execute(f"DELETE FROM {table} WHERE user_id IN ({marks})", chunk)
            conn.execute(f"DELETE FROM {table} WHERE user_id LIKE ?", (DEMO_ID_PREFIX,))
        conn.execute("DELETE FROM users WHERE email LIKE ?", (FIXTURE_EMAIL,))
    conn.execute("VACUUM")
    conn.close()
    print("Deleted.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
