"""One-time (and safely re-runnable) migration: adds the per-feeder
tariff columns to tcn_sla_compliance used by the MYTO import and manual
band/tariff upload features.

Run from the outage_tracker-main/ directory:
    python scripts/apply_sla_feeder_tariff_migration.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from utils.db import get_engine
from sqlalchemy import text

SCHEMA_FILE = Path(__file__).resolve().parent.parent / "sql" / "sla_feeder_tariff_migration.sql"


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
            "WHERE table_name = 'tcn_sla_compliance' ORDER BY ordinal_position"
        )).fetchall()
    print("tcn_sla_compliance columns:", [c[0] for c in cols])


if __name__ == "__main__":
    main()
