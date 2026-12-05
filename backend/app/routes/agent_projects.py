from __future__ import annotations

import logging
import shutil

from fastapi import APIRouter, HTTPException

from .. import db
from ..agent_runner import control_agent
from ..browser_factory import stop_browser
from ..config import settings
from ..models import AgentProjectCreate, AgentProjectUpdate
from ..project_integrations import public_agent_project

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/agent-projects", tags=["agent-projects"])


async def _purge_session_files(session_id: str) -> None:
    try:
        stop_browser(session_id)
    except Exception:
        pass
    try:
        await control_agent(session_id, "stop")
    except Exception:
        pass
    path = settings.data_dir / "sessions" / session_id
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)


@router.get("")
async def list_projects():
    rows = await db.list_agent_projects()
    return [public_agent_project(p) for p in rows]


@router.post("")
async def create_project(body: AgentProjectCreate):
    project = await db.create_agent_project(name=body.name, config=body.config)
    return public_agent_project(project)


@router.get("/{project_id}")
async def get_project(project_id: str):
    project = await db.get_agent_project(project_id)
    if not project:
        raise HTTPException(404, "Project not found")
    return public_agent_project(project)


@router.patch("/{project_id}")
async def patch_project(project_id: str, body: AgentProjectUpdate):
    if not await db.get_agent_project(project_id):
        raise HTTPException(404, "Project not found")
    fields = body.model_dump(exclude_unset=True)
    if "name" in fields and fields["name"] is not None:
        fields["name"] = fields["name"].strip()
        if not fields["name"]:
            raise HTTPException(400, "Name cannot be empty")
    project = await db.update_agent_project(project_id, **fields)
    return public_agent_project(project or {})


@router.delete("/{project_id}")
async def delete_project(project_id: str):
    if not await db.get_agent_project(project_id):
        raise HTTPException(404, "Project not found")
    if await db.count_agent_projects() <= 1:
        raise HTTPException(400, "Cannot delete the last project")
    session_ids = await db.list_session_ids_for_project(project_id)
    for sid in session_ids:
        await _purge_session_files(sid)
    ok = await db.delete_agent_project(project_id)
    if not ok:
        raise HTTPException(404, "Project not found")
    return {"ok": True, "id": project_id, "deleted_sessions": len(session_ids)}
