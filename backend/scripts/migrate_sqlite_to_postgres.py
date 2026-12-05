#!/usr/bin/env python3
"""One-shot copy of legacy SQLite data/app.db into Postgres (DATABASE_URL).

Usage (from backend/):
  uv run python scripts/migrate_sqlite_to_postgres.py
  uv run python scripts/migrate_sqlite_to_postgres.py --sqlite ../data/app.db
"""
from __future__ import annotations

import argparse
import asyncio
import sqlite3
import sys
from pathlib import Path

import asyncpg

# Allow `uv run python scripts/...` to import app
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402
from app import db as app_db  # noqa: E402

TABLES = [
    "sessions",
    "messages",
    "events",
    "app_settings",
    "scheduled_jobs",
    "api_projects",
    "api_services",
    "api_auth",
    "api_baselines",
    "api_endpoints",
    "api_flows",
    "api_runs",
    "api_run_steps",
    "api_anomalies",
    "api_run_events",
]


def _sqlite_tables(conn: sqlite3.Connection) -> set[str]:
    cur = conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    return {r[0] for r in cur.fetchall()}


def _quote_ident(name: str) -> str:
    if not name.replace("_", "").isalnum():
        raise ValueError(f"bad identifier: {name}")
    return name


async def migrate(sqlite_path: Path) -> None:
    if not sqlite_path.is_file():
        raise SystemExit(f"SQLite file not found: {sqlite_path}")

    await app_db.init_db()
    dsn = app_db._dsn()  # noqa: SLF001
    pg = await asyncpg.connect(dsn)

    sq = sqlite3.connect(str(sqlite_path))
    sq.row_factory = sqlite3.Row
    existing = _sqlite_tables(sq)

    try:
        for table in TABLES:
            if table not in existing:
                print(f"skip {table} (not in SQLite)")
                continue
            rows = sq.execute(f"SELECT * FROM {_quote_ident(table)}").fetchall()
            if not rows:
                print(f"skip {table} (empty)")
                continue
            cols = list(rows[0].keys())
            # Intersect with Postgres columns
            pg_cols_rows = await pg.fetch(
                """
                SELECT column_name FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = $1
                """,
                table,
            )
            pg_cols = {r["column_name"] for r in pg_cols_rows}
            use_cols = [c for c in cols if c in pg_cols]
            if not use_cols:
                print(f"skip {table} (no matching columns)")
                continue
            placeholders = ", ".join(f"${i + 1}" for i in range(len(use_cols)))
            col_list = ", ".join(_quote_ident(c) for c in use_cols)
            # conflict target: primary key "id" or "key" for app_settings
            conflict = "key" if table == "app_settings" else "id"
            sql = (
                f"INSERT INTO {_quote_ident(table)} ({col_list}) VALUES ({placeholders}) "
                f"ON CONFLICT ({conflict}) DO NOTHING"
            )
            values = [tuple(r[c] for c in use_cols) for r in rows]
            await pg.executemany(sql, values)
            print(f"copied {len(values)} row(s) → {table}")
    finally:
        sq.close()
        await pg.close()
        await app_db.close_pool()


def main() -> None:
    parser = argparse.ArgumentParser(description="Copy SQLite app.db into Postgres")
    parser.add_argument(
        "--sqlite",
        type=Path,
        default=settings.data_dir / "app.db",
        help="Path to legacy SQLite database (default: DATA_DIR/app.db)",
    )
    args = parser.parse_args()
    asyncio.run(migrate(args.sqlite.resolve()))


if __name__ == "__main__":
    main()
