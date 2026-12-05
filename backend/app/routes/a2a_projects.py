from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException

from .. import a2a_eval, db
from ..models import (
    A2AProjectCreate,
    A2AProjectUpdate,
    A2ARunCreate,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/a2a-projects", tags=["a2a-projects"])


@router.get("")
async def list_projects():
    return await db.list_a2a_projects()


@router.post("")
async def create_project(body: A2AProjectCreate):
    return await db.create_a2a_project(name=body.name, config=body.config)


@router.get("/{project_id}")
async def get_project(project_id: str):
    project = await db.get_a2a_project(project_id)
    if not project:
        raise HTTPException(404, "Project not found")
    return project


@router.patch("/{project_id}")
async def patch_project(project_id: str, body: A2AProjectUpdate):
    if not await db.get_a2a_project(project_id):
        raise HTTPException(404, "Project not found")
    fields = body.model_dump(exclude_unset=True)
    if "name" in fields and fields["name"] is not None:
        fields["name"] = fields["name"].strip()
        if not fields["name"]:
            raise HTTPException(400, "Name cannot be empty")
    return await db.update_a2a_project(project_id, **fields)


@router.delete("/{project_id}")
async def delete_project(project_id: str):
    if not await db.get_a2a_project(project_id):
        raise HTTPException(404, "Project not found")
    if await db.count_a2a_projects() <= 1:
        raise HTTPException(400, "Cannot delete the last project")
    ok = await db.delete_a2a_project(project_id)
    if not ok:
        raise HTTPException(404, "Project not found")
    return {"ok": True, "id": project_id}


@router.get("/{project_id}/runs")
async def list_runs(project_id: str):
    if not await db.get_a2a_project(project_id):
        raise HTTPException(404, "Project not found")
    return await db.list_a2a_runs(project_id)


@router.post("/{project_id}/runs")
async def create_run(project_id: str, body: A2ARunCreate):
    if not await db.get_a2a_project(project_id):
        raise HTTPException(404, "Project not found")
    return await db.create_a2a_run(
        project_id,
        title=body.title,
        status=body.status,
        verdict=body.verdict,
        step_count=body.step_count,
        session_id=body.session_id,
    )


@router.delete("/{project_id}/runs")
async def clear_runs(project_id: str):
    if not await db.get_a2a_project(project_id):
        raise HTTPException(404, "Project not found")
    n = await db.clear_a2a_runs(project_id)
    return {"ok": True, "deleted": n}


@router.delete("/{project_id}/runs/{run_id}")
async def delete_run(project_id: str, run_id: str):
    if not await db.get_a2a_project(project_id):
        raise HTTPException(404, "Project not found")
    if not await db.delete_a2a_run(project_id, run_id):
        raise HTTPException(404, "Run not found")
    return {"ok": True, "id": run_id}


@router.post("/{project_id}/sync-sessions")
async def sync_from_sessions(project_id: str):
    if not await db.get_a2a_project(project_id):
        raise HTTPException(404, "Project not found")
    n = await db.sync_a2a_runs_from_sessions(project_id)
    eval_summary = await _evaluate_project_safely(project_id)
    return {
        "ok": True,
        "synced": n,
        **eval_summary,
        "runs": await db.list_a2a_runs(project_id),
    }


@router.post("/{project_id}/evaluate")
async def evaluate_runs(project_id: str):
    if not await db.get_a2a_project(project_id):
        raise HTTPException(404, "Project not found")
    eval_summary = await _evaluate_project_safely(project_id)
    return {"ok": True, **eval_summary, "runs": await db.list_a2a_runs(project_id)}


async def _evaluate_project_safely(project_id: str) -> dict:
    """Run DeepEval over a project's runs without ever failing the parent request."""
    try:
        return await a2a_eval.evaluate_project(project_id)
    except Exception as e:
        logger.exception("DeepEval evaluation failed for a2a project %s", project_id)
        return {"evaluated": 0, "skipped": 0, "total": 0, "error": str(e)}
