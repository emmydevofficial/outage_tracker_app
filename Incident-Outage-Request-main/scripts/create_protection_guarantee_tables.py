"""One-time (and safely re-runnable) setup: adds the OF.1 Protection
Guarantee request/approval workflow to this app's database -- new roles
and an email column on users, the per-type file-number sequences, and
the protection_guarantee table itself.

Uses this app's own db.get_engine() -- no separate connection string.
Every CREATE is IF NOT EXISTS and the role-check ALTER is drop-then-add,
so re-running this is a no-op against an already-set-up database and
never touches any existing row in users or any other table.

Run from the Incident-Outage-Request-main/ directory:
    python scripts/create_protection_guarantee_tables.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv
load_dotenv()

from sqlalchemy import text
from db import get_engine

SCHEMA_FILE = Path(__file__).resolve().parent.parent / "sql" / "protection_guarantee_tables.sql"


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
        tables = conn.execute(text(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public' AND table_name = 'protection_guarantee'"
        )).fetchall()
        role_check = conn.execute(text(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'users_role_check'"
        )).fetchone()
        email_col = conn.execute(text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'users' AND column_name = 'email'"
        )).fetchone()
    print("protection_guarantee table present:", bool(tables))
    print("users_role_check now:", role_check[0] if role_check else "MISSING")
    print("users.email column present:", bool(email_col))


if __name__ == "__main__":
    main()
