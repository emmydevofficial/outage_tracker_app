"""One-time (and safely re-runnable) migration: adds the requester
notification email columns to protection_guarantee. Deliberately
separate from scripts/create_protection_guarantee_tables.py, which
re-runs that file's EARLIER migration block's DROP COLUMN statements too
-- not safe to re-run against a database that already has real data in
those columns.

Run from the Incident-Outage-Request-main/ directory:
    python scripts/apply_pg_requester_email_migration.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from db import get_engine
from sqlalchemy import text

SCHEMA_FILE = Path(__file__).resolve().parent.parent / "sql" / "pg_requester_email_migration.sql"


def _split_statements(sql: str) -> list[str]:
    stmts = []
    for raw in sql.split(";"):
        lines = [ln for ln in raw.splitlines() if not ln.strip().startswith("--")]
        stmt = "\n".join(lines).strip()
        if stmt:
            stmts.append(stmt)
    return stmts


def main():
    sql = SCHEMA_FILE.read_text()
    statements = _split_statements(sql)
    engine = get_engine()
    with engine.begin() as conn:
        for stmt in statements:
            conn.execute(text(stmt))
    print(f"Ran {len(statements)} statement(s) from {SCHEMA_FILE.name}.")

    with engine.connect() as conn:
        cols = conn.execute(text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'protection_guarantee' ORDER BY ordinal_position"
        )).fetchall()
    print("protection_guarantee columns:", [c[0] for c in cols])


if __name__ == "__main__":
    main()
