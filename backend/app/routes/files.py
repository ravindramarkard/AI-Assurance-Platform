from __future__ import annotations

import mimetypes
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response

from .. import blob_store, db
from ..config import session_dir
from ..models import FileContent, FileEntry
from ..recording_gif import build_recording_gif

router = APIRouter(prefix="/api/sessions/{session_id}/files", tags=["files"])


def _workspace(session_id: str) -> Path:
    return session_dir(session_id) / "workspace"


async def _resolve_blob(session_id: str, path: str) -> dict | None:
    """Resolve logical Files-tab path from Postgres (with basename fallback)."""
    clean = blob_store.normalize_session_path(path)
    if not clean:
        return None
    if clean.startswith("screenshots/"):
        row = await blob_store.get_session_blob(session_id, clean)
        if row:
            return row
        # bare name under screenshots/
        return await blob_store.get_session_blob(session_id, f"screenshots/{Path(clean).name}")

    row = await blob_store.get_session_blob(session_id, clean)
    if row:
        return row
    # workspace-relative without prefix
    return await blob_store.find_session_blob_by_name(session_id, Path(clean).name)


def _entries_from_blob_meta(meta: list[dict]) -> list[FileEntry]:
    """Build file + synthetic directory entries from blob paths."""
    entries: list[FileEntry] = []
    dirs: set[str] = set()
    for m in meta:
        path = m["path"]
        parts = path.split("/")
        for i in range(1, len(parts)):
            dirs.add("/".join(parts[:i]))
        entries.append(
            FileEntry(
                path=path,
                name=parts[-1],
                is_dir=False,
                size=int(m.get("size_bytes") or 0),
            )
        )
    for d in sorted(dirs):
        entries.append(
            FileEntry(path=d, name=Path(d).name or d, is_dir=True, size=None)
        )
    entries.sort(key=lambda e: (not e.is_dir, e.path))
    return entries


@router.get("")
async def list_files(session_id: str):
    if not await db.get_session(session_id):
        raise HTTPException(404, "Session not found")
    # Prefer Postgres; fall back to disk sync once if empty but disk has files
    meta = await blob_store.list_session_blob_meta(session_id)
    if not meta:
        sdir = session_dir(session_id)
        ws = sdir / "workspace"
        shots = sdir / "screenshots"
        if ws.exists() or shots.exists():
            await blob_store.sync_tree_to_session(session_id, ws)
            await blob_store.sync_tree_to_session(
                session_id, shots, path_prefix="screenshots"
            )
            meta = await blob_store.list_session_blob_meta(session_id)
    return _entries_from_blob_meta(meta)


@router.post("/recording-gif")
async def create_recording_gif(
    session_id: str,
    duration_ms: int = Query(280, ge=80, le=2000),
):
    """Stitch sequential screenshots into screenshots/recording.gif (Postgres)."""
    if not await db.get_session(session_id):
        raise HTTPException(404, "Session not found")
    sdir = session_dir(session_id)
    # Materialize frames from Postgres so GIF builder can read paths
    await blob_store.materialize_session_blobs(session_id, sdir)
    try:
        meta = build_recording_gif(sdir, duration_ms=duration_ms)
    except FileNotFoundError as e:
        raise HTTPException(404, str(e)) from e
    except Exception as e:
        raise HTTPException(500, f"GIF generation failed: {e}") from e
    gif_path = sdir / meta["path"]
    if gif_path.is_file():
        await blob_store.put_session_blob(
            session_id, meta["path"], gif_path.read_bytes(), "image/gif"
        )
    return meta


@router.get("/content")
async def read_file(session_id: str, path: str):
    if not await db.get_session(session_id):
        raise HTTPException(404, "Session not found")
    row = await _resolve_blob(session_id, path)
    if not row:
        raise HTTPException(404, "File not found")
    rel_out = row["path"]
    data: bytes = row["content"]
    suffix = Path(rel_out).suffix.lower()
    if suffix in {".png", ".jpg", ".jpeg", ".gif", ".webp"}:
        return FileContent(
            path=rel_out,
            content=f"[image {len(data)} bytes — open Browser tab for preview]",
        )
    if suffix == ".pdf":
        return FileContent(
            path=rel_out,
            content=f"[PDF {len(data):,} bytes — preview in Artifacts panel]",
        )
    try:
        content = data.decode("utf-8")
    except UnicodeDecodeError:
        content = f"[binary file, {len(data)} bytes]"
    return FileContent(path=rel_out, content=content)


@router.get("/raw")
async def raw_file(session_id: str, path: str):
    """Serve a workspace/screenshot file inline from Postgres."""
    if not await db.get_session(session_id):
        raise HTTPException(404, "Session not found")
    row = await _resolve_blob(session_id, path)
    if not row:
        raise HTTPException(404, "File not found")
    data: bytes = row["content"]
    media_type = row.get("content_type") or mimetypes.guess_type(row["path"])[0] or "application/octet-stream"
    suffix = Path(row["path"]).suffix.lower()
    name = Path(row["path"]).name
    if suffix in {".html", ".htm"}:
        media_type = "text/html; charset=utf-8"
    elif suffix == ".pdf":
        media_type = "application/pdf"
    return Response(
        content=data,
        media_type=media_type,
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f'inline; filename="{name}"',
            "X-Content-Type-Options": "nosniff",
        },
    )
