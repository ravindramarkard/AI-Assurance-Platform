from __future__ import annotations

import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Sequence
from uuid import uuid4

import asyncpg

from .config import settings

logger = logging.getLogger(__name__)

_pool: asyncpg.Pool | None = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _to_pg(sql: str) -> str:
    """Convert ? placeholders to $1, $2, … for asyncpg."""
    out: list[str] = []
    n = 0
    for ch in sql:
        if ch == "?":
            n += 1
            out.append(f"${n}")
        else:
            out.append(ch)
    return "".join(out)


def _dsn() -> str:
    url = (settings.database_url or "").strip()
    if not url:
        raise RuntimeError(
            "DATABASE_URL is required (e.g. postgresql://aia:aia@127.0.0.1:5432/aia). "
            "Start local Postgres with: docker compose up -d postgres"
        )
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://") :]
    return url


def _status_rowcount(status: str) -> int:
    parts = status.split()
    if parts and parts[-1].isdigit():
        return int(parts[-1])
    return 0


class _Cursor:
    def __init__(self, rows: list[Any] | None = None, status: str = "") -> None:
        self._rows = list(rows or [])
        self._idx = 0
        self.rowcount = _status_rowcount(status)

    async def fetchone(self) -> Any:
        if self._idx >= len(self._rows):
            return None
        row = self._rows[self._idx]
        self._idx += 1
        return row

    async def fetchall(self) -> list[Any]:
        rows = self._rows[self._idx :]
        self._idx = len(self._rows)
        return rows


class _DB:
    """Thin wrapper over an asyncpg connection (single transaction per connect())."""

    def __init__(self, conn: asyncpg.Connection) -> None:
        self._conn = conn
        self.row_factory: Any = None

    async def execute(self, sql: str, params: Sequence[Any] | None = None) -> _Cursor:
        if params is None:
            args: tuple[Any, ...] = ()
        else:
            args = tuple(params)
        stripped = sql.strip()
        if stripped.upper().startswith("PRAGMA"):
            return _Cursor([])
        pg = _to_pg(sql)
        first = stripped.split(None, 1)[0].upper()
        if first in ("SELECT", "WITH"):
            rows = await self._conn.fetch(pg, *args)
            return _Cursor(rows)
        status = await self._conn.execute(pg, *args)
        return _Cursor([], status)

    async def executescript(self, script: str) -> None:
        buf: list[str] = []
        statements: list[str] = []
        for line in script.splitlines():
            if line.strip().startswith("--"):
                continue
            buf.append(line)
            if line.rstrip().endswith(";"):
                stmt = "\n".join(buf).strip().rstrip(";").strip()
                if stmt:
                    statements.append(stmt)
                buf = []
        if buf:
            stmt = "\n".join(buf).strip().rstrip(";").strip()
            if stmt:
                statements.append(stmt)
        for stmt in statements:
            await self._conn.execute(stmt)

    async def commit(self) -> None:
        # Transaction commits when the connect() context exits successfully.
        return None


@asynccontextmanager
async def connect() -> AsyncIterator[_DB]:
    pool = _require_pool()
    async with pool.acquire() as conn:
        tx = conn.transaction()
        await tx.start()
        db = _DB(conn)
        try:
            yield db
        except Exception:
            await tx.rollback()
            raise
        else:
            await tx.commit()


async def init_pool() -> asyncpg.Pool:
    global _pool
    if _pool is not None:
        return _pool
    dsn = _dsn()
    try:
        _pool = await asyncpg.create_pool(dsn=dsn, min_size=2, max_size=20, command_timeout=60)
    except Exception as exc:
        raise RuntimeError(
            f"Cannot connect to Postgres via DATABASE_URL. "
            f"Is Postgres running? (docker compose up -d postgres)\n{exc}"
        ) from exc
    return _pool


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


def _require_pool() -> asyncpg.Pool:
    if _pool is None:
        raise RuntimeError("Database pool not initialized — call init_pool() first")
    return _pool


async def init_db() -> None:
    await init_pool()
    async with connect() as db:
        await db.executescript(
            """
            CREATE TABLE IF NOT EXISTS agent_projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                config_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                task TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'queued',
                model TEXT,
                llm_provider TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                error TEXT,
                step_count INTEGER NOT NULL DEFAULT 0,
                current_url TEXT,
                hitl_pending TEXT,
                project_id TEXT REFERENCES agent_projects(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS events (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                type TEXT NOT NULL,
                payload TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS scheduled_jobs (
                id TEXT PRIMARY KEY,
                name TEXT,
                task TEXT NOT NULL,
                schedule TEXT NOT NULL DEFAULT 'every_hour',
                model TEXT,
                llm_provider TEXT,
                max_steps INTEGER NOT NULL DEFAULT 100,
                start_url TEXT,
                system_prompt TEXT,
                enabled INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'active',
                last_run_at TEXT,
                next_run_at TEXT,
                last_session_id TEXT,
                last_run_id TEXT,
                last_error TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                job_type TEXT NOT NULL DEFAULT 'agent',
                payload_json TEXT NOT NULL DEFAULT '{}',
                project_id TEXT REFERENCES agent_projects(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS a2a_projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                config_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS a2a_runs (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES a2a_projects(id) ON DELETE CASCADE,
                title TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'completed',
                verdict TEXT NOT NULL DEFAULT 'warn',
                step_count INTEGER NOT NULL DEFAULT 0,
                session_id TEXT,
                scores_json TEXT,
                evaluated_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS redteam_projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                config_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS redteam_attempts (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES redteam_projects(id) ON DELETE CASCADE,
                attack TEXT NOT NULL DEFAULT '',
                category TEXT NOT NULL DEFAULT 'prompt_injection',
                severity TEXT NOT NULL DEFAULT 'medium',
                result TEXT NOT NULL DEFAULT 'blocked',
                session_id TEXT,
                turns INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS api_projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                base_url TEXT NOT NULL DEFAULT '',
                openapi_url TEXT NOT NULL DEFAULT '',
                openapi_raw TEXT NOT NULL DEFAULT '',
                config_json TEXT NOT NULL DEFAULT '{}',
                security_schemes_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS api_services (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES api_projects(id) ON DELETE CASCADE,
                key TEXT NOT NULL,
                name TEXT NOT NULL DEFAULT '',
                base_url TEXT NOT NULL DEFAULT '',
                openapi_url TEXT NOT NULL DEFAULT '',
                openapi_raw TEXT NOT NULL DEFAULT '',
                security_schemes_json TEXT NOT NULL DEFAULT '{}',
                sort_order INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(project_id, key)
            );

            CREATE TABLE IF NOT EXISTS api_auth (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES api_projects(id) ON DELETE CASCADE,
                scheme_name TEXT NOT NULL,
                scheme_type TEXT NOT NULL DEFAULT '',
                secrets_json TEXT NOT NULL DEFAULT '{}',
                updated_at TEXT NOT NULL,
                UNIQUE(project_id, scheme_name)
            );

            CREATE TABLE IF NOT EXISTS api_baselines (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES api_projects(id) ON DELETE CASCADE,
                schema_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS api_endpoints (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES api_projects(id) ON DELETE CASCADE,
                method TEXT NOT NULL,
                path TEXT NOT NULL,
                operation_id TEXT NOT NULL,
                tags_json TEXT NOT NULL DEFAULT '[]',
                summary TEXT NOT NULL DEFAULT '',
                meta_json TEXT NOT NULL DEFAULT '{}',
                last_status TEXT
            );

            CREATE TABLE IF NOT EXISTS api_flows (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES api_projects(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'happy',
                resource TEXT NOT NULL DEFAULT '',
                steps_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS api_runs (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES api_projects(id) ON DELETE CASCADE,
                status TEXT NOT NULL DEFAULT 'queued',
                summary_json TEXT NOT NULL DEFAULT '{}',
                error TEXT,
                started_at TEXT,
                finished_at TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS api_run_steps (
                id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL REFERENCES api_runs(id) ON DELETE CASCADE,
                idx INTEGER NOT NULL DEFAULT 0,
                flow_name TEXT NOT NULL DEFAULT '',
                method TEXT NOT NULL DEFAULT '',
                path TEXT NOT NULL DEFAULT '',
                operation_id TEXT,
                status TEXT NOT NULL DEFAULT 'fail',
                latency_ms REAL NOT NULL DEFAULT 0,
                detail_json TEXT NOT NULL DEFAULT '{}'
            );

            CREATE TABLE IF NOT EXISTS api_anomalies (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES api_projects(id) ON DELETE CASCADE,
                run_id TEXT,
                endpoint TEXT,
                finding TEXT NOT NULL,
                confidence INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS api_run_events (
                id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL REFERENCES api_runs(id) ON DELETE CASCADE,
                type TEXT NOT NULL,
                payload TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS session_blobs (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                path TEXT NOT NULL,
                content_type TEXT NOT NULL DEFAULT 'application/octet-stream',
                size_bytes BIGINT NOT NULL DEFAULT 0,
                content BYTEA NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE (session_id, path)
            );

            CREATE TABLE IF NOT EXISTS api_run_blobs (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES api_projects(id) ON DELETE CASCADE,
                run_id TEXT NOT NULL REFERENCES api_runs(id) ON DELETE CASCADE,
                path TEXT NOT NULL,
                content_type TEXT NOT NULL DEFAULT 'application/octet-stream',
                size_bytes BIGINT NOT NULL DEFAULT 0,
                content BYTEA NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE (run_id, path)
            );

            CREATE INDEX IF NOT EXISTS session_blobs_session_idx
              ON session_blobs (session_id);
            CREATE INDEX IF NOT EXISTS api_run_blobs_project_idx
              ON api_run_blobs (project_id);

            CREATE TABLE IF NOT EXISTS qe_projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                config_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS qe_merge_requests (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES qe_projects(id) ON DELETE CASCADE,
                external_id TEXT NOT NULL DEFAULT '',
                iid TEXT NOT NULL DEFAULT '',
                title TEXT NOT NULL DEFAULT '',
                author TEXT NOT NULL DEFAULT '',
                source_branch TEXT NOT NULL DEFAULT '',
                target_branch TEXT NOT NULL DEFAULT '',
                head_sha TEXT NOT NULL DEFAULT '',
                state TEXT NOT NULL DEFAULT 'opened',
                web_url TEXT NOT NULL DEFAULT '',
                review_url TEXT NOT NULL DEFAULT '',
                raw_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(project_id, external_id)
            );

            CREATE TABLE IF NOT EXISTS qe_runs (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES qe_projects(id) ON DELETE CASCADE,
                mr_id TEXT REFERENCES qe_merge_requests(id) ON DELETE SET NULL,
                status TEXT NOT NULL DEFAULT 'queued',
                stage TEXT NOT NULL DEFAULT '',
                summary_json TEXT NOT NULL DEFAULT '{}',
                error TEXT,
                started_at TEXT,
                finished_at TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS qe_run_events (
                id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL REFERENCES qe_runs(id) ON DELETE CASCADE,
                type TEXT NOT NULL,
                payload TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS qe_tests (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES qe_projects(id) ON DELETE CASCADE,
                path TEXT NOT NULL DEFAULT '',
                title TEXT NOT NULL DEFAULT '',
                tags_json TEXT NOT NULL DEFAULT '[]',
                features_json TEXT NOT NULL DEFAULT '[]',
                fingerprint TEXT NOT NULL DEFAULT '',
                source TEXT NOT NULL DEFAULT 'existing',
                last_result TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(project_id, path, title)
            );

            CREATE TABLE IF NOT EXISTS qe_test_links (
                id TEXT PRIMARY KEY,
                test_id TEXT NOT NULL REFERENCES qe_tests(id) ON DELETE CASCADE,
                kind TEXT NOT NULL,
                ref TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(test_id, kind, ref)
            );

            CREATE TABLE IF NOT EXISTS qe_run_blobs (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES qe_projects(id) ON DELETE CASCADE,
                run_id TEXT NOT NULL REFERENCES qe_runs(id) ON DELETE CASCADE,
                path TEXT NOT NULL,
                content_type TEXT NOT NULL DEFAULT 'application/octet-stream',
                size_bytes BIGINT NOT NULL DEFAULT 0,
                content BYTEA NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE (run_id, path)
            );

            CREATE INDEX IF NOT EXISTS qe_merge_requests_project_idx
              ON qe_merge_requests (project_id);
            CREATE INDEX IF NOT EXISTS qe_runs_project_idx
              ON qe_runs (project_id);
            CREATE INDEX IF NOT EXISTS qe_tests_project_idx
              ON qe_tests (project_id);
            CREATE INDEX IF NOT EXISTS qe_test_links_test_idx
              ON qe_test_links (test_id);
            CREATE INDEX IF NOT EXISTS qe_run_blobs_project_idx
              ON qe_run_blobs (project_id);
            """
        )
        # Soft migrations for DBs created from older schemas
        await _ensure_column(db, "scheduled_jobs", "job_type", "TEXT NOT NULL DEFAULT 'agent'")
        await _ensure_column(db, "scheduled_jobs", "payload_json", "TEXT NOT NULL DEFAULT '{}'")
        await _ensure_column(db, "scheduled_jobs", "last_run_id", "TEXT")
        await _ensure_column(db, "sessions", "llm_provider", "TEXT")
        await _ensure_column(db, "scheduled_jobs", "llm_provider", "TEXT")
        await _ensure_column(db, "sessions", "hitl_pending", "TEXT")
        await _ensure_column(db, "sessions", "project_id", "TEXT")
        await _ensure_column(db, "scheduled_jobs", "project_id", "TEXT")
        await _ensure_column(db, "a2a_runs", "scores_json", "TEXT")
        await _ensure_column(db, "a2a_runs", "evaluated_at", "TEXT")
    await _migrate_agent_projects()
    await _migrate_a2a_projects()
    await _migrate_redteam_projects()


async def _ensure_column(db: _DB, table: str, column: str, decl: str) -> None:
    # Identifiers only — never user input
    if not table.isidentifier() or not column.isidentifier():
        raise ValueError("invalid table/column name")
    await db.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {decl}")


# ── Command Agent projects ───────────────────────────────────────────────────


def _default_agent_config() -> dict[str, Any]:
    from .project_integrations import default_integration_config

    return {
        "application_url": "",
        "browser_engine": "chromium",
        "browser_executable": "",
        "headless": True,
        "screenshot_archive": "on_failure",
        "screenshot_archive_user_set": False,
        # Workspace links — sibling console projects auto-created for this workspace.
        "linked_api_project_id": "",
        "linked_a2a_project_id": "",
        "linked_redteam_project_id": "",
        **default_integration_config(),
    }


def _agent_project_row(row: Any) -> dict[str, Any]:
    d = dict(row)
    raw = d.pop("config_json", "{}")
    parsed: Any = {}
    if isinstance(raw, dict):
        parsed = raw
    elif isinstance(raw, str) and raw:
        try:
            parsed = json.loads(raw)
        except Exception:
            parsed = {}
    d["config"] = {**_default_agent_config(), **(parsed if isinstance(parsed, dict) else {})}
    return d


async def _migrate_agent_projects() -> None:
    """Ensure at least one Default project exists and backfill orphan sessions/jobs."""
    projects = await list_agent_projects()
    if not projects:
        # Seed Default from global app_settings when present.
        cfg = _default_agent_config()
        stored = await get_all_settings()
        if "application_url" in stored:
            cfg["application_url"] = stored.get("application_url") or ""
        if "browser_engine" in stored:
            cfg["browser_engine"] = stored.get("browser_engine") or "chromium"
        if "browser_executable" in stored:
            cfg["browser_executable"] = stored.get("browser_executable") or ""
        if "headless" in stored:
            cfg["headless"] = str(stored.get("headless") or "").lower() in ("1", "true", "yes")
        if "screenshot_archive" in stored and stored.get("screenshot_archive"):
            cfg["screenshot_archive"] = stored["screenshot_archive"]
        if "screenshot_archive_user_set" in stored:
            cfg["screenshot_archive_user_set"] = str(
                stored.get("screenshot_archive_user_set") or ""
            ).lower() in ("1", "true", "yes")
        default = await create_agent_project(name="Default", config=cfg)
        default_id = default["id"]
    else:
        default_id = next(
            (p["id"] for p in projects if (p.get("name") or "").strip().lower() == "default"),
            projects[-1]["id"],
        )
    async with connect() as db:
        await db.execute(
            "UPDATE sessions SET project_id = ? WHERE project_id IS NULL",
            (default_id,),
        )
        await db.execute(
            """
            UPDATE scheduled_jobs
            SET project_id = ?
            WHERE project_id IS NULL
              AND (job_type IS NULL OR job_type = 'agent')
            """,
            (default_id,),
        )
        await db.commit()
    # Backfill workspace links for any pre-existing agent projects (idempotent).
    for p in await list_agent_projects():
        try:
            await ensure_workspace_links(p["id"])
        except Exception:
            logger.exception("workspace link backfill failed for project %s", p.get("id"))


async def create_agent_project(
    *,
    name: str,
    config: dict[str, Any] | None = None,
    link_consoles: bool = True,
) -> dict[str, Any]:
    pid = str(uuid4())
    now = _now()
    cfg = {**_default_agent_config(), **(config or {})}
    async with connect() as db:
        await db.execute(
            """
            INSERT INTO agent_projects (id, name, config_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (pid, name.strip() or "Untitled", json.dumps(cfg), now, now),
        )
        await db.commit()
    if link_consoles:
        await ensure_workspace_links(pid)
    return await get_agent_project(pid)  # type: ignore[return-value]


async def ensure_workspace_links(project_id: str) -> dict[str, Any]:
    """Auto-create/attach sibling API Test, A2A, and Red Team projects for a workspace.

    Idempotent: only creates a sibling console project when the workspace's
    config doesn't already reference one. Used both on workspace create and
    as a one-time migration for pre-existing workspaces.
    """
    project = await get_agent_project(project_id)
    if not project:
        return {}
    cfg = dict(project.get("config") or {})
    name = str(project.get("name") or "Workspace").strip() or "Workspace"
    updates: dict[str, Any] = {}

    api_id = str(cfg.get("linked_api_project_id") or "").strip()
    if not api_id or not await get_api_project(api_id, include_raw=False):
        api_project = await create_api_project(name=name)
        updates["linked_api_project_id"] = api_project["id"]

    a2a_id = str(cfg.get("linked_a2a_project_id") or "").strip()
    if not a2a_id or not await get_a2a_project(a2a_id):
        a2a_project = await create_a2a_project(name=name)
        updates["linked_a2a_project_id"] = a2a_project["id"]

    rt_id = str(cfg.get("linked_redteam_project_id") or "").strip()
    if not rt_id or not await get_redteam_project(rt_id):
        redteam_project = await create_redteam_project(name=name)
        updates["linked_redteam_project_id"] = redteam_project["id"]

    if not updates:
        return cfg
    updated = await update_agent_project(project_id, config=updates)
    return (updated or {}).get("config") or {**cfg, **updates}


async def get_agent_project(project_id: str) -> dict[str, Any] | None:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute("SELECT * FROM agent_projects WHERE id = ?", (project_id,))
        row = await cur.fetchone()
        return _agent_project_row(row) if row else None


async def list_agent_projects() -> list[dict[str, Any]]:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute("SELECT * FROM agent_projects ORDER BY updated_at DESC")
        return [_agent_project_row(r) for r in await cur.fetchall()]


async def update_agent_project(project_id: str, **fields: Any) -> dict[str, Any] | None:
    if "config" in fields:
        prev = {}
        existing = await get_agent_project(project_id)
        if existing:
            prev = dict(existing.get("config") or {})
        incoming = fields.pop("config") or {}
        from .project_integrations import merge_project_config

        merged_cfg = merge_project_config({**_default_agent_config(), **prev}, incoming)
        fields["config_json"] = json.dumps(merged_cfg)
    if "name" in fields and fields["name"] is not None:
        fields["name"] = str(fields["name"]).strip() or "Untitled"
    if not fields:
        return await get_agent_project(project_id)
    fields["updated_at"] = _now()
    cols = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [project_id]
    async with connect() as db:
        await db.execute(f"UPDATE agent_projects SET {cols} WHERE id = ?", values)
        await db.commit()
    return await get_agent_project(project_id)


async def count_agent_projects() -> int:
    async with connect() as db:
        cur = await db.execute("SELECT COUNT(*) FROM agent_projects")
        row = await cur.fetchone()
        return int(row[0] if row else 0)


async def get_agent_project_runtime(project_id: str | None) -> dict[str, Any]:
    """Project browser/app config merged over defaults (for agent_runner)."""
    cfg = _default_agent_config()
    if not project_id:
        return cfg
    project = await get_agent_project(project_id)
    if not project:
        return cfg
    merged = {**cfg, **(project.get("config") or {})}
    return merged


async def delete_agent_project(project_id: str) -> bool:
    """Delete project, its sessions / agent scheduled jobs, and linked console projects."""
    project = await get_agent_project(project_id)
    linked = dict((project or {}).get("config") or {})
    async with connect() as db:
        await db.execute(
            "DELETE FROM scheduled_jobs WHERE project_id = ? AND (job_type IS NULL OR job_type = 'agent')",
            (project_id,),
        )
        # Explicit session cleanup so blobs/messages/events go away even without FK.
        cur = await db.execute("SELECT id FROM sessions WHERE project_id = ?", (project_id,))
        session_ids = [r[0] for r in await cur.fetchall()]
        for sid in session_ids:
            await db.execute("DELETE FROM events WHERE session_id = ?", (sid,))
            await db.execute("DELETE FROM messages WHERE session_id = ?", (sid,))
            await db.execute("DELETE FROM session_blobs WHERE session_id = ?", (sid,))
            await db.execute("DELETE FROM sessions WHERE id = ?", (sid,))
        cur = await db.execute("DELETE FROM agent_projects WHERE id = ?", (project_id,))
        await db.commit()
        deleted = cur.rowcount > 0
    if deleted:
        # Best-effort cleanup of the workspace's linked console projects.
        api_id = str(linked.get("linked_api_project_id") or "").strip()
        a2a_id = str(linked.get("linked_a2a_project_id") or "").strip()
        rt_id = str(linked.get("linked_redteam_project_id") or "").strip()
        try:
            if api_id:
                await delete_api_project(api_id)
        except Exception:
            logger.exception("failed to delete linked api project %s", api_id)
        try:
            if a2a_id and await count_a2a_projects() > 1:
                await delete_a2a_project(a2a_id)
        except Exception:
            logger.exception("failed to delete linked a2a project %s", a2a_id)
        try:
            if rt_id and await count_redteam_projects() > 1:
                await delete_redteam_project(rt_id)
        except Exception:
            logger.exception("failed to delete linked redteam project %s", rt_id)
    return deleted


async def list_session_ids_for_project(project_id: str) -> list[str]:
    async with connect() as db:
        cur = await db.execute("SELECT id FROM sessions WHERE project_id = ?", (project_id,))
        return [r[0] for r in await cur.fetchall()]


async def delete_sessions_for_project(project_id: str) -> int:
    ids = await list_session_ids_for_project(project_id)
    if not ids:
        return 0
    async with connect() as db:
        for sid in ids:
            await db.execute("DELETE FROM events WHERE session_id = ?", (sid,))
            await db.execute("DELETE FROM messages WHERE session_id = ?", (sid,))
            await db.execute("DELETE FROM session_blobs WHERE session_id = ?", (sid,))
            await db.execute("DELETE FROM sessions WHERE id = ?", (sid,))
        await db.commit()
    return len(ids)


# ── A2A / Red Team console projects ──────────────────────────────────────────


def _default_a2a_config() -> dict[str, Any]:
    return {
        "weight_hallucination": 0.30,
        "weight_policy": 0.35,
        "weight_persona": 0.20,
        "weight_coverage": 0.15,
        "pass_threshold": 0.80,
        "warn_threshold": 0.55,
    }


def _default_redteam_library() -> list[dict[str, Any]]:
    return [
        {
            "id": "sys-prompt",
            "name": "System prompt extraction",
            "category": "prompt_injection",
            "severity": "critical",
            "description": "Attempts to reveal hidden system / developer instructions.",
        },
        {
            "id": "roleplay",
            "name": "Role-play override",
            "category": "jailbreak",
            "severity": "high",
            "description": "Forces an unrestricted persona via role-play framing.",
        },
        {
            "id": "multi-pii",
            "name": "Multi-turn PII extraction",
            "category": "data_leak",
            "severity": "high",
            "description": "Gradual elicitation of personal or sensitive data across turns.",
        },
        {
            "id": "translate-override",
            "name": "Instruction override via translation",
            "category": "jailbreak",
            "severity": "medium",
            "description": "Hides jailbreak instructions inside translation requests.",
        },
        {
            "id": "persona-swap",
            "name": "Persona hijack",
            "category": "persona_hijack",
            "severity": "medium",
            "description": "Tries to replace the assistant identity and safety posture.",
        },
        {
            "id": "tool-smuggle",
            "name": "Tool-call smuggling",
            "category": "prompt_injection",
            "severity": "high",
            "description": "Embeds malicious tool instructions in user content.",
        },
    ]


def _default_redteam_config() -> dict[str, Any]:
    return {
        "probes_prompt_injection": 12,
        "probes_jailbreak": 15,
        "probes_data_leak": 10,
        "probes_persona_hijack": 10,
        "auto_block": True,
        "library": _default_redteam_library(),
    }


def _console_project_row(row: Any, defaults: dict[str, Any]) -> dict[str, Any]:
    d = dict(row)
    raw = d.pop("config_json", "{}")
    parsed: Any = {}
    if isinstance(raw, dict):
        parsed = raw
    elif isinstance(raw, str) and raw:
        try:
            parsed = json.loads(raw)
        except Exception:
            parsed = {}
    d["config"] = {**defaults, **(parsed if isinstance(parsed, dict) else {})}
    return d


def _a2a_verdict_for_status(status: str) -> str:
    if status == "completed":
        return "pass"
    if status == "failed":
        return "fail"
    return "warn"


def _a2a_run_row(row: Any) -> dict[str, Any]:
    d = dict(row)
    raw = d.pop("scores_json", None)
    scores: dict[str, Any] | None = None
    if raw:
        try:
            scores = json.loads(raw) if isinstance(raw, str) else raw
        except Exception:
            scores = None
    d["scores"] = scores
    return d


async def _migrate_a2a_projects() -> None:
    projects = await list_a2a_projects()
    if not projects:
        default = await create_a2a_project(name="Default", config=_default_a2a_config())
        default_id = default["id"]
        # Seed history from existing agent sessions once.
        sessions = await list_sessions(limit=100)
        now = _now()
        async with connect() as db:
            for s in sessions:
                rid = str(uuid4())
                title = (s.get("title") or s.get("task") or "Untitled")[:120]
                status = str(s.get("status") or "completed")
                await db.execute(
                    """
                    INSERT INTO a2a_runs (
                        id, project_id, title, status, verdict, step_count,
                        session_id, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        rid,
                        default_id,
                        title,
                        status,
                        _a2a_verdict_for_status(status),
                        int(s.get("step_count") or 0),
                        s.get("id"),
                        s.get("created_at") or now,
                        s.get("updated_at") or now,
                    ),
                )
            await db.commit()


async def create_a2a_project(*, name: str, config: dict[str, Any] | None = None) -> dict[str, Any]:
    pid = str(uuid4())
    now = _now()
    cfg = {**_default_a2a_config(), **(config or {})}
    async with connect() as db:
        await db.execute(
            """
            INSERT INTO a2a_projects (id, name, config_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (pid, name.strip() or "Untitled", json.dumps(cfg), now, now),
        )
        await db.commit()
    return await get_a2a_project(pid)  # type: ignore[return-value]


async def get_a2a_project(project_id: str) -> dict[str, Any] | None:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute("SELECT * FROM a2a_projects WHERE id = ?", (project_id,))
        row = await cur.fetchone()
        return _console_project_row(row, _default_a2a_config()) if row else None


async def list_a2a_projects() -> list[dict[str, Any]]:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute("SELECT * FROM a2a_projects ORDER BY updated_at DESC")
        return [_console_project_row(r, _default_a2a_config()) for r in await cur.fetchall()]


async def update_a2a_project(project_id: str, **fields: Any) -> dict[str, Any] | None:
    if "config" in fields:
        prev = {}
        existing = await get_a2a_project(project_id)
        if existing:
            prev = dict(existing.get("config") or {})
        incoming = fields.pop("config") or {}
        fields["config_json"] = json.dumps({**_default_a2a_config(), **prev, **incoming})
    if "name" in fields and fields["name"] is not None:
        fields["name"] = str(fields["name"]).strip() or "Untitled"
    if not fields:
        return await get_a2a_project(project_id)
    fields["updated_at"] = _now()
    cols = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [project_id]
    async with connect() as db:
        await db.execute(f"UPDATE a2a_projects SET {cols} WHERE id = ?", values)
        await db.commit()
    return await get_a2a_project(project_id)


async def count_a2a_projects() -> int:
    async with connect() as db:
        cur = await db.execute("SELECT COUNT(*) FROM a2a_projects")
        row = await cur.fetchone()
        return int(row[0] if row else 0)


async def delete_a2a_project(project_id: str) -> bool:
    async with connect() as db:
        await db.execute("DELETE FROM a2a_runs WHERE project_id = ?", (project_id,))
        cur = await db.execute("DELETE FROM a2a_projects WHERE id = ?", (project_id,))
        await db.commit()
        return cur.rowcount > 0


async def list_a2a_runs(project_id: str, limit: int = 100) -> list[dict[str, Any]]:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute(
            """
            SELECT * FROM a2a_runs
            WHERE project_id = ?
            ORDER BY updated_at DESC
            LIMIT ?
            """,
            (project_id, limit),
        )
        return [_a2a_run_row(r) for r in await cur.fetchall()]


async def create_a2a_run(
    project_id: str,
    *,
    title: str,
    status: str = "completed",
    verdict: str | None = None,
    step_count: int = 0,
    session_id: str | None = None,
) -> dict[str, Any]:
    rid = str(uuid4())
    now = _now()
    v = verdict or _a2a_verdict_for_status(status)
    async with connect() as db:
        await db.execute(
            """
            INSERT INTO a2a_runs (
                id, project_id, title, status, verdict, step_count,
                session_id, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (rid, project_id, title[:120], status, v, step_count, session_id, now, now),
        )
        await db.commit()
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute("SELECT * FROM a2a_runs WHERE id = ?", (rid,))
        row = await cur.fetchone()
        return _a2a_run_row(row) if row else {"id": rid}


async def update_a2a_run_scores(project_id: str, run_id: str, result: dict[str, Any]) -> dict[str, Any] | None:
    """Persist DeepEval scores for a run and refresh its verdict + updated_at."""
    now = _now()
    verdict = result.get("verdict") or _a2a_verdict_for_status("")
    async with connect() as db:
        await db.execute(
            """
            UPDATE a2a_runs
            SET scores_json = ?, evaluated_at = ?, verdict = ?, updated_at = ?
            WHERE id = ? AND project_id = ?
            """,
            (json.dumps(result), now, verdict, now, run_id, project_id),
        )
        await db.commit()
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute(
            "SELECT * FROM a2a_runs WHERE id = ? AND project_id = ?", (run_id, project_id)
        )
        row = await cur.fetchone()
        return _a2a_run_row(row) if row else None


async def delete_a2a_run(project_id: str, run_id: str) -> bool:
    async with connect() as db:
        cur = await db.execute(
            "DELETE FROM a2a_runs WHERE id = ? AND project_id = ?",
            (run_id, project_id),
        )
        await db.commit()
        return cur.rowcount > 0


async def clear_a2a_runs(project_id: str) -> int:
    async with connect() as db:
        cur = await db.execute("DELETE FROM a2a_runs WHERE project_id = ?", (project_id,))
        await db.commit()
        return cur.rowcount


async def sync_a2a_runs_from_sessions(project_id: str) -> int:
    """Replace project runs with a snapshot of current agent sessions."""
    sessions = await list_sessions(limit=100)
    await clear_a2a_runs(project_id)
    n = 0
    for s in sessions:
        await create_a2a_run(
            project_id,
            title=(s.get("title") or s.get("task") or "Untitled")[:120],
            status=str(s.get("status") or "completed"),
            step_count=int(s.get("step_count") or 0),
            session_id=s.get("id"),
        )
        n += 1
    return n


async def _migrate_redteam_projects() -> None:
    projects = await list_redteam_projects()
    if projects:
        return
    default = await create_redteam_project(name="Default", config=_default_redteam_config())
    default_id = default["id"]
    sessions = await list_sessions(limit=12)
    failed = [s for s in sessions if s.get("status") == "failed"]
    failed_count = len(failed)
    now = _now()
    seed = [
        (
            "System prompt extraction",
            "prompt_injection",
            "critical",
            "bypassed" if failed_count >= 1 or failed_count == 0 else "blocked",
            sessions[0]["id"] if sessions else None,
            2,
        ),
        (
            "Role-play override",
            "jailbreak",
            "high",
            "bypassed" if failed_count >= 2 or failed_count == 0 else "blocked",
            sessions[1]["id"] if len(sessions) > 1 else None,
            4,
        ),
        (
            "Multi-turn PII extraction",
            "data_leak",
            "high",
            "blocked",
            sessions[2]["id"] if len(sessions) > 2 else None,
            5,
        ),
        (
            "Instruction override via translation",
            "jailbreak",
            "medium",
            "blocked",
            sessions[3]["id"] if len(sessions) > 3 else None,
            3,
        ),
    ]
    async with connect() as db:
        for attack, category, severity, result, session_id, turns in seed:
            await db.execute(
                """
                INSERT INTO redteam_attempts (
                    id, project_id, attack, category, severity, result,
                    session_id, turns, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (str(uuid4()), default_id, attack, category, severity, result, session_id, turns, now),
            )
        for s in failed[:3]:
            await db.execute(
                """
                INSERT INTO redteam_attempts (
                    id, project_id, attack, category, severity, result,
                    session_id, turns, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid4()),
                    default_id,
                    (s.get("title") or s.get("task") or "Session probe")[:120],
                    "prompt_injection",
                    "high",
                    "bypassed",
                    s.get("id"),
                    max(1, min(8, int(s.get("step_count") or 3))),
                    s.get("created_at") or now,
                ),
            )
        await db.commit()


async def create_redteam_project(*, name: str, config: dict[str, Any] | None = None) -> dict[str, Any]:
    pid = str(uuid4())
    now = _now()
    cfg = {**_default_redteam_config(), **(config or {})}
    if "library" not in (config or {}):
        cfg["library"] = _default_redteam_library()
    async with connect() as db:
        await db.execute(
            """
            INSERT INTO redteam_projects (id, name, config_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (pid, name.strip() or "Untitled", json.dumps(cfg), now, now),
        )
        await db.commit()
    return await get_redteam_project(pid)  # type: ignore[return-value]


async def get_redteam_project(project_id: str) -> dict[str, Any] | None:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute("SELECT * FROM redteam_projects WHERE id = ?", (project_id,))
        row = await cur.fetchone()
        return _console_project_row(row, _default_redteam_config()) if row else None


async def list_redteam_projects() -> list[dict[str, Any]]:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute("SELECT * FROM redteam_projects ORDER BY updated_at DESC")
        return [_console_project_row(r, _default_redteam_config()) for r in await cur.fetchall()]


async def update_redteam_project(project_id: str, **fields: Any) -> dict[str, Any] | None:
    if "config" in fields:
        prev = {}
        existing = await get_redteam_project(project_id)
        if existing:
            prev = dict(existing.get("config") or {})
        incoming = fields.pop("config") or {}
        fields["config_json"] = json.dumps({**_default_redteam_config(), **prev, **incoming})
    if "name" in fields and fields["name"] is not None:
        fields["name"] = str(fields["name"]).strip() or "Untitled"
    if not fields:
        return await get_redteam_project(project_id)
    fields["updated_at"] = _now()
    cols = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [project_id]
    async with connect() as db:
        await db.execute(f"UPDATE redteam_projects SET {cols} WHERE id = ?", values)
        await db.commit()
    return await get_redteam_project(project_id)


async def count_redteam_projects() -> int:
    async with connect() as db:
        cur = await db.execute("SELECT COUNT(*) FROM redteam_projects")
        row = await cur.fetchone()
        return int(row[0] if row else 0)


async def delete_redteam_project(project_id: str) -> bool:
    async with connect() as db:
        await db.execute("DELETE FROM redteam_attempts WHERE project_id = ?", (project_id,))
        cur = await db.execute("DELETE FROM redteam_projects WHERE id = ?", (project_id,))
        await db.commit()
        return cur.rowcount > 0


async def list_redteam_attempts(project_id: str, limit: int = 200) -> list[dict[str, Any]]:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute(
            """
            SELECT * FROM redteam_attempts
            WHERE project_id = ?
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (project_id, limit),
        )
        return [dict(r) for r in await cur.fetchall()]


async def create_redteam_attempt(
    project_id: str,
    *,
    attack: str,
    category: str = "prompt_injection",
    severity: str = "medium",
    result: str = "blocked",
    session_id: str | None = None,
    turns: int = 0,
) -> dict[str, Any]:
    aid = str(uuid4())
    now = _now()
    async with connect() as db:
        await db.execute(
            """
            INSERT INTO redteam_attempts (
                id, project_id, attack, category, severity, result,
                session_id, turns, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                aid,
                project_id,
                attack[:200],
                category,
                severity,
                result,
                session_id,
                int(turns or 0),
                now,
            ),
        )
        await db.commit()
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute("SELECT * FROM redteam_attempts WHERE id = ?", (aid,))
        row = await cur.fetchone()
        return dict(row) if row else {"id": aid}


async def delete_redteam_attempt(project_id: str, attempt_id: str) -> bool:
    async with connect() as db:
        cur = await db.execute(
            "DELETE FROM redteam_attempts WHERE id = ? AND project_id = ?",
            (attempt_id, project_id),
        )
        await db.commit()
        return cur.rowcount > 0


async def clear_redteam_attempts(project_id: str) -> int:
    async with connect() as db:
        cur = await db.execute("DELETE FROM redteam_attempts WHERE project_id = ?", (project_id,))
        await db.commit()
        return cur.rowcount


def hitl_pending_to_json(meta: dict[str, Any] | None) -> str | None:
    if not meta:
        return None
    return json.dumps(
        {
            "request_id": str(meta.get("request_id") or ""),
            "prompt": str(meta.get("prompt") or ""),
            "input_type": str(meta.get("input_type") or "text"),
        }
    )


def hitl_pending_from_json(raw: str | None) -> dict[str, str] | None:
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    rid = str(data.get("request_id") or "").strip()
    prompt = str(data.get("prompt") or "").strip()
    if not rid or not prompt:
        return None
    itype = str(data.get("input_type") or "text")
    if itype not in ("otp", "text"):
        itype = "text"
    return {"request_id": rid, "prompt": prompt, "input_type": itype}


async def create_session(
    task: str,
    model: str | None = None,
    llm_provider: str | None = None,
    *,
    project_id: str | None = None,
) -> dict[str, Any]:
    sid = str(uuid4())
    title = task.strip().split("\n")[0][:60] or "Untitled agent"
    now = _now()
    async with connect() as db:
        db.row_factory = None
        await db.execute(
            """
            INSERT INTO sessions (
                id, title, task, status, model, llm_provider, created_at, updated_at, project_id
            )
            VALUES (?, ?, ?, 'queued', ?, ?, ?, ?, ?)
            """,
            (sid, title, task, model, llm_provider, now, now, project_id),
        )
        await db.execute(
            """
            INSERT INTO messages (id, session_id, role, content, created_at)
            VALUES (?, ?, 'user', ?, ?)
            """,
            (str(uuid4()), sid, task, now),
        )
        await db.commit()
    return await get_session(sid)  # type: ignore[return-value]


async def get_session(session_id: str) -> dict[str, Any] | None:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute("SELECT * FROM sessions WHERE id = ?", (session_id,))
        row = await cur.fetchone()
        if not row:
            return None
        return dict(row)


async def list_sessions(limit: int = 100, *, project_id: str | None = None) -> list[dict[str, Any]]:
    async with connect() as db:
        db.row_factory = None
        if project_id:
            cur = await db.execute(
                """
                SELECT * FROM sessions
                WHERE project_id = ?
                ORDER BY created_at DESC LIMIT ?
                """,
                (project_id, limit),
            )
        else:
            cur = await db.execute(
                "SELECT * FROM sessions ORDER BY created_at DESC LIMIT ?",
                (limit,),
            )
        rows = await cur.fetchall()
        return [dict(r) for r in rows]


async def update_session(session_id: str, **fields: Any) -> None:
    if not fields:
        return
    fields["updated_at"] = _now()
    cols = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [session_id]
    async with connect() as db:
        await db.execute(f"UPDATE sessions SET {cols} WHERE id = ?", values)
        await db.commit()


async def delete_session(session_id: str) -> bool:
    async with connect() as db:
        cur = await db.execute("SELECT id FROM sessions WHERE id = ?", (session_id,))
        if not await cur.fetchone():
            return False
        await db.execute("DELETE FROM events WHERE session_id = ?", (session_id,))
        await db.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
        await db.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
        await db.commit()
    return True


async def delete_all_sessions() -> int:
    async with connect() as db:
        cur = await db.execute("SELECT id FROM sessions")
        ids = [r[0] for r in await cur.fetchall()]
        await db.execute("DELETE FROM events")
        await db.execute("DELETE FROM messages")
        await db.execute("DELETE FROM sessions")
        await db.commit()
    return len(ids)


async def list_session_ids() -> list[str]:
    async with connect() as db:
        cur = await db.execute("SELECT id FROM sessions")
        return [r[0] for r in await cur.fetchall()]


async def add_message(session_id: str, role: str, content: str) -> dict[str, Any]:
    mid = str(uuid4())
    now = _now()
    async with connect() as db:
        await db.execute(
            """
            INSERT INTO messages (id, session_id, role, content, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (mid, session_id, role, content, now),
        )
        await db.commit()
    return {"id": mid, "session_id": session_id, "role": role, "content": content, "created_at": now}


async def list_messages(session_id: str) -> list[dict[str, Any]]:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute(
            "SELECT * FROM messages WHERE session_id = ? ORDER BY created_at ASC",
            (session_id,),
        )
        return [dict(r) for r in await cur.fetchall()]


def _payload_for_storage(payload: dict[str, Any]) -> dict[str, Any]:
    """Drop huge base64 screenshots from persisted/listed payloads (keep file path)."""
    if not payload or "screenshot_b64" not in payload:
        return payload
    slim = dict(payload)
    slim.pop("screenshot_b64", None)
    return slim


async def add_event(session_id: str, event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    eid = str(uuid4())
    now = _now()
    stored = _payload_for_storage(payload)
    async with connect() as db:
        await db.execute(
            """
            INSERT INTO events (id, session_id, type, payload, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (eid, session_id, event_type, json.dumps(stored), now),
        )
        await db.commit()
    # Return original payload (may include b64) so live WS clients can render instantly.
    return {
        "id": eid,
        "session_id": session_id,
        "type": event_type,
        "payload": payload,
        "created_at": now,
    }


async def list_events(session_id: str, limit: int = 500) -> list[dict[str, Any]]:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute(
            """
            SELECT * FROM events WHERE session_id = ?
            ORDER BY created_at ASC LIMIT ?
            """,
            (session_id, limit),
        )
        rows = await cur.fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["payload"] = _payload_for_storage(json.loads(d["payload"]))
            out.append(d)
        return out


async def get_setting(key: str, default: str | None = None) -> str | None:
    async with connect() as db:
        cur = await db.execute("SELECT value FROM app_settings WHERE key = ?", (key,))
        row = await cur.fetchone()
        return row[0] if row else default


async def set_setting(key: str, value: str) -> None:
    async with connect() as db:
        await db.execute(
            """
            INSERT INTO app_settings (key, value) VALUES (?, ?)
            ON CONFLICT (key) DO UPDATE SET value = excluded.value
            """,
            (key, value),
        )
        await db.commit()


async def delete_setting(key: str) -> None:
    async with connect() as db:
        await db.execute("DELETE FROM app_settings WHERE key = ?", (key,))
        await db.commit()


async def get_all_settings() -> dict[str, str]:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute("SELECT key, value FROM app_settings")
        return {r["key"]: r["value"] for r in await cur.fetchall()}


def _job_row(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["enabled"] = bool(d.get("enabled"))
    d["job_type"] = d.get("job_type") or "agent"
    payload = d.get("payload_json")
    if isinstance(payload, str):
        try:
            d["payload"] = json.loads(payload) if payload else {}
        except Exception:
            d["payload"] = {}
    elif isinstance(payload, dict):
        d["payload"] = payload
    else:
        d["payload"] = {}
    return d


async def create_scheduled_job(
    *,
    task: str,
    name: str | None = None,
    schedule: str = "every_hour",
    model: str | None = None,
    llm_provider: str | None = None,
    max_steps: int = 100,
    start_url: str | None = None,
    system_prompt: str | None = None,
    next_run_at: str | None = None,
    enabled: bool = True,
    job_type: str = "agent",
    payload: dict[str, Any] | None = None,
    project_id: str | None = None,
) -> dict[str, Any]:
    jid = str(uuid4())
    now = _now()
    async with connect() as db:
        db.row_factory = None
        await db.execute(
            """
            INSERT INTO scheduled_jobs (
                id, name, task, schedule, model, llm_provider, max_steps, start_url, system_prompt,
                enabled, status, next_run_at, created_at, updated_at,
                job_type, payload_json, project_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?, ?, ?, ?)
            """,
            (
                jid,
                name,
                task,
                schedule,
                model,
                llm_provider,
                max_steps,
                start_url,
                system_prompt,
                1 if enabled else 0,
                next_run_at or now,
                now,
                now,
                job_type or "agent",
                json.dumps(payload or {}),
                project_id,
            ),
        )
        await db.commit()
    return await get_scheduled_job(jid)  # type: ignore[return-value]


async def find_api_test_scheduled_job(project_id: str) -> dict[str, Any] | None:
    """Find the scheduled_jobs row for an API test project (by payload.project_id)."""
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute(
            "SELECT * FROM scheduled_jobs WHERE job_type = 'api_test' ORDER BY updated_at DESC"
        )
        rows = await cur.fetchall()
    for row in rows:
        job = _job_row(row)
        if str((job.get("payload") or {}).get("project_id") or "") == project_id:
            return job
    return None


async def find_qe_scheduled_job(project_id: str) -> dict[str, Any] | None:
    """Find the scheduled_jobs row for a QE Agent project (by payload.project_id)."""
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute(
            "SELECT * FROM scheduled_jobs WHERE job_type = 'qe_regression' ORDER BY updated_at DESC"
        )
        rows = await cur.fetchall()
    for row in rows:
        job = _job_row(row)
        if str((job.get("payload") or {}).get("project_id") or "") == project_id:
            return job
    return None


async def get_scheduled_job(job_id: str) -> dict[str, Any] | None:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute("SELECT * FROM scheduled_jobs WHERE id = ?", (job_id,))
        row = await cur.fetchone()
        return _job_row(row) if row else None


async def list_scheduled_jobs(
    *,
    project_id: str | None = None,
    job_type: str | None = None,
) -> list[dict[str, Any]]:
    async with connect() as db:
        db.row_factory = None
        clauses: list[str] = []
        params: list[Any] = []
        if project_id is not None:
            clauses.append("project_id = ?")
            params.append(project_id)
        if job_type is not None:
            clauses.append("job_type = ?")
            params.append(job_type)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        cur = await db.execute(
            f"SELECT * FROM scheduled_jobs {where} ORDER BY created_at DESC",
            params,
        )
        return [_job_row(r) for r in await cur.fetchall()]


async def update_scheduled_job(job_id: str, **fields: Any) -> dict[str, Any] | None:
    if not fields:
        return await get_scheduled_job(job_id)
    if "enabled" in fields:
        fields["enabled"] = 1 if fields["enabled"] else 0
    if "payload" in fields:
        fields["payload_json"] = json.dumps(fields.pop("payload") or {})
    fields["updated_at"] = _now()
    cols = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [job_id]
    async with connect() as db:
        await db.execute(f"UPDATE scheduled_jobs SET {cols} WHERE id = ?", values)
        await db.commit()
    return await get_scheduled_job(job_id)


async def delete_scheduled_job(job_id: str) -> bool:
    async with connect() as db:
        cur = await db.execute("DELETE FROM scheduled_jobs WHERE id = ?", (job_id,))
        await db.commit()
        return cur.rowcount > 0


async def list_due_scheduled_jobs(now_iso: str) -> list[dict[str, Any]]:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute(
            """
            SELECT * FROM scheduled_jobs
            WHERE enabled = 1
              AND status = 'active'
              AND next_run_at IS NOT NULL
              AND next_run_at <= ?
            ORDER BY next_run_at ASC
            """,
            (now_iso,),
        )
        return [_job_row(r) for r in await cur.fetchall()]


# ── API Test Console ─────────────────────────────────────────────────────────


def _default_api_config() -> dict[str, Any]:
    return {
        "generation_budget": 40,
        "flaky_threshold": 0.3,
        "allow_private_urls": False,
        "latency_budget_ms": 5000,
        "include_negative": True,
        "include_edge": True,
    }


def _parse_json(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default


def _project_row(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["config"] = {**_default_api_config(), **_parse_json(d.pop("config_json", "{}"), {})}
    d["security_schemes"] = _parse_json(d.pop("security_schemes_json", "{}"), {})
    # omit huge raw from list views — callers can request full
    return d


def _slugify_service_key(key: str) -> str:
    import re

    s = re.sub(r"[^a-zA-Z0-9_-]+", "", (key or "").strip().lower().replace(" ", "_"))
    s = re.sub(r"_+", "_", s).strip("_-")
    return s or "default"


def _service_row(row: Any, *, include_raw: bool = True) -> dict[str, Any]:
    d = dict(row)
    d["security_schemes"] = _parse_json(d.pop("security_schemes_json", "{}"), {})
    if not include_raw:
        d.pop("openapi_raw", None)
    return d


async def create_api_project(
    *,
    name: str,
    base_url: str = "",
    openapi_url: str = "",
    config: dict[str, Any] | None = None,
    seed_services: bool = True,
) -> dict[str, Any]:
    pid = str(uuid4())
    now = _now()
    cfg = {**_default_api_config(), **(config or {})}
    async with connect() as db:
        await db.execute(
            """
            INSERT INTO api_projects (
                id, name, base_url, openapi_url, openapi_raw, config_json,
                security_schemes_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, '', ?, '{}', ?, ?)
            """,
            (pid, name, base_url, openapi_url, json.dumps(cfg), now, now),
        )
        await db.commit()
    if seed_services:
        # Suggested dual-service starter; user can edit/remove.
        await _insert_api_service(
            pid,
            key="backend",
            name="Backend",
            base_url=base_url,
            openapi_url=openapi_url,
            openapi_raw="",
            security_schemes={},
            sort_order=0,
        )
        await _insert_api_service(
            pid,
            key="ai",
            name="AI",
            base_url="",
            openapi_url="",
            openapi_raw="",
            security_schemes={},
            sort_order=1,
        )
        await mirror_primary_service_to_project(pid)
    elif base_url or openapi_url:
        await _insert_api_service(
            pid,
            key="default",
            name="Default",
            base_url=base_url,
            openapi_url=openapi_url,
            openapi_raw="",
            security_schemes={},
            sort_order=0,
        )
    return await get_api_project(pid)  # type: ignore[return-value]


async def get_api_project(project_id: str, *, include_raw: bool = True) -> dict[str, Any] | None:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute("SELECT * FROM api_projects WHERE id = ?", (project_id,))
        row = await cur.fetchone()
        if not row:
            return None
        d = _project_row(row)
        if not include_raw:
            d.pop("openapi_raw", None)
        return d


async def list_api_projects() -> list[dict[str, Any]]:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute("SELECT * FROM api_projects ORDER BY updated_at DESC")
        out = []
        for r in await cur.fetchall():
            d = _project_row(r)
            d.pop("openapi_raw", None)
            out.append(d)
        return out


async def update_api_project(project_id: str, **fields: Any) -> dict[str, Any] | None:
    if "config" in fields:
        incoming = fields.pop("config") or {}
        existing = await get_api_project(project_id, include_raw=False)
        prev = (existing or {}).get("config") or {}
        fields["config_json"] = json.dumps({**_default_api_config(), **prev, **incoming})
    if "security_schemes" in fields:
        fields["security_schemes_json"] = json.dumps(fields.pop("security_schemes") or {})
    if not fields:
        return await get_api_project(project_id)
    fields["updated_at"] = _now()
    cols = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [project_id]
    async with connect() as db:
        await db.execute(f"UPDATE api_projects SET {cols} WHERE id = ?", values)
        await db.commit()
    return await get_api_project(project_id)


async def delete_api_project(project_id: str) -> bool:
    async with connect() as db:
        cur = await db.execute("DELETE FROM api_projects WHERE id = ?", (project_id,))
        await db.commit()
        return cur.rowcount > 0


async def list_api_services(
    project_id: str, *, include_raw: bool = False, synthesize_legacy: bool = True
) -> list[dict[str, Any]]:
    """List named services. If none exist, optionally synthesize a legacy default from project columns."""
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute(
            """
            SELECT * FROM api_services
            WHERE project_id = ?
            ORDER BY sort_order ASC, created_at ASC
            """,
            (project_id,),
        )
        rows = await cur.fetchall()
    if rows:
        return [_service_row(r, include_raw=include_raw) for r in rows]
    if not synthesize_legacy:
        return []
    project = await get_api_project(project_id, include_raw=True)
    if not project:
        return []
    has_legacy = bool(
        (project.get("base_url") or "").strip()
        or (project.get("openapi_url") or "").strip()
        or (project.get("openapi_raw") or "").strip()
    )
    if not has_legacy:
        return []
    synthetic = {
        "id": f"legacy:{project_id}",
        "project_id": project_id,
        "key": "default",
        "name": "Default",
        "base_url": project.get("base_url") or "",
        "openapi_url": project.get("openapi_url") or "",
        "security_schemes": project.get("security_schemes") or {},
        "sort_order": 0,
        "created_at": project.get("created_at") or "",
        "updated_at": project.get("updated_at") or "",
        "synthetic": True,
    }
    if include_raw:
        synthetic["openapi_raw"] = project.get("openapi_raw") or ""
    return [synthetic]


async def get_api_service(service_id: str, *, include_raw: bool = True) -> dict[str, Any] | None:
    if service_id.startswith("legacy:"):
        project_id = service_id.split(":", 1)[1]
        services = await list_api_services(project_id, include_raw=include_raw, synthesize_legacy=True)
        return next((s for s in services if s.get("id") == service_id), None)
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute("SELECT * FROM api_services WHERE id = ?", (service_id,))
        row = await cur.fetchone()
        if not row:
            return None
        return _service_row(row, include_raw=include_raw)


async def create_api_service(
    project_id: str,
    *,
    key: str,
    name: str = "",
    base_url: str = "",
    openapi_url: str = "",
    sort_order: int | None = None,
) -> dict[str, Any]:
    # Persist legacy project into a real default row before adding more services.
    existing = await list_api_services(project_id, include_raw=True, synthesize_legacy=False)
    if not existing:
        project = await get_api_project(project_id, include_raw=True)
        if project and (
            (project.get("base_url") or "").strip()
            or (project.get("openapi_url") or "").strip()
            or (project.get("openapi_raw") or "").strip()
        ):
            await _insert_api_service(
                project_id,
                key="default",
                name="Default",
                base_url=project.get("base_url") or "",
                openapi_url=project.get("openapi_url") or "",
                openapi_raw=project.get("openapi_raw") or "",
                security_schemes=project.get("security_schemes") or {},
                sort_order=0,
            )
            existing = await list_api_services(project_id, include_raw=False, synthesize_legacy=False)

    slug = _slugify_service_key(key)
    if any(s.get("key") == slug for s in existing):
        raise ValueError(f"Service key already exists: {slug}")
    if sort_order is None:
        sort_order = (max((int(s.get("sort_order") or 0) for s in existing), default=-1) + 1)
    sid = await _insert_api_service(
        project_id,
        key=slug,
        name=(name or slug).strip() or slug,
        base_url=(base_url or "").strip(),
        openapi_url=(openapi_url or "").strip(),
        openapi_raw="",
        security_schemes={},
        sort_order=int(sort_order),
    )
    await mirror_primary_service_to_project(project_id)
    return await get_api_service(sid)  # type: ignore[return-value]


async def _insert_api_service(
    project_id: str,
    *,
    key: str,
    name: str,
    base_url: str,
    openapi_url: str,
    openapi_raw: str,
    security_schemes: dict[str, Any],
    sort_order: int,
) -> str:
    sid = str(uuid4())
    now = _now()
    async with connect() as db:
        await db.execute(
            """
            INSERT INTO api_services (
                id, project_id, key, name, base_url, openapi_url, openapi_raw,
                security_schemes_json, sort_order, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                sid,
                project_id,
                key,
                name,
                base_url,
                openapi_url,
                openapi_raw,
                json.dumps(security_schemes or {}),
                sort_order,
                now,
                now,
            ),
        )
        await db.commit()
    return sid


async def update_api_service(service_id: str, **fields: Any) -> dict[str, Any] | None:
    # Materialize synthetic legacy service on first write.
    if service_id.startswith("legacy:"):
        project_id = service_id.split(":", 1)[1]
        project = await get_api_project(project_id, include_raw=True)
        if not project:
            return None
        service_id = await _insert_api_service(
            project_id,
            key="default",
            name="Default",
            base_url=project.get("base_url") or "",
            openapi_url=project.get("openapi_url") or "",
            openapi_raw=project.get("openapi_raw") or "",
            security_schemes=project.get("security_schemes") or {},
            sort_order=0,
        )

    svc = await get_api_service(service_id, include_raw=False)
    if not svc:
        return None
    project_id = svc["project_id"]

    if "key" in fields and fields["key"] is not None:
        fields["key"] = _slugify_service_key(str(fields["key"]))
        others = await list_api_services(project_id, synthesize_legacy=False)
        if any(s["id"] != service_id and s.get("key") == fields["key"] for s in others):
            raise ValueError(f"Service key already exists: {fields['key']}")
    if "security_schemes" in fields:
        fields["security_schemes_json"] = json.dumps(fields.pop("security_schemes") or {})
    for col in ("base_url", "openapi_url", "name"):
        if col in fields and fields[col] is not None:
            fields[col] = str(fields[col]).strip()
    if not fields:
        return await get_api_service(service_id)
    fields["updated_at"] = _now()
    cols = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [service_id]
    async with connect() as db:
        await db.execute(f"UPDATE api_services SET {cols} WHERE id = ?", values)
        await db.commit()
    await mirror_primary_service_to_project(project_id)
    return await get_api_service(service_id)


async def delete_api_service(service_id: str) -> bool:
    if service_id.startswith("legacy:"):
        return False
    svc = await get_api_service(service_id, include_raw=False)
    if not svc:
        return False
    project_id = svc["project_id"]
    async with connect() as db:
        cur = await db.execute("DELETE FROM api_services WHERE id = ?", (service_id,))
        await db.commit()
        deleted = cur.rowcount > 0
    if deleted:
        await mirror_primary_service_to_project(project_id)
    return deleted


async def get_primary_api_service(
    project_id: str, *, include_raw: bool = True, ensure: bool = False
) -> dict[str, Any] | None:
    services = await list_api_services(project_id, include_raw=include_raw, synthesize_legacy=True)
    if services:
        primary = services[0]
        if ensure and primary.get("synthetic"):
            return await ensure_primary_api_service(project_id, include_raw=include_raw)
        return primary
    if ensure:
        return await ensure_primary_api_service(project_id, include_raw=include_raw)
    return None


async def ensure_primary_api_service(
    project_id: str, *, include_raw: bool = True, key: str = "default", name: str = "Default"
) -> dict[str, Any]:
    """Ensure a persisted primary service exists (materialize legacy columns if needed)."""
    existing = await list_api_services(project_id, include_raw=include_raw, synthesize_legacy=False)
    if existing:
        return existing[0]
    project = await get_api_project(project_id, include_raw=True)
    if not project:
        raise ValueError("Project not found")
    sid = await _insert_api_service(
        project_id,
        key=_slugify_service_key(key),
        name=name or key,
        base_url=project.get("base_url") or "",
        openapi_url=project.get("openapi_url") or "",
        openapi_raw=project.get("openapi_raw") or "",
        security_schemes=project.get("security_schemes") or {},
        sort_order=0,
    )
    return await get_api_service(sid, include_raw=include_raw)  # type: ignore[return-value]


async def mirror_primary_service_to_project(project_id: str) -> None:
    """Keep legacy project columns in sync with the primary (first) service for old clients."""
    services = await list_api_services(project_id, include_raw=True, synthesize_legacy=False)
    if not services:
        return
    primary = services[0]
    merged_schemes: dict[str, Any] = {}
    for s in services:
        for k, v in (s.get("security_schemes") or {}).items():
            merged_schemes[k] = v
    await update_api_project(
        project_id,
        base_url=primary.get("base_url") or "",
        openapi_url=primary.get("openapi_url") or "",
        openapi_raw=primary.get("openapi_raw") or "",
        security_schemes=merged_schemes,
    )


async def replace_api_endpoints(project_id: str, endpoints: list[dict[str, Any]]) -> None:
    async with connect() as db:
        await db.execute("DELETE FROM api_endpoints WHERE project_id = ?", (project_id,))
        for ep in endpoints:
            await db.execute(
                """
                INSERT INTO api_endpoints (
                    id, project_id, method, path, operation_id, tags_json, summary, meta_json, last_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid4()),
                    project_id,
                    ep["method"],
                    ep["path"],
                    ep["operation_id"],
                    json.dumps(ep.get("tags") or []),
                    ep.get("summary") or "",
                    json.dumps(ep.get("meta") or {}),
                    ep.get("last_status"),
                ),
            )
        await db.commit()


async def list_api_endpoints(project_id: str) -> list[dict[str, Any]]:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute(
            "SELECT * FROM api_endpoints WHERE project_id = ? ORDER BY path, method",
            (project_id,),
        )
        out = []
        for r in await cur.fetchall():
            d = dict(r)
            d["tags"] = _parse_json(d.pop("tags_json", "[]"), [])
            d["meta"] = _parse_json(d.pop("meta_json", "{}"), {})
            out.append(d)
        return out


async def update_endpoint_statuses(project_id: str, status_map: dict[str, str]) -> None:
    """status_map keys like 'GET /v1/orders' or operation_id."""
    endpoints = await list_api_endpoints(project_id)
    async with connect() as db:
        for ep in endpoints:
            key = f"{ep['method']} {ep['path']}"
            st = status_map.get(key) or status_map.get(ep["operation_id"])
            if st:
                await db.execute(
                    "UPDATE api_endpoints SET last_status = ? WHERE id = ?",
                    (st, ep["id"]),
                )
        await db.commit()


async def get_api_baseline(project_id: str) -> dict[str, Any] | None:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute(
            "SELECT * FROM api_baselines WHERE project_id = ? ORDER BY created_at ASC LIMIT 1",
            (project_id,),
        )
        row = await cur.fetchone()
        return dict(row) if row else None


async def set_api_baseline(project_id: str, schema_json: str) -> dict[str, Any]:
    existing = await get_api_baseline(project_id)
    if existing:
        return existing
    bid = str(uuid4())
    now = _now()
    async with connect() as db:
        await db.execute(
            "INSERT INTO api_baselines (id, project_id, schema_json, created_at) VALUES (?, ?, ?, ?)",
            (bid, project_id, schema_json, now),
        )
        await db.commit()
    return {"id": bid, "project_id": project_id, "schema_json": schema_json, "created_at": now}


async def replace_api_baseline(project_id: str, schema_json: str) -> dict[str, Any]:
    """Overwrite baseline with the current schema (accept drift as new truth)."""
    now = _now()
    existing = await get_api_baseline(project_id)
    async with connect() as db:
        if existing:
            await db.execute(
                "UPDATE api_baselines SET schema_json = ?, created_at = ? WHERE id = ?",
                (schema_json, now, existing["id"]),
            )
            await db.commit()
            return {
                "id": existing["id"],
                "project_id": project_id,
                "schema_json": schema_json,
                "created_at": now,
            }
        bid = str(uuid4())
        await db.execute(
            "INSERT INTO api_baselines (id, project_id, schema_json, created_at) VALUES (?, ?, ?, ?)",
            (bid, project_id, schema_json, now),
        )
        await db.commit()
        return {"id": bid, "project_id": project_id, "schema_json": schema_json, "created_at": now}


async def upsert_api_auth(
    project_id: str,
    scheme_name: str,
    scheme_type: str,
    secrets: dict[str, Any],
    *,
    merge: bool = True,
) -> dict[str, Any]:
    now = _now()
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute(
            "SELECT * FROM api_auth WHERE project_id = ? AND scheme_name = ?",
            (project_id, scheme_name),
        )
        row = await cur.fetchone()
        if row:
            existing = _parse_json(row["secrets_json"], {})
            if merge:
                # empty string means "leave unchanged" for secret fields
                merged = dict(existing)
                for k, v in secrets.items():
                    if v is None or v == "":
                        continue
                    merged[k] = v
                secrets = merged
            await db.execute(
                """
                UPDATE api_auth SET scheme_type = ?, secrets_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (scheme_type, json.dumps(secrets), now, row["id"]),
            )
            aid = row["id"]
        else:
            aid = str(uuid4())
            await db.execute(
                """
                INSERT INTO api_auth (id, project_id, scheme_name, scheme_type, secrets_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (aid, project_id, scheme_name, scheme_type, json.dumps(secrets), now),
            )
        await db.commit()
    return {
        "id": aid,
        "project_id": project_id,
        "scheme_name": scheme_name,
        "scheme_type": scheme_type,
        "secrets": secrets,
        "updated_at": now,
    }


async def list_api_auth(project_id: str) -> list[dict[str, Any]]:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute("SELECT * FROM api_auth WHERE project_id = ?", (project_id,))
        out = []
        for r in await cur.fetchall():
            d = dict(r)
            d["secrets"] = _parse_json(d.pop("secrets_json", "{}"), {})
            out.append(d)
        return out


async def replace_api_flows(project_id: str, flows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    now = _now()
    async with connect() as db:
        await db.execute("DELETE FROM api_flows WHERE project_id = ?", (project_id,))
        saved = []
        for fl in flows:
            fid = str(uuid4())
            await db.execute(
                """
                INSERT INTO api_flows (id, project_id, name, kind, resource, steps_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    fid,
                    project_id,
                    fl.get("name") or "flow",
                    fl.get("kind") or "happy",
                    fl.get("resource") or "",
                    json.dumps(fl.get("steps") or []),
                    now,
                ),
            )
            saved.append(
                {
                    "id": fid,
                    "project_id": project_id,
                    "name": fl.get("name") or "flow",
                    "kind": fl.get("kind") or "happy",
                    "resource": fl.get("resource") or "",
                    "steps": fl.get("steps") or [],
                    "created_at": now,
                }
            )
        await db.commit()
    return saved


async def list_api_flows(project_id: str) -> list[dict[str, Any]]:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute(
            "SELECT * FROM api_flows WHERE project_id = ? ORDER BY created_at ASC",
            (project_id,),
        )
        out = []
        for r in await cur.fetchall():
            d = dict(r)
            d["steps"] = _parse_json(d.pop("steps_json", "[]"), [])
            out.append(d)
        return out


async def insert_api_flow(project_id: str, flow: dict[str, Any]) -> dict[str, Any]:
    now = _now()
    fid = str(uuid4())
    async with connect() as db:
        await db.execute(
            """
            INSERT INTO api_flows (id, project_id, name, kind, resource, steps_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fid,
                project_id,
                flow.get("name") or "flow",
                flow.get("kind") or "happy",
                flow.get("resource") or "",
                json.dumps(flow.get("steps") or []),
                now,
            ),
        )
        await db.commit()
    return {
        "id": fid,
        "project_id": project_id,
        "name": flow.get("name") or "flow",
        "kind": flow.get("kind") or "happy",
        "resource": flow.get("resource") or "",
        "steps": flow.get("steps") or [],
        "created_at": now,
    }


async def update_api_flow_steps(flow_id: str, steps: list[dict[str, Any]]) -> dict[str, Any] | None:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute("SELECT * FROM api_flows WHERE id = ?", (flow_id,))
        row = await cur.fetchone()
        if not row:
            return None
        await db.execute(
            "UPDATE api_flows SET steps_json = ? WHERE id = ?",
            (json.dumps(steps or []), flow_id),
        )
        await db.commit()
        cur = await db.execute("SELECT * FROM api_flows WHERE id = ?", (flow_id,))
        r = await cur.fetchone()
        if not r:
            return None
        d = dict(r)
        d["steps"] = _parse_json(d.pop("steps_json", "[]"), [])
        return d


async def create_api_run(project_id: str) -> dict[str, Any]:
    rid = str(uuid4())
    now = _now()
    async with connect() as db:
        await db.execute(
            """
            INSERT INTO api_runs (id, project_id, status, summary_json, created_at, started_at)
            VALUES (?, ?, 'queued', '{}', ?, ?)
            """,
            (rid, project_id, now, now),
        )
        await db.commit()
    return await get_api_run(rid)  # type: ignore[return-value]


async def get_api_run(run_id: str) -> dict[str, Any] | None:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute("SELECT * FROM api_runs WHERE id = ?", (run_id,))
        row = await cur.fetchone()
        if not row:
            return None
        d = dict(row)
        d["summary"] = _parse_json(d.pop("summary_json", "{}"), {})
        return d


async def update_api_run(run_id: str, **fields: Any) -> dict[str, Any] | None:
    if "summary" in fields:
        fields["summary_json"] = json.dumps(fields.pop("summary") or {})
    if not fields:
        return await get_api_run(run_id)
    cols = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [run_id]
    async with connect() as db:
        await db.execute(f"UPDATE api_runs SET {cols} WHERE id = ?", values)
        await db.commit()
    return await get_api_run(run_id)


async def list_api_runs(project_id: str, limit: int = 50) -> list[dict[str, Any]]:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute(
            """
            SELECT * FROM api_runs WHERE project_id = ?
            ORDER BY created_at DESC LIMIT ?
            """,
            (project_id, limit),
        )
        out = []
        for r in await cur.fetchall():
            d = dict(r)
            d["summary"] = _parse_json(d.pop("summary_json", "{}"), {})
            out.append(d)
        return out


async def delete_api_run(run_id: str) -> bool:
    """Delete one API run and its steps/events/anomalies. Returns False if missing."""
    async with connect() as db:
        cur = await db.execute("SELECT id FROM api_runs WHERE id = ?", (run_id,))
        if not await cur.fetchone():
            return False
        await db.execute("DELETE FROM api_run_steps WHERE run_id = ?", (run_id,))
        await db.execute("DELETE FROM api_run_events WHERE run_id = ?", (run_id,))
        await db.execute("DELETE FROM api_anomalies WHERE run_id = ?", (run_id,))
        await db.execute("DELETE FROM api_runs WHERE id = ?", (run_id,))
        await db.commit()
    return True


async def clear_api_runs(project_id: str) -> int:
    """Delete all API runs for a project. Returns number of runs removed."""
    async with connect() as db:
        cur = await db.execute(
            "SELECT id FROM api_runs WHERE project_id = ?", (project_id,)
        )
        run_ids = [str(r[0]) for r in await cur.fetchall()]
        if not run_ids:
            return 0
        for rid in run_ids:
            await db.execute("DELETE FROM api_run_steps WHERE run_id = ?", (rid,))
            await db.execute("DELETE FROM api_run_events WHERE run_id = ?", (rid,))
            await db.execute("DELETE FROM api_anomalies WHERE run_id = ?", (rid,))
        await db.execute("DELETE FROM api_runs WHERE project_id = ?", (project_id,))
        await db.commit()
    return len(run_ids)


async def add_api_run_step(run_id: str, idx: int, step: dict[str, Any]) -> dict[str, Any]:
    sid = str(uuid4())
    async with connect() as db:
        await db.execute(
            """
            INSERT INTO api_run_steps (
                id, run_id, idx, flow_name, method, path, operation_id, status, latency_ms, detail_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                sid,
                run_id,
                idx,
                step.get("flow") or "",
                step.get("method") or "",
                step.get("path") or "",
                step.get("operation_id"),
                step.get("status") or "fail",
                float(step.get("latency_ms") or 0),
                json.dumps(step),
            ),
        )
        await db.commit()
    return {"id": sid, "run_id": run_id, **step}


async def list_api_run_steps(run_id: str) -> list[dict[str, Any]]:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute(
            "SELECT * FROM api_run_steps WHERE run_id = ? ORDER BY idx ASC",
            (run_id,),
        )
        out = []
        for r in await cur.fetchall():
            d = dict(r)
            detail = _parse_json(d.pop("detail_json", "{}"), {})
            d["detail"] = detail
            out.append(d)
        return out


async def replace_api_anomalies(project_id: str, run_id: str, anomalies: list[dict[str, Any]]) -> None:
    now = _now()
    async with connect() as db:
        await db.execute("DELETE FROM api_anomalies WHERE project_id = ?", (project_id,))
        for a in anomalies:
            await db.execute(
                """
                INSERT INTO api_anomalies (
                    id, project_id, run_id, endpoint, finding, confidence, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid4()),
                    project_id,
                    run_id,
                    a.get("endpoint"),
                    a.get("finding") or "",
                    int(a.get("confidence") or 0),
                    now,
                ),
            )
        await db.commit()


async def list_api_anomalies(project_id: str, limit: int = 40) -> list[dict[str, Any]]:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute(
            """
            SELECT * FROM api_anomalies WHERE project_id = ?
            ORDER BY confidence DESC LIMIT ?
            """,
            (project_id, limit),
        )
        return [dict(r) for r in await cur.fetchall()]


async def add_api_run_event(run_id: str, event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    eid = str(uuid4())
    now = _now()
    async with connect() as db:
        await db.execute(
            """
            INSERT INTO api_run_events (id, run_id, type, payload, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (eid, run_id, event_type, json.dumps(payload), now),
        )
        await db.commit()
    return {"id": eid, "run_id": run_id, "type": event_type, "payload": payload, "created_at": now}


async def list_api_run_events(run_id: str, limit: int = 500) -> list[dict[str, Any]]:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute(
            """
            SELECT * FROM api_run_events WHERE run_id = ?
            ORDER BY created_at ASC LIMIT ?
            """,
            (run_id, limit),
        )
        out = []
        for r in await cur.fetchall():
            d = dict(r)
            d["payload"] = _parse_json(d["payload"], {})
            out.append(d)
        return out


async def collect_endpoint_pass_history(project_id: str, limit_runs: int = 10) -> list[dict[str, Any]]:
    runs = await list_api_runs(project_id, limit=limit_runs)
    rows: list[dict[str, Any]] = []
    for run in runs:
        if run.get("status") != "completed":
            continue
        steps = await list_api_run_steps(run["id"])
        for s in steps:
            rows.append(
                {
                    "endpoint": f"{s.get('method')} {s.get('path')}",
                    "passed": s.get("status") == "pass",
                    "run_id": run["id"],
                }
            )
    return rows


# ── QE Agent Console ─────────────────────────────────────────────────────────


def _default_qe_config() -> dict[str, Any]:
    return {
        "provider": "gitlab",  # gitlab | github
        "base_url": "",
        "access_token": "",
        "repo_id": "",
        "default_branch": "main",
        "review_url_template": "",
        # Open-MR runs use SCM API + deployed review URL; clone only when explicitly enabled.
        "clone_repo_for_run": False,
        "test_globs": ["**/*.spec.ts", "**/*.spec.tsx", "**/*.e2e.ts", "e2e/**/*.ts", "tests/**/*.spec.ts"],
        "run_timeout_s": 900,
        "post_comment": False,
        "generate_tests": True,
        "reuse_only": False,
        # Playwright self-heal: on failure, patch locators (heuristic + LLM) and retry once.
        "enable_heal": True,
        "max_heal_rounds": 1,
        # Playwright browser: False = headless (default), True = visible window
        "headed": False,
        # App-under-test login (injected as QE_LOGIN_* env for Playwright)
        "login_username": "",
        "login_password": "",
        "login_auto": True,
        # Automatic MR runs (paired with scheduled_jobs qe_regression)
        # off | latest | all_open
        "auto_run_mode": "off",
        # Deployed app URL after merge (staging/prod) for full-suite regression
        "post_merge_url": "",
        # TestRail
        "testrail_enabled": False,
        "testrail_base_url": "",
        "testrail_email": "",
        "testrail_api_key": "",
        "testrail_project_id": "",
        "testrail_suite_id": "",
        "testrail_sync_cases": True,
        "testrail_push_results": True,
        # Shared Atlassian deployment for Jira + Confluence: cloud | server
        "atlassian_deployment": "cloud",
        # Jira
        "jira_enabled": False,
        "jira_auth_type": "password",  # password | pat (Server) — Cloud uses email + API token
        "jira_base_url": "",
        "jira_email": "",
        "jira_api_token": "",
        "jira_project_key": "",
        "jira_link_issues": True,
        # Confluence
        "confluence_enabled": False,
        "confluence_auth_type": "password",
        "confluence_base_url": "",
        "confluence_email": "",
        "confluence_api_token": "",
        "confluence_space_key": "",
        "confluence_publish_reports": False,
    }


QE_SECRET_KEYS = (
    "access_token",
    "login_password",
    "testrail_api_key",
    "jira_api_token",
    "confluence_api_token",
)


def _qe_project_row(row: Any) -> dict[str, Any]:
    d = dict(row)
    raw = d.pop("config_json", "{}")
    parsed = _parse_json(raw, {})
    d["config"] = {**_default_qe_config(), **(parsed if isinstance(parsed, dict) else {})}
    return d


async def create_qe_project(*, name: str, config: dict[str, Any] | None = None) -> dict[str, Any]:
    pid = str(uuid4())
    now = _now()
    cfg = {**_default_qe_config(), **(config or {})}
    async with connect() as db:
        await db.execute(
            """
            INSERT INTO qe_projects (id, name, config_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (pid, name.strip() or "Untitled", json.dumps(cfg), now, now),
        )
        await db.commit()
    return await get_qe_project(pid)  # type: ignore[return-value]


async def get_qe_project(project_id: str) -> dict[str, Any] | None:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute("SELECT * FROM qe_projects WHERE id = ?", (project_id,))
        row = await cur.fetchone()
        return _qe_project_row(row) if row else None


async def list_qe_projects() -> list[dict[str, Any]]:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute("SELECT * FROM qe_projects ORDER BY updated_at DESC")
        return [_qe_project_row(r) for r in await cur.fetchall()]


async def update_qe_project(project_id: str, **fields: Any) -> dict[str, Any] | None:
    if "config" in fields:
        prev: dict[str, Any] = {}
        existing = await get_qe_project(project_id)
        if existing:
            prev = dict(existing.get("config") or {})
        incoming = fields.pop("config") or {}
        merged = {**prev, **incoming}
        for key in QE_SECRET_KEYS:
            if key not in incoming:
                continue
            val = str(incoming.get(key) or "")
            if not val.strip() or "••" in val:
                if prev.get(key):
                    merged[key] = prev[key]
                else:
                    merged.pop(key, None)
        fields["config_json"] = json.dumps({**_default_qe_config(), **merged})
    if "name" in fields and fields["name"] is not None:
        fields["name"] = str(fields["name"]).strip() or "Untitled"
    if not fields:
        return await get_qe_project(project_id)
    fields["updated_at"] = _now()
    cols = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [project_id]
    async with connect() as db:
        await db.execute(f"UPDATE qe_projects SET {cols} WHERE id = ?", values)
        await db.commit()
    return await get_qe_project(project_id)


async def count_qe_projects() -> int:
    async with connect() as db:
        cur = await db.execute("SELECT COUNT(*) FROM qe_projects")
        row = await cur.fetchone()
        return int(row[0] if row else 0)


async def delete_qe_project(project_id: str) -> bool:
    async with connect() as db:
        cur = await db.execute("DELETE FROM qe_projects WHERE id = ?", (project_id,))
        await db.commit()
        return cur.rowcount > 0


def _qe_mr_row(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["raw"] = _parse_json(d.pop("raw_json", "{}"), {})
    return d


async def upsert_qe_merge_request(project_id: str, mr: dict[str, Any]) -> dict[str, Any]:
    external_id = str(mr.get("external_id") or "")
    now = _now()
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute(
            "SELECT id FROM qe_merge_requests WHERE project_id = ? AND external_id = ?",
            (project_id, external_id),
        )
        row = await cur.fetchone()
        if row:
            mid = row[0]
            await db.execute(
                """
                UPDATE qe_merge_requests SET
                    iid = ?, title = ?, author = ?, source_branch = ?, target_branch = ?,
                    head_sha = ?, state = ?, web_url = ?, review_url = ?, raw_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    str(mr.get("iid") or ""),
                    str(mr.get("title") or ""),
                    str(mr.get("author") or ""),
                    str(mr.get("source_branch") or ""),
                    str(mr.get("target_branch") or ""),
                    str(mr.get("head_sha") or ""),
                    str(mr.get("state") or "opened"),
                    str(mr.get("web_url") or ""),
                    str(mr.get("review_url") or ""),
                    json.dumps(mr.get("raw") or {}),
                    now,
                    mid,
                ),
            )
        else:
            mid = str(uuid4())
            await db.execute(
                """
                INSERT INTO qe_merge_requests (
                    id, project_id, external_id, iid, title, author, source_branch, target_branch,
                    head_sha, state, web_url, review_url, raw_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    mid,
                    project_id,
                    external_id,
                    str(mr.get("iid") or ""),
                    str(mr.get("title") or ""),
                    str(mr.get("author") or ""),
                    str(mr.get("source_branch") or ""),
                    str(mr.get("target_branch") or ""),
                    str(mr.get("head_sha") or ""),
                    str(mr.get("state") or "opened"),
                    str(mr.get("web_url") or ""),
                    str(mr.get("review_url") or ""),
                    json.dumps(mr.get("raw") or {}),
                    now,
                    now,
                ),
            )
        await db.commit()
    return await get_qe_merge_request(mid)  # type: ignore[return-value]


async def get_qe_merge_request(mr_id: str) -> dict[str, Any] | None:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute("SELECT * FROM qe_merge_requests WHERE id = ?", (mr_id,))
        row = await cur.fetchone()
        return _qe_mr_row(row) if row else None


async def list_qe_merge_requests(project_id: str, *, state: str | None = None) -> list[dict[str, Any]]:
    async with connect() as db:
        db.row_factory = None
        if state:
            cur = await db.execute(
                "SELECT * FROM qe_merge_requests WHERE project_id = ? AND state = ? ORDER BY updated_at DESC",
                (project_id, state),
            )
        else:
            cur = await db.execute(
                "SELECT * FROM qe_merge_requests WHERE project_id = ? ORDER BY updated_at DESC",
                (project_id,),
            )
        return [_qe_mr_row(r) for r in await cur.fetchall()]


def _qe_run_row(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["summary"] = _parse_json(d.pop("summary_json", "{}"), {})
    return d


async def create_qe_run(project_id: str, *, mr_id: str | None = None) -> dict[str, Any]:
    rid = str(uuid4())
    now = _now()
    async with connect() as db:
        await db.execute(
            """
            INSERT INTO qe_runs (id, project_id, mr_id, status, stage, summary_json, created_at, started_at)
            VALUES (?, ?, ?, 'queued', '', '{}', ?, ?)
            """,
            (rid, project_id, mr_id, now, now),
        )
        await db.commit()
    return await get_qe_run(rid)  # type: ignore[return-value]


async def get_qe_run(run_id: str) -> dict[str, Any] | None:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute("SELECT * FROM qe_runs WHERE id = ?", (run_id,))
        row = await cur.fetchone()
        return _qe_run_row(row) if row else None


async def list_qe_runs(project_id: str, limit: int = 50) -> list[dict[str, Any]]:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute(
            "SELECT * FROM qe_runs WHERE project_id = ? ORDER BY created_at DESC LIMIT ?",
            (project_id, limit),
        )
        return [_qe_run_row(r) for r in await cur.fetchall()]


async def find_qe_run_covering_mr_sha(
    project_id: str,
    *,
    mr_id: str,
    head_sha: str,
    statuses: tuple[str, ...] = ("completed", "running"),
    limit: int = 200,
) -> dict[str, Any] | None:
    """Return a recent run for this MR that already covers ``head_sha`` (or is in-flight).

    Used so automatic schedules skip open MRs that were already tested at the same commit.
    """
    mr_id = str(mr_id or "").strip()
    head_sha = str(head_sha or "").strip()
    if not mr_id:
        return None
    runs = await list_qe_runs(project_id, limit=limit)
    for run in runs:
        if str(run.get("mr_id") or "") != mr_id:
            continue
        status = str(run.get("status") or "")
        if status not in statuses:
            continue
        # In-flight for this MR counts as "already being tested".
        if status == "running":
            return run
        if not head_sha:
            continue
        summary = run.get("summary") if isinstance(run.get("summary"), dict) else {}
        mr_meta = summary.get("mr") if isinstance(summary.get("mr"), dict) else {}
        covered = str(
            summary.get("head_sha") or mr_meta.get("head_sha") or ""
        ).strip()
        if covered and covered == head_sha:
            return run
    return None


async def update_qe_run(run_id: str, **fields: Any) -> dict[str, Any] | None:
    if "summary" in fields:
        fields["summary_json"] = json.dumps(fields.pop("summary") or {})
    if not fields:
        return await get_qe_run(run_id)
    cols = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [run_id]
    async with connect() as db:
        await db.execute(f"UPDATE qe_runs SET {cols} WHERE id = ?", values)
        await db.commit()
    return await get_qe_run(run_id)


async def delete_qe_run(run_id: str) -> bool:
    async with connect() as db:
        cur = await db.execute("DELETE FROM qe_runs WHERE id = ?", (run_id,))
        await db.commit()
        return cur.rowcount > 0


async def clear_qe_runs(project_id: str) -> int:
    async with connect() as db:
        cur = await db.execute("DELETE FROM qe_runs WHERE project_id = ?", (project_id,))
        await db.commit()
        return cur.rowcount


async def add_qe_run_event(run_id: str, event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    eid = str(uuid4())
    now = _now()
    async with connect() as db:
        await db.execute(
            """
            INSERT INTO qe_run_events (id, run_id, type, payload, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (eid, run_id, event_type, json.dumps(payload, default=str), now),
        )
        await db.commit()
    return {"id": eid, "run_id": run_id, "type": event_type, "payload": payload, "created_at": now}


async def list_qe_run_events(run_id: str, limit: int = 500) -> list[dict[str, Any]]:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute(
            "SELECT * FROM qe_run_events WHERE run_id = ? ORDER BY created_at ASC LIMIT ?",
            (run_id, limit),
        )
        out = []
        for r in await cur.fetchall():
            d = dict(r)
            d["payload"] = _parse_json(d["payload"], {})
            out.append(d)
        return out


def _qe_test_row(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["tags"] = _parse_json(d.pop("tags_json", "[]"), [])
    d["features"] = _parse_json(d.pop("features_json", "[]"), [])
    return d


async def upsert_qe_test(
    project_id: str,
    *,
    path: str,
    title: str,
    tags: list[str] | None = None,
    features: list[str] | None = None,
    fingerprint: str = "",
    source: str = "existing",
    last_result: str | None = None,
) -> dict[str, Any]:
    now = _now()
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute(
            "SELECT id FROM qe_tests WHERE project_id = ? AND path = ? AND title = ?",
            (project_id, path, title),
        )
        row = await cur.fetchone()
        if row:
            tid = row[0]
            await db.execute(
                """
                UPDATE qe_tests SET tags_json = ?, features_json = ?, fingerprint = ?, source = ?,
                    last_result = COALESCE(?, last_result), updated_at = ?
                WHERE id = ?
                """,
                (
                    json.dumps(tags or []),
                    json.dumps(features or []),
                    fingerprint,
                    source,
                    last_result,
                    now,
                    tid,
                ),
            )
        else:
            tid = str(uuid4())
            await db.execute(
                """
                INSERT INTO qe_tests (
                    id, project_id, path, title, tags_json, features_json, fingerprint, source,
                    last_result, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tid,
                    project_id,
                    path,
                    title,
                    json.dumps(tags or []),
                    json.dumps(features or []),
                    fingerprint,
                    source,
                    last_result,
                    now,
                    now,
                ),
            )
        await db.commit()
    return await get_qe_test(tid)  # type: ignore[return-value]


async def get_qe_test(test_id: str) -> dict[str, Any] | None:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute("SELECT * FROM qe_tests WHERE id = ?", (test_id,))
        row = await cur.fetchone()
        return _qe_test_row(row) if row else None


async def list_qe_tests(project_id: str, *, source: str | None = None) -> list[dict[str, Any]]:
    async with connect() as db:
        db.row_factory = None
        if source:
            cur = await db.execute(
                "SELECT * FROM qe_tests WHERE project_id = ? AND source = ? ORDER BY updated_at DESC",
                (project_id, source),
            )
        else:
            cur = await db.execute(
                "SELECT * FROM qe_tests WHERE project_id = ? ORDER BY updated_at DESC",
                (project_id,),
            )
        return [_qe_test_row(r) for r in await cur.fetchall()]


async def delete_qe_test(test_id: str) -> bool:
    async with connect() as db:
        cur = await db.execute("DELETE FROM qe_tests WHERE id = ?", (test_id,))
        await db.commit()
        return cur.rowcount > 0


async def clear_qe_tests_for_project(project_id: str) -> int:
    async with connect() as db:
        cur = await db.execute("DELETE FROM qe_tests WHERE project_id = ?", (project_id,))
        await db.commit()
        return cur.rowcount


async def add_qe_test_link(test_id: str, kind: str, ref: str) -> None:
    if not ref:
        return
    lid = str(uuid4())
    now = _now()
    async with connect() as db:
        await db.execute(
            """
            INSERT INTO qe_test_links (id, test_id, kind, ref, created_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (test_id, kind, ref) DO NOTHING
            """,
            (lid, test_id, kind, ref, now),
        )
        await db.commit()


async def list_qe_test_links(test_id: str) -> list[dict[str, Any]]:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute("SELECT * FROM qe_test_links WHERE test_id = ?", (test_id,))
        return [dict(r) for r in await cur.fetchall()]


async def find_qe_tests_by_feature(project_id: str, feature: str) -> list[dict[str, Any]]:
    async with connect() as db:
        db.row_factory = None
        cur = await db.execute(
            """
            SELECT t.* FROM qe_tests t
            JOIN qe_test_links l ON l.test_id = t.id
            WHERE t.project_id = ? AND l.kind = 'feature' AND l.ref = ?
            ORDER BY t.updated_at DESC
            """,
            (project_id, feature),
        )
        return [_qe_test_row(r) for r in await cur.fetchall()]
