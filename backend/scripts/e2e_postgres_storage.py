#!/usr/bin/env python3
"""E2E: prove settings/sessions/blobs are stored in Postgres and served by the API.

Run with API already up (this workspace):
  uv run python scripts/e2e_postgres_storage.py
"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from pathlib import Path

import asyncpg
import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import settings  # noqa: E402

API = os.environ.get("API_BASE", "http://127.0.0.1:8742").rstrip("/")
UI = os.environ.get("UI_BASE", "http://127.0.0.1:1574").rstrip("/")
FAILS: list[str] = []


def ok(msg: str) -> None:
    print(f"  PASS  {msg}")


def fail(msg: str) -> None:
    FAILS.append(msg)
    print(f"  FAIL  {msg}")


async def pg() -> asyncpg.Connection:
    url = settings.database_url
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://") :]
    return await asyncpg.connect(url)


async def main() -> int:
    print("=== E2E Postgres storage ===")
    print(f"API={API}  UI={UI}")
    print(f"DATABASE_URL={settings.database_url}")

    # 0) Health — API must already be running from THIS workspace
    async with httpx.AsyncClient(timeout=30.0) as client:
        try:
            r = await client.get(f"{API}/api/health")
        except httpx.HTTPError as exc:
            fail(
                f"API not reachable at {API} ({exc}). "
                "Start it first from this repo:\n"
                "  cd /Users/ravindra/2Aug_AiPlatfrom/AI-Assurance-Platform\n"
                "  docker compose up -d postgres\n"
                "  cd backend && uv run uvicorn app.main:app --host 127.0.0.1 --port 8742\n"
                "  # other terminal: cd frontend && npm run dev -- --port 1574\n"
                "Or: ./start.sh"
            )
            print()
            print(f"RESULT: FAILED ({len(FAILS)} issue(s))")
            for f in FAILS:
                print(f"  - {f}")
            return 1
        if r.status_code != 200:
            fail(f"health {r.status_code}")
            return 1
        ok("API health")

        # 1) Settings → Postgres
        marker = f"e2e-theme-{Path(tempfile.mktemp()).name[-8:]}"
        # use a valid theme then a locale marker via application_url
        app_url = f"https://e2e.example/{marker}"
        r = await client.put(
            f"{API}/api/settings",
            json={
                "ui_theme": "ocean",
                "ui_locale": "en",
                "ui_font": "plex",
                "application_url": app_url,
                "llm_provider": "local",
            },
        )
        if r.status_code != 200:
            fail(f"PUT settings {r.status_code} {r.text[:200]}")
        else:
            body = r.json()
            if body.get("ui_theme") != "ocean" or body.get("ui_font") != "plex":
                fail(f"settings response mismatch {body.get('ui_theme')} {body.get('ui_font')}")
            else:
                ok("PUT /api/settings returns updated values")

        conn = await pg()
        try:
            rows = await conn.fetch(
                "SELECT key, value FROM app_settings WHERE key = ANY($1::text[])",
                ["ui_theme", "ui_font", "application_url"],
            )
            m = {r["key"]: r["value"] for r in rows}
            if m.get("ui_theme") != "ocean":
                fail(f"app_settings.ui_theme={m.get('ui_theme')!r} expected ocean")
            else:
                ok("app_settings.ui_theme=ocean in Postgres")
            if m.get("ui_font") != "plex":
                fail(f"app_settings.ui_font={m.get('ui_font')!r}")
            else:
                ok("app_settings.ui_font=plex in Postgres")
            if m.get("application_url") != app_url:
                fail(f"application_url not in Postgres: {m.get('application_url')!r}")
            else:
                ok("application_url stored in Postgres")

            # No SQLite file required for this workspace
            sqlite_path = Path(settings.data_dir) / "app.db"
            if sqlite_path.exists():
                fail(f"unexpected SQLite file present: {sqlite_path}")
            else:
                ok("no data/app.db (SQLite) in this workspace")

            # 2) Session + upload → sessions/messages + session_blobs
            # Sessions require a Command Agent project_id
            pr = await client.get(f"{API}/api/agent-projects")
            if pr.status_code != 200 or not pr.json():
                fail(f"agent-projects unavailable for session create {pr.status_code}")
                await conn.close()
                return 1
            agent_project_id = next(
                (p["id"] for p in pr.json() if (p.get("name") or "").lower() == "default"),
                pr.json()[0]["id"],
            )
            files = {
                "task": (None, "E2E postgres blob check — do not open browser"),
                "llm_provider": (None, "local"),
                "project_id": (None, agent_project_id),
                "files": ("e2e_note.txt", b"hello from e2e upload\n", "text/plain"),
            }
            r = await client.post(f"{API}/api/sessions/with-files", files=files)
            if r.status_code != 200:
                fail(f"create with-files {r.status_code} {r.text[:300]}")
                await conn.close()
                return 1
            session = r.json()
            sid = session["id"]
            if session.get("project_id") != agent_project_id:
                fail(f"session.project_id={session.get('project_id')!r} expected {agent_project_id}")
            else:
                ok(f"created session {sid} under agent project")

            row = await conn.fetchrow("SELECT id, title, status FROM sessions WHERE id=$1", sid)
            if not row:
                fail("session missing from Postgres sessions table")
            else:
                ok("session row in Postgres")

            msg_n = await conn.fetchval(
                "SELECT count(*) FROM messages WHERE session_id=$1", sid
            )
            if int(msg_n or 0) < 1:
                fail("messages not in Postgres")
            else:
                ok(f"messages in Postgres ({msg_n})")

            blob = await conn.fetchrow(
                """
                SELECT path, size_bytes, content
                FROM session_blobs
                WHERE session_id=$1 AND path LIKE 'uploads/%'
                ORDER BY path LIMIT 1
                """,
                sid,
            )
            if not blob:
                fail("upload not in session_blobs")
            else:
                ok(f"upload in session_blobs path={blob['path']} bytes={blob['size_bytes']}")
                content = blob["content"]
                if isinstance(content, memoryview):
                    content = content.tobytes()
                if b"hello from e2e" not in content:
                    fail("blob content mismatch")
                else:
                    ok("session_blobs content matches upload")

            # API list files must reflect Postgres
            r = await client.get(f"{API}/api/sessions/{sid}/files")
            files_list = r.json() if r.status_code == 200 else []
            paths = {f.get("path") for f in files_list}
            if not any(str(p).startswith("uploads/") for p in paths):
                fail(f"GET files missing uploads: {paths}")
            else:
                ok("GET /files lists upload from Postgres-backed store")

            if blob:
                r = await client.get(
                    f"{API}/api/sessions/{sid}/files/raw",
                    params={"path": blob["path"]},
                )
                if r.status_code != 200 or b"hello from e2e" not in r.content:
                    fail(f"GET files/raw failed {r.status_code}")
                else:
                    ok("GET /files/raw serves Postgres BYTEA")

            # 3) Screenshot blob → API screenshot route
            png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
            await conn.execute(
                """
                INSERT INTO session_blobs
                  (id, session_id, path, content_type, size_bytes, content, created_at, updated_at)
                VALUES
                  ($1::text, $2::text, 'screenshots/latest.png', 'image/png', $3::bigint, $4::bytea, $5::text, $5::text)
                ON CONFLICT (session_id, path) DO UPDATE SET
                  content=EXCLUDED.content, size_bytes=EXCLUDED.size_bytes, updated_at=EXCLUDED.updated_at
                """,
                f"e2e-shot-{sid[:8]}",
                sid,
                len(png),
                png,
                "2026-08-02T00:00:00+00:00",
            )
            r = await client.get(f"{API}/api/sessions/{sid}/screenshot/latest.png")
            if r.status_code != 200 or r.content[:8] != b"\x89PNG\r\n\x1a\n":
                fail(f"screenshot API {r.status_code} len={len(r.content)}")
            else:
                ok("GET /screenshot serves Postgres BYTEA (not disk-only)")

            # 4) Settings GET (UI path) matches Postgres
            r = await client.get(f"{API}/api/settings")
            s = r.json()
            if s.get("ui_theme") != "ocean" or s.get("application_url") != app_url:
                fail(f"GET settings not from Postgres: theme={s.get('ui_theme')} url={s.get('application_url')}")
            else:
                ok("GET /api/settings matches Postgres")

            # 5) UI proxy (if up) also hits same API
            try:
                ur = await client.get(f"{UI}/api/settings", timeout=5.0)
                if ur.status_code == 200 and ur.json().get("ui_theme") == "ocean":
                    ok(f"UI proxy {UI}/api/settings → Postgres values")
                else:
                    fail(f"UI proxy settings unexpected {ur.status_code}")
            except Exception as exc:
                fail(f"UI proxy not reachable at {UI}: {exc}")

            # 6) Sessions list from API equals Postgres count sample
            r = await client.get(
                f"{API}/api/sessions",
                params={"project_id": agent_project_id},
            )
            api_ids = {x["id"] for x in r.json()}
            if sid not in api_ids:
                fail("created session missing from GET /sessions?project_id=")
            else:
                ok("GET /sessions?project_id= includes Postgres session")

            # Cleanup test session
            await client.delete(f"{API}/api/sessions/{sid}")
            gone = await conn.fetchval("SELECT count(*) FROM sessions WHERE id=$1", sid)
            blobs_left = await conn.fetchval(
                "SELECT count(*) FROM session_blobs WHERE session_id=$1", sid
            )
            if int(gone or 0) != 0 or int(blobs_left or 0) != 0:
                fail(f"cleanup incomplete sessions={gone} blobs={blobs_left}")
            else:
                ok("DELETE session cascades Postgres blobs")

        finally:
            await conn.close()

    print()
    if FAILS:
        print(f"RESULT: FAILED ({len(FAILS)} issue(s))")
        for f in FAILS:
            print(f"  - {f}")
        return 1
    print("RESULT: ALL PASSED — storage/serving is Postgres (no SQLite)")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
