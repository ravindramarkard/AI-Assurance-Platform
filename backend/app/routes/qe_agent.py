"""QE Agent Console routes — connect SCM projects, analyse merge requests, run regression."""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response

from .. import blob_store, db
from .. import atlassian
from ..models import (
    QeBulkMrRequest,
    QeCommentRequest,
    QeFullSuiteRunRequest,
    QeIntegrationTestRequest,
    QeProjectCreate,
    QeProjectScheduleUpdate,
    QeProjectUpdate,
    QeRunRequest,
)
from ..qe_agent import coverage, report, service, workspace
from ..qe_agent import testrail as testrail_client
from ..qe_agent.scm.factory import build_provider

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/qe", tags=["qe-agent"])

_MAX_SCRIPT_BYTES = 512_000


def _safe_under(root: Path, candidate: Path) -> Path | None:
    """Resolve candidate and return it only if it stays under root."""
    try:
        root_r = root.resolve()
        cand_r = candidate.resolve()
    except OSError:
        return None
    if cand_r != root_r and root_r not in cand_r.parents:
        return None
    return cand_r


def _read_script_file(path: Path) -> dict:
    if not path.is_file():
        raise HTTPException(404, "Script file not found on disk")
    size = path.stat().st_size
    if size > _MAX_SCRIPT_BYTES:
        raise HTTPException(413, f"Script too large ({size} bytes)")
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise HTTPException(500, f"Failed to read script: {exc}") from exc
    return {
        "path": str(path),
        "name": path.name,
        "language": "typescript" if path.suffix in {".ts", ".tsx"} else "plaintext",
        "size": size,
        "content": content,
    }


def _mask_secret(value: str | None) -> str:
    s = str(value or "")
    if not s:
        return ""
    if len(s) <= 6:
        return "••••"
    return s[:3] + "••••" + s[-2:]


def _public_project(project: dict) -> dict:
    """Mask secret config fields (e.g. access_token) before returning to the client."""
    cfg = dict(project.get("config") or {})
    for key in db.QE_SECRET_KEYS:
        raw = str(cfg.get(key) or "").strip()
        cfg[f"has_{key}"] = bool(raw)
        if raw:
            cfg[key] = _mask_secret(raw)
        else:
            cfg[key] = ""
    return {**project, "config": cfg}


@router.get("/projects")
async def list_projects():
    return [_public_project(p) for p in await db.list_qe_projects()]


@router.post("/projects")
async def create_project(body: QeProjectCreate):
    p = await db.create_qe_project(name=body.name.strip(), config=body.config)
    return _public_project(p)


@router.get("/projects/{project_id}")
async def get_project(project_id: str):
    p = await db.get_qe_project(project_id)
    if not p:
        raise HTTPException(404, "Project not found")
    return _public_project(p)


@router.patch("/projects/{project_id}")
async def patch_project(project_id: str, body: QeProjectUpdate):
    if not await db.get_qe_project(project_id):
        raise HTTPException(404, "Project not found")
    fields = body.model_dump(exclude_unset=True)
    if "name" in fields and fields["name"]:
        fields["name"] = fields["name"].strip()
    updated = await db.update_qe_project(project_id, **fields)
    return _public_project(updated) if updated else updated


@router.delete("/projects/{project_id}")
async def delete_project(project_id: str):
    ok = await db.delete_qe_project(project_id)
    if not ok:
        raise HTTPException(404, "Project not found")
    try:
        await blob_store.delete_qe_project_blobs(project_id)
    except Exception:
        logger.exception("failed to clear QE project blobs %s", project_id)
    try:
        workspace.cleanup(project_id)
    except Exception:
        logger.exception("failed to clear QE workspace %s", project_id)
    return {"ok": True, "id": project_id}


@router.post("/projects/{project_id}/test-connection")
async def test_connection(project_id: str):
    try:
        return await service.test_connection(project_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        logger.exception("QE test connection failed")
        raise HTTPException(400, str(exc)) from exc


@router.post("/projects/{project_id}/integrations/test")
async def test_integration(project_id: str, body: QeIntegrationTestRequest):
    """Validate TestRail, Jira, or Confluence credentials on this QE project."""
    project = await db.get_qe_project(project_id)
    if not project:
        raise HTTPException(404, "Project not found")
    cfg = project.get("config") or {}
    dep = str(cfg.get("atlassian_deployment") or "cloud").strip().lower()
    if dep not in ("cloud", "server"):
        dep = "cloud"

    try:
        if body.service == "testrail":
            base = str(cfg.get("testrail_base_url") or "").strip()
            email = str(cfg.get("testrail_email") or "").strip()
            key = str(cfg.get("testrail_api_key") or "").strip()
            if not base or not email or not key:
                raise HTTPException(400, "Set TestRail base URL, email, and API key first")
            result = await testrail_client.test_testrail(base, email, key)
            projects = []
            try:
                projects = await testrail_client.get_projects(base, email, key)
            except Exception:
                logger.debug("TestRail project list skipped", exc_info=True)
            return {**result, "projects": projects}

        if body.service == "jira":
            base = str(cfg.get("jira_base_url") or "").strip()
            user = str(cfg.get("jira_email") or "").strip()
            token = str(cfg.get("jira_api_token") or "").strip()
            if not base or not user or not token:
                raise HTTPException(400, "Set Jira base URL, email/username, and API token/password first")
            result = await atlassian.test_jira(base, user, token, deployment=dep)  # type: ignore[arg-type]
            return {
                "ok": True,
                "service": "jira",
                "display_name": result.get("display_name") or result.get("email") or user,
                **{k: v for k, v in result.items() if k not in ("ok",)},
            }

        # confluence
        base = str(cfg.get("confluence_base_url") or cfg.get("jira_base_url") or "").strip()
        user = str(cfg.get("confluence_email") or cfg.get("jira_email") or "").strip()
        token = str(cfg.get("confluence_api_token") or "").strip()
        if not token and cfg.get("jira_api_token"):
            # Allow reusing Jira token when Confluence token not set separately
            token = str(cfg.get("jira_api_token") or "").strip()
        if not base or not user or not token:
            raise HTTPException(
                400,
                "Set Confluence base URL, email/username, and API token/password first",
            )
        result = await atlassian.test_confluence(base, user, token, deployment=dep)  # type: ignore[arg-type]
        return {
            "ok": True,
            "service": "confluence",
            "display_name": result.get("display_name") or result.get("email") or user,
            **{k: v for k, v in result.items() if k not in ("ok",)},
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("QE integration test failed (%s)", body.service)
        raise HTTPException(400, str(exc)) from exc


@router.get("/projects/{project_id}/repos")
async def list_repos(project_id: str):
    try:
        return await service.list_repos(project_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        logger.exception("QE list repos failed")
        raise HTTPException(400, str(exc)) from exc


@router.get("/projects/{project_id}/merge-requests")
async def list_merge_requests(project_id: str, state: str = "opened", sync: bool = True):
    if not await db.get_qe_project(project_id):
        raise HTTPException(404, "Project not found")
    try:
        if sync:
            mrs = await service.sync_merge_requests(project_id, state=state)
        else:
            mrs = await db.list_qe_merge_requests(project_id, state=state)
        # Annotate each MR with tested/running/untested for the current head_sha.
        return await service.enrich_mrs_with_test_status(project_id, mrs)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        logger.exception("QE list merge requests failed")
        raise HTTPException(400, str(exc)) from exc


@router.post("/projects/{project_id}/merge-requests/analyze-bulk")
async def analyze_merge_requests_bulk(project_id: str, body: QeBulkMrRequest):
    """Analyze multiple MRs in parallel (no execution)."""
    if not await db.get_qe_project(project_id):
        raise HTTPException(404, "Project not found")
    try:
        results = await service.analyze_merge_requests_bulk(project_id, body.mr_refs)
        ok = sum(1 for r in results if r.get("ok"))
        return {"ok": True, "total": len(results), "succeeded": ok, "results": results}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        logger.exception("QE bulk analyze failed")
        raise HTTPException(400, str(exc)) from exc


@router.post("/projects/{project_id}/merge-requests/run-bulk")
async def run_merge_requests_bulk(project_id: str, body: QeBulkMrRequest):
    """Start independent pipelines for several MRs at once (concurrent-safe workspaces)."""
    if not await db.get_qe_project(project_id):
        raise HTTPException(404, "Project not found")
    try:
        options = body.model_dump(exclude_unset=True, exclude={"mr_refs"})
        runs = await service.create_runs_bulk(project_id, body.mr_refs, options=options or None)
        return {"ok": True, "total": len(runs), "runs": runs}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        logger.exception("QE bulk run failed")
        raise HTTPException(400, str(exc)) from exc


@router.post("/projects/{project_id}/merge-requests/{mr_ref}/analyze")
async def analyze_merge_request(project_id: str, mr_ref: str):
    if not await db.get_qe_project(project_id):
        raise HTTPException(404, "Project not found")
    try:
        return await service.analyze_merge_request(project_id, mr_ref)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        logger.exception("QE analyze failed")
        raise HTTPException(400, str(exc)) from exc


@router.post("/projects/{project_id}/merge-requests/{mr_ref}/run")
async def run_merge_request(project_id: str, mr_ref: str, body: QeRunRequest | None = None):
    if not await db.get_qe_project(project_id):
        raise HTTPException(404, "Project not found")
    try:
        options = body.model_dump(exclude_unset=True) if body else {}
        return await service.create_run(project_id, mr_ref, options=options)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/projects/{project_id}/tests")
async def list_tests(project_id: str, source: str | None = None):
    if not await db.get_qe_project(project_id):
        raise HTTPException(404, "Project not found")
    return await db.list_qe_tests(project_id, source=source)


@router.get("/projects/{project_id}/tests/tree")
async def tests_tree(project_id: str):
    """Tree of library tests (by feature/source) plus generated Playwright specs on disk."""
    if not await db.get_qe_project(project_id):
        raise HTTPException(404, "Project not found")

    tests = await db.list_qe_tests(project_id)
    root = workspace.workspace_root(project_id)

    # --- Library branch ---
    by_source: dict[str, dict[str, list[dict]]] = {}
    for te in tests:
        source = str(te.get("source") or "unknown")
        feats = te.get("features") or []
        feature = str(feats[0]) if feats else "Uncategorized"
        by_source.setdefault(source, {}).setdefault(feature, []).append(
            {
                "kind": "test",
                "id": te["id"],
                "title": te.get("title") or te.get("path") or te["id"],
                "path": te.get("path") or "",
                "source": source,
                "last_result": te.get("last_result"),
                "features": feats,
                "script_ref": {"type": "library", "test_id": te["id"]},
            }
        )

    source_labels = {
        "existing": "Repo specs (indexed)",
        "generated_promoted": "Generated & promoted",
        "generated": "Generated",
        "unknown": "Other",
    }
    library_children: list[dict] = []
    for source, features in sorted(by_source.items(), key=lambda x: x[0]):
        feature_nodes = []
        for feature, items in sorted(features.items(), key=lambda x: x[0].lower()):
            items_sorted = sorted(items, key=lambda x: str(x.get("title") or "").lower())
            feature_nodes.append(
                {
                    "kind": "group",
                    "id": f"lib:{source}:{feature}",
                    "label": feature,
                    "count": len(items_sorted),
                    "children": items_sorted,
                }
            )
        library_children.append(
            {
                "kind": "group",
                "id": f"lib:{source}",
                "label": source_labels.get(source, source),
                "count": sum(n["count"] for n in feature_nodes),
                "children": feature_nodes,
            }
        )

    # --- Generated-on-disk branch ---
    generated_root = root / "generated"
    run_nodes: list[dict] = []
    if generated_root.is_dir():
        for run_dir in sorted(generated_root.iterdir(), key=lambda p: p.name, reverse=True):
            if not run_dir.is_dir():
                continue
            specs = sorted(run_dir.glob("*.spec.ts"), key=lambda p: p.name.lower())
            if not specs:
                continue
            children = [
                {
                    "kind": "script",
                    "id": f"gen:{run_dir.name}:{spec.name}",
                    "title": spec.name,
                    "path": str(spec),
                    "source": "generated",
                    "last_result": None,
                    "features": [],
                    "script_ref": {
                        "type": "generated",
                        "run_id": run_dir.name,
                        "file": spec.name,
                    },
                }
                for spec in specs
            ]
            run_nodes.append(
                {
                    "kind": "group",
                    "id": f"gen:{run_dir.name}",
                    "label": f"Run {run_dir.name[:8]}…",
                    "count": len(children),
                    "run_id": run_dir.name,
                    "children": children,
                }
            )

    runner_specs_dir = root / "runner" / "specs"
    runner_children: list[dict] = []
    if runner_specs_dir.is_dir():
        for spec in sorted(runner_specs_dir.glob("*.spec.ts"), key=lambda p: p.name.lower()):
            runner_children.append(
                {
                    "kind": "script",
                    "id": f"runner:{spec.name}",
                    "title": spec.name,
                    "path": str(spec),
                    "source": "runner",
                    "last_result": None,
                    "features": [],
                    "script_ref": {"type": "runner", "file": spec.name},
                }
            )

    tree: list[dict] = [
        {
            "kind": "group",
            "id": "library",
            "label": "Test library",
            "count": len(tests),
            "children": library_children,
        },
        {
            "kind": "group",
            "id": "generated",
            "label": "Generated Playwright scripts",
            "count": sum(n["count"] for n in run_nodes),
            "children": run_nodes,
        },
    ]
    if runner_children:
        tree.append(
            {
                "kind": "group",
                "id": "runner",
                "label": "Last runner specs",
                "count": len(runner_children),
                "children": runner_children,
            }
        )

    return {"project_id": project_id, "tree": tree}


@router.get("/projects/{project_id}/tests/{test_id}/script")
async def get_test_script(project_id: str, test_id: str):
    if not await db.get_qe_project(project_id):
        raise HTTPException(404, "Project not found")
    te = await db.get_qe_test(test_id)
    if not te or te.get("project_id") != project_id:
        raise HTTPException(404, "Test not found")
    path_str = str(te.get("path") or "").strip()
    if not path_str:
        raise HTTPException(404, "Test has no script path")
    root = workspace.workspace_root(project_id)
    safe = _safe_under(root, Path(path_str))
    if safe is None:
        # Allow absolute paths that still resolve under the workspace when relative
        safe = _safe_under(root, root / path_str)
    if safe is None:
        raise HTTPException(403, "Script path is outside the project workspace")
    payload = _read_script_file(safe)
    return {
        **payload,
        "test_id": test_id,
        "title": te.get("title"),
        "source": te.get("source"),
        "features": te.get("features") or [],
        "last_result": te.get("last_result"),
    }


@router.get("/projects/{project_id}/scripts")
async def get_script_by_ref(
    project_id: str,
    type: str = Query(..., description="library | generated | runner"),
    test_id: str | None = None,
    run_id: str | None = None,
    file: str | None = None,
):
    """Fetch Playwright script content by tree script_ref."""
    if not await db.get_qe_project(project_id):
        raise HTTPException(404, "Project not found")
    root = workspace.workspace_root(project_id)

    if type == "library":
        if not test_id:
            raise HTTPException(400, "test_id required for library scripts")
        return await get_test_script(project_id, test_id)

    if type == "generated":
        if not run_id or not file:
            raise HTTPException(400, "run_id and file required for generated scripts")
        if "/" in file or "\\" in file or file.startswith(".") or not file.endswith(".spec.ts"):
            raise HTTPException(400, "Invalid file name")
        if "/" in run_id or "\\" in run_id or ".." in run_id:
            raise HTTPException(400, "Invalid run_id")
        path = root / "generated" / run_id / file
        safe = _safe_under(root / "generated", path)
        if safe is None:
            raise HTTPException(403, "Script path is outside generated/")
        payload = _read_script_file(safe)
        return {**payload, "run_id": run_id, "source": "generated"}

    if type == "runner":
        if not file:
            raise HTTPException(400, "file required for runner scripts")
        if "/" in file or "\\" in file or file.startswith(".") or not file.endswith(".spec.ts"):
            raise HTTPException(400, "Invalid file name")
        path = root / "runner" / "specs" / file
        safe = _safe_under(root / "runner" / "specs", path)
        if safe is None:
            raise HTTPException(403, "Script path is outside runner/specs")
        payload = _read_script_file(safe)
        return {**payload, "source": "runner"}

    raise HTTPException(400, "type must be library, generated, or runner")


@router.post("/projects/{project_id}/tests/reindex")
async def reindex_tests(project_id: str):
    project = await db.get_qe_project(project_id)
    if not project:
        raise HTTPException(404, "Project not found")
    repo_root = workspace.repo_dir(project_id)
    if not (repo_root / ".git").exists():
        raise HTTPException(400, "No repository checked out yet — analyze or run a merge request first")
    n = await coverage.index_repo_tests(project_id, repo_root, test_globs=project["config"].get("test_globs"))
    return {"ok": True, "indexed": n}


@router.delete("/projects/{project_id}/tests/{test_id}")
async def delete_test(project_id: str, test_id: str):
    ok = await db.delete_qe_test(test_id)
    if not ok:
        raise HTTPException(404, "Test not found")
    return {"ok": True, "id": test_id}


@router.post("/projects/{project_id}/learn")
async def learn_now(project_id: str):
    if not await db.get_qe_project(project_id):
        raise HTTPException(404, "Project not found")
    try:
        n = await service.learn_from_merged(project_id)
        return {"ok": True, "promoted": n}
    except Exception as exc:
        logger.exception("QE learn failed")
        raise HTTPException(400, str(exc)) from exc


@router.post("/projects/{project_id}/full-suite/run")
async def run_full_suite(project_id: str, body: QeFullSuiteRunRequest = QeFullSuiteRunRequest()):
    """After merge: promote/build full test cases, then run the entire regression library."""
    if not await db.get_qe_project(project_id):
        raise HTTPException(404, "Project not found")
    options: dict = {}
    if body.review_url:
        options["review_url"] = body.review_url
    if body.headed is not None:
        options["headed"] = body.headed
    try:
        run = await service.create_full_suite_run(
            project_id, mr_ref=body.mr_ref, options=options
        )
        return run
    except Exception as exc:
        logger.exception("QE full-suite run failed")
        raise HTTPException(400, str(exc)) from exc


@router.get("/projects/{project_id}/history")
async def history(project_id: str):
    if not await db.get_qe_project(project_id):
        raise HTTPException(404, "Project not found")
    return await db.list_qe_runs(project_id)


@router.delete("/projects/{project_id}/history")
async def clear_history(project_id: str):
    if not await db.get_qe_project(project_id):
        raise HTTPException(404, "Project not found")
    n = await db.clear_qe_runs(project_id)
    return {"ok": True, "deleted": n}


@router.get("/projects/{project_id}/schedule")
async def get_schedule(project_id: str):
    try:
        return await service.get_project_schedule(project_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.put("/projects/{project_id}/schedule")
async def put_schedule(project_id: str, body: QeProjectScheduleUpdate):
    try:
        return await service.upsert_project_schedule(
            project_id,
            enabled=body.enabled,
            schedule=body.schedule,
            mr_ref=body.mr_ref,
            auto_run_mode=body.auto_run_mode,
        )
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post("/projects/{project_id}/schedule/run")
async def run_schedule_now(project_id: str):
    try:
        return await service.run_project_schedule_now(project_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/runs/{run_id}")
async def get_run(run_id: str):
    run = await db.get_qe_run(run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    return run


@router.get("/runs/{run_id}/events")
async def get_run_events(run_id: str):
    if not await db.get_qe_run(run_id):
        raise HTTPException(404, "Run not found")
    return await db.list_qe_run_events(run_id)


@router.post("/runs/{run_id}/cancel")
async def cancel_run_route(run_id: str):
    run = await service.cancel_run(run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    return run


@router.get("/runs/{run_id}/report")
async def get_run_report(run_id: str):
    try:
        meta = await report.get_run_report(run_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    meta["report_url"] = f"/api/qe/runs/{run_id}/report/view"
    return meta


@router.get("/runs/{run_id}/report/view")
async def view_run_report(run_id: str):
    run = await db.get_qe_run(run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    summary = run.get("summary") or {}
    logical = summary.get("report_html_path") or "index.html"
    row = await blob_store.get_qe_run_blob(run_id, logical)
    if not row:
        raise HTTPException(404, "Report not generated yet")
    return Response(
        content=row["content"],
        media_type="text/html; charset=utf-8",
        headers={
            "Content-Disposition": f'inline; filename="qe-report-{run_id}.html"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/runs/{run_id}/report/files/{path:path}")
async def get_run_report_file(run_id: str, path: str):
    row = await blob_store.get_qe_run_blob(run_id, path)
    if not row:
        raise HTTPException(404, "File not found")
    return Response(content=row["content"], media_type=row.get("content_type") or "application/octet-stream")


@router.post("/runs/{run_id}/comment")
async def post_comment(run_id: str, body: QeCommentRequest | None = None):
    run = await db.get_qe_run(run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    project = await db.get_qe_project(run["project_id"])
    if not project:
        raise HTTPException(404, "Project not found")
    mr = await db.get_qe_merge_request(run["mr_id"]) if run.get("mr_id") else None
    if not mr:
        raise HTTPException(400, "Run has no associated merge request")

    summary = run.get("summary") or {}
    coverage_summary = summary.get("coverage") or {}
    text = (body.text if body and body.text else None) or report.build_comment_markdown(
        analysis=summary.get("analysis") or {},
        coverage={
            "reused": coverage_summary.get("reused") or [],
            "to_generate": coverage_summary.get("generated") or [],
        },
        run_result=summary.get("run_result") or {},
        report_url=f"/api/qe/runs/{run_id}/report/view",
    )
    provider = build_provider(project["config"])
    try:
        await provider.post_comment(mr.get("iid") or mr.get("external_id"), text)
    except Exception as exc:
        raise HTTPException(400, f"Failed to post comment: {exc}") from exc
    return {"ok": True}
