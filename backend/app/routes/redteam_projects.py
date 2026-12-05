from __future__ import annotations

from fastapi import APIRouter, HTTPException

from .. import db
from ..models import (
    RedTeamAttemptCreate,
    RedTeamProjectCreate,
    RedTeamProjectUpdate,
)

router = APIRouter(prefix="/api/redteam-projects", tags=["redteam-projects"])


@router.get("")
async def list_projects():
    return await db.list_redteam_projects()


@router.post("")
async def create_project(body: RedTeamProjectCreate):
    return await db.create_redteam_project(name=body.name, config=body.config)


@router.get("/{project_id}")
async def get_project(project_id: str):
    project = await db.get_redteam_project(project_id)
    if not project:
        raise HTTPException(404, "Project not found")
    return project


@router.patch("/{project_id}")
async def patch_project(project_id: str, body: RedTeamProjectUpdate):
    if not await db.get_redteam_project(project_id):
        raise HTTPException(404, "Project not found")
    fields = body.model_dump(exclude_unset=True)
    if "name" in fields and fields["name"] is not None:
        fields["name"] = fields["name"].strip()
        if not fields["name"]:
            raise HTTPException(400, "Name cannot be empty")
    return await db.update_redteam_project(project_id, **fields)


@router.delete("/{project_id}")
async def delete_project(project_id: str):
    if not await db.get_redteam_project(project_id):
        raise HTTPException(404, "Project not found")
    if await db.count_redteam_projects() <= 1:
        raise HTTPException(400, "Cannot delete the last project")
    ok = await db.delete_redteam_project(project_id)
    if not ok:
        raise HTTPException(404, "Project not found")
    return {"ok": True, "id": project_id}


@router.get("/{project_id}/attempts")
async def list_attempts(project_id: str):
    if not await db.get_redteam_project(project_id):
        raise HTTPException(404, "Project not found")
    return await db.list_redteam_attempts(project_id)


@router.post("/{project_id}/attempts")
async def create_attempt(project_id: str, body: RedTeamAttemptCreate):
    if not await db.get_redteam_project(project_id):
        raise HTTPException(404, "Project not found")
    return await db.create_redteam_attempt(
        project_id,
        attack=body.attack,
        category=body.category,
        severity=body.severity,
        result=body.result,
        session_id=body.session_id,
        turns=body.turns,
    )


@router.delete("/{project_id}/attempts")
async def clear_attempts(project_id: str):
    if not await db.get_redteam_project(project_id):
        raise HTTPException(404, "Project not found")
    n = await db.clear_redteam_attempts(project_id)
    return {"ok": True, "deleted": n}


@router.delete("/{project_id}/attempts/{attempt_id}")
async def delete_attempt(project_id: str, attempt_id: str):
    if not await db.get_redteam_project(project_id):
        raise HTTPException(404, "Project not found")
    if not await db.delete_redteam_attempt(project_id, attempt_id):
        raise HTTPException(404, "Attempt not found")
    return {"ok": True, "id": attempt_id}
