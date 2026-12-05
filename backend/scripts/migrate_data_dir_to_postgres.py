#!/usr/bin/env python3
"""Import existing data/sessions and data/api_test_reports files into Postgres blobs.

Usage (from backend/):
  uv run python scripts/migrate_data_dir_to_postgres.py
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import blob_store, db  # noqa: E402
from app.config import settings  # noqa: E402


async def migrate_sessions() -> int:
    root = Path(settings.data_dir) / "sessions"
    if not root.is_dir():
        print("no sessions dir")
        return 0
    total = 0
    for session_path in sorted(root.iterdir()):
        if not session_path.is_dir():
            continue
        sid = session_path.name
        # Ensure session row exists (skip orphans optional — still store blobs)
        ws = session_path / "workspace"
        shots = session_path / "screenshots"
        if not await db.get_session(sid):
            print(f"skip session {sid} (no DB row)")
            continue
        n = 0
        try:
            if ws.is_dir():
                n += await blob_store.sync_tree_to_session(sid, ws)
            if shots.is_dir():
                n += await blob_store.sync_tree_to_session(
                    sid, shots, path_prefix="screenshots"
                )
        except Exception as exc:
            print(f"session {sid} failed: {exc}")
            continue
        if n:
            print(f"session {sid}: {n} file(s)")
            total += n
    return total


async def migrate_reports() -> int:
    root = Path(settings.data_dir) / "api_test_reports"
    if not root.is_dir():
        print("no api_test_reports dir")
        return 0
    total = 0
    for project_path in sorted(root.iterdir()):
        if not project_path.is_dir() or project_path.name == "latest":
            continue
        project_id = project_path.name
        for run_path in sorted(project_path.iterdir()):
            if not run_path.is_dir():
                continue
            run_id = run_path.name
            if not await db.get_api_run(run_id):
                print(f"skip report {project_id}/{run_id} (no DB row)")
                continue
            try:
                n = await blob_store.sync_tree_to_api_run(project_id, run_id, run_path)
            except Exception as exc:
                print(f"report {project_id}/{run_id} failed: {exc}")
                continue
            if n:
                print(f"report {project_id}/{run_id}: {n} file(s)")
                total += n
    return total


async def main() -> None:
    await db.init_db()
    s = await migrate_sessions()
    r = await migrate_reports()
    print(f"done — session_blobs={s} api_run_blobs={r}")
    await db.close_pool()


if __name__ == "__main__":
    asyncio.run(main())
