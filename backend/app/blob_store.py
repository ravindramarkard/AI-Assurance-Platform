"""Postgres blob store for session screenshots/workspaces and API test reports.

Ephemeral disk under data/ may still be used as a working cache for browser-use
(which needs real file paths). Source of truth for serving/listing is Postgres.
"""
from __future__ import annotations

import logging
import mimetypes
from pathlib import Path
from typing import Any
from uuid import uuid4

from . import db

logger = logging.getLogger("bu_local.blobs")


def guess_content_type(path: str, data: bytes | None = None) -> str:
    media, _ = mimetypes.guess_type(path)
    if media:
        return media
    if path.endswith(".html") or path.endswith(".htm"):
        return "text/html; charset=utf-8"
    if data and data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data and data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return "application/octet-stream"


def normalize_session_path(path: str) -> str:
    clean = (path or "").strip().replace("\\", "/").lstrip("./")
    while "//" in clean:
        clean = clean.replace("//", "/")
    return clean


async def put_session_blob(
    session_id: str,
    path: str,
    content: bytes,
    content_type: str | None = None,
) -> dict[str, Any]:
    rel = normalize_session_path(path)
    if not rel or ".." in rel.split("/"):
        raise ValueError("invalid blob path")
    ctype = content_type or guess_content_type(rel, content)
    bid = str(uuid4())
    now = db._now()  # noqa: SLF001
    async with db.connect() as conn:
        await conn.execute(
            """
            INSERT INTO session_blobs (id, session_id, path, content_type, size_bytes, content, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (session_id, path) DO UPDATE SET
              content_type = EXCLUDED.content_type,
              size_bytes = EXCLUDED.size_bytes,
              content = EXCLUDED.content,
              updated_at = EXCLUDED.updated_at
            """,
            (bid, session_id, rel, ctype, len(content), content, now, now),
        )
    return {
        "id": bid,
        "session_id": session_id,
        "path": rel,
        "content_type": ctype,
        "size_bytes": len(content),
    }


async def get_session_blob(session_id: str, path: str) -> dict[str, Any] | None:
    rel = normalize_session_path(path)
    async with db.connect() as conn:
        cur = await conn.execute(
            """
            SELECT id, session_id, path, content_type, size_bytes, content, created_at, updated_at
            FROM session_blobs WHERE session_id = ? AND path = ?
            """,
            (session_id, rel),
        )
        row = await cur.fetchone()
    if not row:
        return None
    d = dict(row)
    # asyncpg returns memoryview for BYTEA sometimes
    content = d["content"]
    if isinstance(content, memoryview):
        d["content"] = content.tobytes()
    elif not isinstance(content, (bytes, bytearray)):
        d["content"] = bytes(content)
    return d


async def get_session_blob_bytes(session_id: str, path: str) -> bytes | None:
    row = await get_session_blob(session_id, path)
    return None if not row else row["content"]


async def list_session_blob_meta(session_id: str) -> list[dict[str, Any]]:
    async with db.connect() as conn:
        cur = await conn.execute(
            """
            SELECT path, content_type, size_bytes, created_at, updated_at
            FROM session_blobs
            WHERE session_id = ?
            ORDER BY path ASC
            """,
            (session_id,),
        )
        rows = await cur.fetchall()
    return [dict(r) for r in rows]


async def count_session_blobs_like(session_id: str, prefix: str) -> int:
    """Count blobs whose filename starts with prefix_ under screenshots/ (e.g. step)."""
    pattern = f"screenshots/{prefix}_%.png"
    async with db.connect() as conn:
        cur = await conn.execute(
            """
            SELECT COUNT(*) FROM session_blobs
            WHERE session_id = ? AND path LIKE ?
            """,
            (session_id, pattern),
        )
        row = await cur.fetchone()
    return int(row[0]) if row else 0


async def find_session_blob_by_name(session_id: str, name: str) -> dict[str, Any] | None:
    """Basename lookup (prefer browseruse_agent_data paths, then newest)."""
    name = Path(name or "").name
    if not name:
        return None
    async with db.connect() as conn:
        cur = await conn.execute(
            """
            SELECT id, session_id, path, content_type, size_bytes, content, created_at, updated_at
            FROM session_blobs
            WHERE session_id = ?
              AND path LIKE ?
            ORDER BY
              CASE WHEN path LIKE '%browseruse_agent_data%' THEN 0 ELSE 1 END,
              updated_at DESC
            """,
            (session_id, f"%/{name}"),
        )
        rows = await cur.fetchall()
        if not rows:
            cur = await conn.execute(
                """
                SELECT id, session_id, path, content_type, size_bytes, content, created_at, updated_at
                FROM session_blobs
                WHERE session_id = ? AND path = ?
                """,
                (session_id, name),
            )
            row = await cur.fetchone()
            rows = [row] if row else []
    if not rows:
        return None
    d = dict(rows[0])
    content = d["content"]
    if isinstance(content, memoryview):
        d["content"] = content.tobytes()
    elif not isinstance(content, (bytes, bytearray)):
        d["content"] = bytes(content)
    return d


async def delete_session_blobs(session_id: str) -> int:
    async with db.connect() as conn:
        cur = await conn.execute(
            "DELETE FROM session_blobs WHERE session_id = ?",
            (session_id,),
        )
        return cur.rowcount


async def sync_path_to_session(session_id: str, abs_path: Path, logical_path: str) -> None:
    if not abs_path.is_file():
        return
    try:
        data = abs_path.read_bytes()
    except OSError as exc:
        logger.warning("blob sync read failed %s: %s", abs_path, exc)
        return
    await put_session_blob(session_id, logical_path, data)


async def sync_tree_to_session(
    session_id: str,
    root: Path,
    *,
    path_prefix: str = "",
) -> int:
    """Upsert all files under root into session_blobs. path_prefix e.g. '' or 'screenshots'."""
    if not root.exists():
        return 0
    n = 0
    prefix = normalize_session_path(path_prefix)
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        try:
            rel_inner = str(p.relative_to(root)).replace("\\", "/")
        except ValueError:
            continue
        logical = f"{prefix}/{rel_inner}" if prefix else rel_inner
        await sync_path_to_session(session_id, p, logical)
        n += 1
    return n


async def materialize_session_blobs(session_id: str, session_root: Path) -> int:
    """Write Postgres blobs out to the ephemeral session directory (agent cache)."""
    meta = await list_session_blob_meta(session_id)
    n = 0
    for m in meta:
        rel = m["path"]
        row = await get_session_blob(session_id, rel)
        if not row:
            continue
        if rel.startswith("screenshots/"):
            dest = session_root / rel
        else:
            dest = session_root / "workspace" / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(row["content"])
        n += 1
    return n


# ── API run reports ──────────────────────────────────────────────────────────


async def put_api_run_blob(
    project_id: str,
    run_id: str,
    path: str,
    content: bytes,
    content_type: str | None = None,
) -> dict[str, Any]:
    rel = normalize_session_path(path)
    if not rel or ".." in rel.split("/"):
        raise ValueError("invalid blob path")
    ctype = content_type or guess_content_type(rel, content)
    bid = str(uuid4())
    now = db._now()  # noqa: SLF001
    async with db.connect() as conn:
        await conn.execute(
            """
            INSERT INTO api_run_blobs (
              id, project_id, run_id, path, content_type, size_bytes, content, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (run_id, path) DO UPDATE SET
              content_type = EXCLUDED.content_type,
              size_bytes = EXCLUDED.size_bytes,
              content = EXCLUDED.content
            """,
            (bid, project_id, run_id, rel, ctype, len(content), content, now),
        )
    return {"id": bid, "run_id": run_id, "path": rel, "size_bytes": len(content)}


async def get_api_run_blob(run_id: str, path: str) -> dict[str, Any] | None:
    rel = normalize_session_path(path)
    async with db.connect() as conn:
        cur = await conn.execute(
            """
            SELECT id, project_id, run_id, path, content_type, size_bytes, content, created_at
            FROM api_run_blobs WHERE run_id = ? AND path = ?
            """,
            (run_id, rel),
        )
        row = await cur.fetchone()
    if not row:
        return None
    d = dict(row)
    content = d["content"]
    if isinstance(content, memoryview):
        d["content"] = content.tobytes()
    elif not isinstance(content, (bytes, bytearray)):
        d["content"] = bytes(content)
    return d


async def sync_tree_to_api_run(project_id: str, run_id: str, root: Path) -> int:
    if not root.exists():
        return 0
    n = 0
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        try:
            rel = str(p.relative_to(root)).replace("\\", "/")
        except ValueError:
            continue
        data = p.read_bytes()
        await put_api_run_blob(project_id, run_id, rel, data)
        n += 1
    return n


async def delete_api_run_blobs(run_id: str) -> int:
    async with db.connect() as conn:
        cur = await conn.execute("DELETE FROM api_run_blobs WHERE run_id = ?", (run_id,))
        return cur.rowcount


async def delete_api_project_blobs(project_id: str) -> int:
    async with db.connect() as conn:
        cur = await conn.execute(
            "DELETE FROM api_run_blobs WHERE project_id = ?",
            (project_id,),
        )
        return cur.rowcount


# ── QE Agent run reports ──────────────────────────────────────────────────────


async def put_qe_run_blob(
    project_id: str,
    run_id: str,
    path: str,
    content: bytes,
    content_type: str | None = None,
) -> dict[str, Any]:
    rel = normalize_session_path(path)
    if not rel or ".." in rel.split("/"):
        raise ValueError("invalid blob path")
    ctype = content_type or guess_content_type(rel, content)
    bid = str(uuid4())
    now = db._now()  # noqa: SLF001
    async with db.connect() as conn:
        await conn.execute(
            """
            INSERT INTO qe_run_blobs (
              id, project_id, run_id, path, content_type, size_bytes, content, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (run_id, path) DO UPDATE SET
              content_type = EXCLUDED.content_type,
              size_bytes = EXCLUDED.size_bytes,
              content = EXCLUDED.content
            """,
            (bid, project_id, run_id, rel, ctype, len(content), content, now),
        )
    return {"id": bid, "run_id": run_id, "path": rel, "size_bytes": len(content)}


async def get_qe_run_blob(run_id: str, path: str) -> dict[str, Any] | None:
    rel = normalize_session_path(path)
    async with db.connect() as conn:
        cur = await conn.execute(
            """
            SELECT id, project_id, run_id, path, content_type, size_bytes, content, created_at
            FROM qe_run_blobs WHERE run_id = ? AND path = ?
            """,
            (run_id, rel),
        )
        row = await cur.fetchone()
    if not row:
        return None
    d = dict(row)
    content = d["content"]
    if isinstance(content, memoryview):
        d["content"] = content.tobytes()
    elif not isinstance(content, (bytes, bytearray)):
        d["content"] = bytes(content)
    return d


async def sync_tree_to_qe_run(project_id: str, run_id: str, root: Path) -> int:
    if not root.exists():
        return 0
    n = 0
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        try:
            rel = str(p.relative_to(root)).replace("\\", "/")
        except ValueError:
            continue
        data = p.read_bytes()
        await put_qe_run_blob(project_id, run_id, rel, data)
        n += 1
    return n


async def delete_qe_run_blobs(run_id: str) -> int:
    async with db.connect() as conn:
        cur = await conn.execute("DELETE FROM qe_run_blobs WHERE run_id = ?", (run_id,))
        return cur.rowcount


async def delete_qe_project_blobs(project_id: str) -> int:
    async with db.connect() as conn:
        cur = await conn.execute(
            "DELETE FROM qe_run_blobs WHERE project_id = ?",
            (project_id,),
        )
        return cur.rowcount
