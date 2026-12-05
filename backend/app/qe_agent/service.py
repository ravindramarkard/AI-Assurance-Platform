"""QE Agent orchestration — fetch MR, analyse, map coverage, generate, execute, report.

Open-MR runs target the deployed review / preview URL from GitLab/GitHub (or the MR
description). Diff + description come from the SCM API — no git clone is required
unless project config sets clone_repo_for_run=true (legacy local-index path).
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .. import db
from ..ws import bus
from . import coverage, generate as gen, memory, report, runner, workspace
from .analyze import analyze_diff
from .review_env import resolve_review_url
from .scm.base import DiffFile, MergeRequestInfo
from .scm.factory import build_provider

logger = logging.getLogger(__name__)

# Tracks in-flight run tasks so cancel_run() can actually interrupt them.
_RUN_TASKS: dict[str, asyncio.Task] = {}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _cfg(project: dict[str, Any]) -> dict[str, Any]:
    return project.get("config") or {}


async def _emit_run(run_id: str, event_type: str, payload: dict[str, Any]) -> None:
    ev = await db.add_qe_run_event(run_id, event_type, payload)
    await bus.publish(f"qe_run:{run_id}", ev)


async def test_connection(project_id: str) -> dict[str, Any]:
    project = await db.get_qe_project(project_id)
    if not project:
        raise ValueError("Project not found")
    provider = build_provider(_cfg(project))
    return await provider.test_connection()


async def list_repos(project_id: str) -> list[dict[str, str]]:
    project = await db.get_qe_project(project_id)
    if not project:
        raise ValueError("Project not found")
    provider = build_provider(_cfg(project))
    return await provider.list_repos()


async def sync_merge_requests(project_id: str, *, state: str = "opened") -> list[dict[str, Any]]:
    project = await db.get_qe_project(project_id)
    if not project:
        raise ValueError("Project not found")
    provider = build_provider(_cfg(project))
    try:
        mrs = await provider.list_merge_requests(state=state)
    except Exception as exc:
        # Rate limits / transient SCM errors: keep working from last successful sync.
        msg = str(exc).lower()
        if "rate limit" in msg or "403" in msg:
            logger.warning(
                "QE MR sync rate-limited for project %s; returning cached MRs (%s)",
                project_id,
                exc,
            )
            cached = await db.list_qe_merge_requests(project_id, state=state)
            if cached:
                return cached
        raise
    out = []
    for mr in mrs:
        row = await db.upsert_qe_merge_request(project_id, mr.to_row())
        out.append(row)
    return out


async def get_mr_diff_files(project_id: str, mr_ref: str) -> tuple[MergeRequestInfo, list[DiffFile]]:
    project = await db.get_qe_project(project_id)
    if not project:
        raise ValueError("Project not found")
    provider = build_provider(_cfg(project))
    info = await provider.get_merge_request(mr_ref)
    files = await provider.get_diff(mr_ref)
    return info, files


async def analyze_merge_request(project_id: str, mr_ref: str) -> dict[str, Any]:
    """Analysis-only: fetch MR + diff via SCM API, propose coverage — no clone, no execution."""
    project = await db.get_qe_project(project_id)
    if not project:
        raise ValueError("Project not found")
    cfg = _cfg(project)
    info, files = await get_mr_diff_files(project_id, mr_ref)
    description = str(info.raw.get("description") or info.raw.get("body") or "")
    review_url = resolve_review_url(
        info_review_url=info.review_url,
        mr_description=description,
        review_url_template=str(cfg.get("review_url_template") or ""),
        mr_iid=info.iid,
        branch=info.source_branch,
        head_sha=info.head_sha,
    )
    if review_url and not info.review_url:
        info.review_url = review_url
    await db.upsert_qe_merge_request(project_id, info.to_row())
    analysis = await analyze_diff(files, mr_title=info.title, mr_description=description)
    plan = await coverage.plan_coverage(project_id, analysis.get("scenarios") or [])
    return {
        "mr": info.to_row(),
        "analysis": analysis,
        "coverage": plan,
        "review_url": review_url,
    }


async def mr_test_coverage(project_id: str, mr_row: dict[str, Any]) -> dict[str, Any]:
    """Has this open MR already been tested (or is running) at its current head_sha?"""
    mr_id = str(mr_row.get("id") or "")
    head_sha = str(mr_row.get("head_sha") or "").strip()
    covering = await db.find_qe_run_covering_mr_sha(
        project_id, mr_id=mr_id, head_sha=head_sha
    )
    if not covering:
        return {
            "tested": False,
            "test_status": "untested",
            "tested_run_id": None,
            "tested_head_sha": head_sha or None,
        }
    status = str(covering.get("status") or "")
    return {
        "tested": status == "completed",
        "test_status": "running" if status == "running" else "tested",
        "tested_run_id": covering.get("id"),
        "tested_head_sha": head_sha or None,
        "tested_at": covering.get("finished_at") or covering.get("started_at"),
    }


async def enrich_mrs_with_test_status(
    project_id: str, mrs: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for mr in mrs:
        cov = await mr_test_coverage(project_id, mr)
        out.append({**mr, **cov})
    return out


async def create_run(project_id: str, mr_ref: str, *, options: dict[str, Any] | None = None) -> dict[str, Any]:
    project = await db.get_qe_project(project_id)
    if not project:
        raise ValueError("Project not found")
    mrs = await db.list_qe_merge_requests(project_id)
    mr_row = next(
        (m for m in mrs if m.get("iid") == str(mr_ref) or m.get("external_id") == str(mr_ref)), None
    )
    run = await db.create_qe_run(project_id, mr_id=mr_row["id"] if mr_row else None)
    await db.update_qe_run(run["id"], status="running", stage="fetch_mr")
    task = asyncio.create_task(_run_job(project_id, run["id"], mr_ref, options or {}))
    _RUN_TASKS[run["id"]] = task
    return await db.get_qe_run(run["id"])  # type: ignore[return-value]


async def create_runs_bulk(
    project_id: str,
    mr_refs: list[str],
    *,
    options: dict[str, Any] | None = None,
    skip_already_tested: bool = False,
) -> list[dict[str, Any]]:
    """Start one independent pipeline per MR ref (safe to run concurrently).

    When ``skip_already_tested`` is True (automatic schedules), MRs whose current
    ``head_sha`` already has a completed/running run are skipped.
    """
    refs = [str(r).strip() for r in mr_refs if str(r).strip()]
    # de-dupe while preserving order
    seen: set[str] = set()
    refs = [r for r in refs if not (r in seen or seen.add(r))]
    if not refs:
        raise ValueError("No merge request refs provided")
    if len(refs) > 20:
        raise ValueError("At most 20 merge requests can be started at once")

    mrs = await db.list_qe_merge_requests(project_id)
    by_ref = {
        str(m.get("iid") or ""): m for m in mrs
    }
    by_ref.update({str(m.get("external_id") or ""): m for m in mrs})

    runs: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for ref in refs:
        mr_row = by_ref.get(ref)
        if skip_already_tested and mr_row:
            cov = await mr_test_coverage(project_id, mr_row)
            if cov.get("test_status") in ("tested", "running"):
                skipped.append(
                    {
                        "mr_ref": ref,
                        "reason": cov.get("test_status"),
                        "run_id": cov.get("tested_run_id"),
                        "head_sha": cov.get("tested_head_sha"),
                    }
                )
                logger.info(
                    "QE skip MR %s — already %s at %s",
                    ref,
                    cov.get("test_status"),
                    (cov.get("tested_head_sha") or "")[:8],
                )
                continue
        runs.append(await create_run(project_id, ref, options=options))
    if skip_already_tested and not runs and skipped:
        logger.info("QE bulk: all %s MR(s) already tested/running — nothing to start", len(skipped))
    return runs


async def analyze_merge_requests_bulk(project_id: str, mr_refs: list[str]) -> list[dict[str, Any]]:
    """Analyze several MRs in parallel (diff via SCM API — no shared checkout)."""
    refs = [str(r).strip() for r in mr_refs if str(r).strip()]
    seen: set[str] = set()
    refs = [r for r in refs if not (r in seen or seen.add(r))]
    if not refs:
        raise ValueError("No merge request refs provided")
    if len(refs) > 20:
        raise ValueError("At most 20 merge requests can be analyzed at once")

    async def _one(ref: str) -> dict[str, Any]:
        try:
            result = await analyze_merge_request(project_id, ref)
            return {"ok": True, "mr_ref": ref, **result}
        except Exception as exc:
            logger.exception("bulk analyze failed for %s", ref)
            return {"ok": False, "mr_ref": ref, "error": str(exc)}

    return list(await asyncio.gather(*[_one(r) for r in refs]))


async def _run_job(project_id: str, run_id: str, mr_ref: str, options: dict[str, Any]) -> None:
    try:
        project = await db.get_qe_project(project_id)
        if not project:
            raise ValueError("Project not found")
        cfg = _cfg(project)

        async def stage(name: str, message: str = "") -> None:
            await db.update_qe_run(run_id, stage=name)
            await _emit_run(run_id, "stage", {"stage": name, "message": message})

        provider = build_provider(cfg)

        await stage("fetch_mr", "Fetching merge request details…")
        info = await provider.get_merge_request(mr_ref)
        files = await provider.get_diff(mr_ref)
        description = str(info.raw.get("description") or info.raw.get("body") or "")
        review_url = resolve_review_url(
            options=options,
            info_review_url=info.review_url,
            mr_description=description,
            review_url_template=str(cfg.get("review_url_template") or ""),
            mr_iid=info.iid,
            branch=info.source_branch,
            head_sha=info.head_sha,
        )
        if review_url and not info.review_url:
            info.review_url = review_url
        mr_row = await db.upsert_qe_merge_request(project_id, info.to_row())
        # Persist head_sha early so concurrent/auto schedules can detect "already testing".
        await db.update_qe_run(
            run_id,
            mr_id=mr_row["id"],
            summary={"head_sha": info.head_sha, "mr": info.to_row(), "review_url": review_url},
        )

        # Default: no clone — MR diff/description/deploy URL come from GitLab/GitHub.
        # Opt-in clone_repo_for_run only when you need a fresh on-disk index of repo specs.
        force_clone = bool(
            options.get("clone_repo")
            if "clone_repo" in options
            else cfg.get("clone_repo_for_run", False)
        )
        repo_root: Path | None = None
        if force_clone:
            await stage("checkout", f"Checking out {info.source_branch or info.head_sha[:8]}…")
            clone_url = await provider.clone_auth_url()
            await workspace.checkout_ref(
                project_id,
                clone_url,
                ref=info.source_branch or info.head_sha,
                default_branch=str(cfg.get("default_branch") or "main"),
                fallback_refs=[provider.pull_ref(info.iid), info.head_sha],
                run_id=run_id,
            )
            repo_root = workspace.repo_dir(project_id, run_id=run_id)
        else:
            await stage("checkout", "Skipped git clone — using MR API + review app URL")
            shared = workspace.repo_dir(project_id)
            if (shared / ".git").exists():
                repo_root = shared

        await stage("analyze", "Analysing MR diff / description and mapping affected features…")
        analysis = await analyze_diff(files, mr_title=info.title, mr_description=description)
        await _emit_run(run_id, "analysis", {**analysis, "review_url": review_url})

        await stage("coverage", "Checking coverage against indexed tests…")
        if repo_root is not None:
            await coverage.index_repo_tests(project_id, repo_root, test_globs=cfg.get("test_globs"))
        plan = await coverage.plan_coverage(project_id, analysis.get("scenarios") or [])
        await _emit_run(
            run_id,
            "coverage",
            {
                "reused": len(plan["reused"]),
                "to_generate": len(plan["to_generate"]),
                "cloned": force_clone,
                "review_url": review_url,
            },
        )

        reuse_only = bool(options.get("reuse_only") if "reuse_only" in options else cfg.get("reuse_only"))
        want_generate = bool(options.get("generate") if "generate" in options else cfg.get("generate_tests", True))
        generated_specs: list[dict[str, Any]] = []
        if plan["to_generate"] and not reuse_only and want_generate:
            await stage("generate", f"Generating {len(plan['to_generate'])} new Playwright test(s)…")
            out_dir = workspace.workspace_root(project_id) / "generated" / run_id
            generated_specs = await gen.generate_specs(plan["to_generate"], out_dir=out_dir)
            await _emit_run(run_id, "generated", {"specs": generated_specs})

        if not review_url:
            raise ValueError(
                "No deployed / review application URL found for this merge request. "
                "Put the temp app link in the MR description, ensure GitLab Review Apps / "
                "GitHub deployments expose an environment URL, pass review_url when running, "
                "or set review_url_template (e.g. https://review-{mr_iid}.example.com)."
            )

        default_ref = str(cfg.get("default_branch") or "main")
        specs_to_run: list[dict[str, Any]] = []
        for reused in plan["reused"]:
            matched = reused.get("matched_test") or {}
            path = matched.get("path")
            if not path:
                continue
            filename = Path(path).name
            if repo_root is not None:
                full = repo_root / path
                if full.is_file():
                    specs_to_run.append(
                        {"filename": filename, "path": str(full), "origin": "reused"}
                    )
                    continue
            # No local clone: pull the indexed spec via SCM Contents API.
            get_file = getattr(provider, "get_file_text", None)
            code = ""
            if callable(get_file):
                for ref in (default_ref, info.source_branch, info.head_sha):
                    if not ref:
                        continue
                    try:
                        code = await get_file(path, ref=ref)
                    except Exception:
                        code = ""
                    if code:
                        break
            if code:
                specs_to_run.append(
                    {"filename": filename, "code": code, "origin": "reused"}
                )
        for g in generated_specs:
            # typecheck is best-effort; safety gating already ran in generate_spec.
            # Run both clean and typecheck_failed specs so a missing local `tsc`
            # cannot silently zero out the whole regression suite.
            if g.get("status") in ("generated", "typecheck_failed") and (
                g.get("path") or g.get("code")
            ):
                specs_to_run.append(
                    {
                        "filename": g["filename"],
                        "path": g.get("path"),
                        "code": g.get("code"),
                        "origin": "generated",
                    }
                )

        await stage(
            "execute",
            f"Running {len(specs_to_run)} test(s) against review app {review_url}…",
        )
        login_user = str(cfg.get("login_username") or "").strip()
        login_pass = str(cfg.get("login_password") or "").strip()
        if not cfg.get("login_auto", True):
            login_user, login_pass = "", ""
        enable_heal = bool(
            options.get("enable_heal") if "enable_heal" in options else cfg.get("enable_heal", True)
        )
        max_heal_rounds = int(
            options.get("max_heal_rounds")
            if "max_heal_rounds" in options
            else cfg.get("max_heal_rounds") or 1
        )
        headed = bool(options.get("headed") if "headed" in options else cfg.get("headed", False))
        run_result = await runner.run_specs(
            project_id,
            base_url=review_url,
            specs=specs_to_run,
            timeout_s=int(cfg.get("run_timeout_s") or 900),
            login_username=login_user,
            login_password=login_pass,
            run_id=run_id,
            emit=lambda etype, payload: _emit_run(run_id, etype, payload),
            enable_heal=enable_heal,
            max_heal_rounds=max_heal_rounds,
            headed=headed,
        )
        origin_by_name = {s["filename"]: s["origin"] for s in specs_to_run}
        for t in run_result.get("results") or []:
            fname = str(t.get("file") or "").replace("\\", "/").split("/")[-1]
            t["origin"] = origin_by_name.get(fname, "unknown")

        await stage("report", "Building evidence report…")
        coverage_for_report = {"reused": plan["reused"], "to_generate": generated_specs or plan["to_generate"]}
        report_meta = await report.build_and_store_report(
            project_id=project_id,
            run_id=run_id,
            project_name=str(project.get("name") or "QE project"),
            mr=info.to_row(),
            analysis=analysis,
            coverage=coverage_for_report,
            run_result=run_result,
        )

        final_summary = {
            "analysis": analysis,
            "coverage": {"reused": plan["reused"], "generated": generated_specs},
            "run_result": {k: v for k, v in run_result.items() if k != "log_tail"},
            "report_html_path": report_meta["report_html_path"],
            "mr": info.to_row(),
        }
        await db.update_qe_run(run_id, status="completed", stage="done", summary=final_summary, finished_at=_now())
        await _emit_run(run_id, "done", {"summary": final_summary})

        want_comment = bool(options.get("post_comment") if "post_comment" in options else cfg.get("post_comment"))
        if want_comment:
            body = report.build_comment_markdown(
                analysis=analysis,
                coverage={"reused": plan["reused"], "to_generate": generated_specs},
                run_result=run_result,
                report_url=f"/api/qe/runs/{run_id}/report/view",
            )
            try:
                await provider.post_comment(mr_ref, body)
            except Exception:
                logger.exception("Failed to post QE comment to MR %s", mr_ref)

    except asyncio.CancelledError:
        await db.update_qe_run(run_id, status="cancelled", stage="cancelled", finished_at=_now())
        await _emit_run(run_id, "status", {"status": "cancelled"})
        raise
    except Exception as exc:
        logger.exception("QE run %s failed", run_id)
        await db.update_qe_run(run_id, status="failed", stage="error", error=str(exc)[:500], finished_at=_now())
        await _emit_run(run_id, "error", {"message": str(exc)[:500]})
    finally:
        _RUN_TASKS.pop(run_id, None)


async def cancel_run(run_id: str) -> dict[str, Any] | None:
    run = await db.get_qe_run(run_id)
    if not run:
        return None
    if run.get("status") in ("completed", "failed", "cancelled"):
        return run
    task = _RUN_TASKS.get(run_id)
    if task and not task.done():
        task.cancel()
        return await db.get_qe_run(run_id)
    await db.update_qe_run(run_id, status="cancelled", stage="cancelled", finished_at=_now())
    await _emit_run(run_id, "status", {"status": "cancelled"})
    return await db.get_qe_run(run_id)


async def learn_from_merged(project_id: str) -> int:
    await sync_merge_requests(project_id, state="merged")
    return await memory.check_and_learn_merged(project_id)


async def _library_specs_for_suite(
    project_id: str,
    *,
    provider: Any,
    default_branch: str,
) -> list[dict[str, Any]]:
    """Resolve every indexed / promoted test into a runnable {filename, code|path} spec."""
    from pathlib import Path

    tests = await db.list_qe_tests(project_id)
    # One file per path (multiple titles can share a .spec.ts).
    by_path: dict[str, dict[str, Any]] = {}
    for t in tests:
        path = str(t.get("path") or "").strip()
        if not path:
            continue
        by_path.setdefault(path, t)

    get_file = getattr(provider, "get_file_text", None)
    specs: list[dict[str, Any]] = []
    for path, t in by_path.items():
        filename = Path(path).name
        code = ""
        disk = Path(path)
        if disk.is_file():
            try:
                code = disk.read_text(encoding="utf-8", errors="replace")
            except OSError:
                code = ""
        if not code and callable(get_file):
            try:
                code = await get_file(path, ref=default_branch)
            except Exception:
                code = ""
        if not code:
            continue
        specs.append(
            {
                "filename": filename,
                "path": path if disk.is_file() else None,
                "code": code,
                "origin": "library",
                "title": t.get("title") or filename,
            }
        )
    return specs


async def _has_after_merge_run(project_id: str, mr_id: str) -> bool:
    runs = await db.list_qe_runs(project_id, limit=200)
    for r in runs:
        if str(r.get("mr_id") or "") != str(mr_id):
            continue
        if r.get("status") not in ("completed", "running"):
            continue
        summary = r.get("summary") if isinstance(r.get("summary"), dict) else {}
        if summary.get("trigger") == "after_merge":
            return True
    return False


async def pick_merged_mr_for_suite(
    project_id: str, *, mr_ref: str | None = None
) -> dict[str, Any] | None:
    """Latest merged MR (or a specific iid) that still needs a post-merge full suite."""
    mrs = await sync_merge_requests(project_id, state="merged")
    if not mrs:
        return None
    if mr_ref:
        ref = str(mr_ref).strip()
        return next(
            (
                m
                for m in mrs
                if str(m.get("iid") or "") == ref or str(m.get("external_id") or "") == ref
            ),
            None,
        )
    mrs_sorted = sorted(mrs, key=lambda m: m.get("updated_at") or "", reverse=True)
    for m in mrs_sorted:
        if not await _has_after_merge_run(project_id, str(m.get("id") or "")):
            return m
    return None


async def build_full_test_cases_from_mr(
    project_id: str, mr_ref: str, *, cfg: dict[str, Any]
) -> dict[str, Any]:
    """Promote prior passes + generate any still-missing scenarios into the durable library."""
    promoted = await learn_from_merged(project_id)
    info, files = await get_mr_diff_files(project_id, mr_ref)
    description = str(info.raw.get("description") or info.raw.get("body") or "")
    analysis = await analyze_diff(files, mr_title=info.title, mr_description=description)
    plan = await coverage.plan_coverage(project_id, analysis.get("scenarios") or [])
    generated: list[dict[str, Any]] = []
    want_generate = bool(cfg.get("generate_tests", True))
    if plan.get("to_generate") and want_generate:
        out_dir = workspace.workspace_root(project_id) / "generated" / "library"
        generated = await gen.generate_specs(plan["to_generate"], out_dir=out_dir)
        for g in generated:
            if g.get("status") not in ("generated", "typecheck_failed"):
                continue
            title = str(g.get("title") or g.get("filename") or "scenario")
            feature = str(g.get("feature") or "General")
            tags = memory._suite_tags(title, str(g.get("filename") or ""))
            if "regression" not in tags:
                tags.append("regression")
            row = await db.upsert_qe_test(
                project_id,
                path=str(g.get("path") or g.get("filename") or ""),
                title=title[:200],
                tags=tags,
                features=[feature],
                source="generated_suite",
            )
            await db.add_qe_test_link(row["id"], "feature", feature)
            await db.add_qe_test_link(row["id"], "file", str(g.get("path") or ""))
    return {
        "promoted": promoted,
        "generated": generated,
        "analysis": analysis,
        "coverage": plan,
        "mr": info.to_row(),
    }


async def _full_suite_job(
    project_id: str, run_id: str, mr_ref: str, options: dict[str, Any]
) -> None:
    """After-merge pipeline: build full library cases, then execute the whole suite."""
    try:
        project = await db.get_qe_project(project_id)
        if not project:
            raise ValueError("Project not found")
        cfg = _cfg(project)

        async def stage(name: str, message: str = "") -> None:
            await db.update_qe_run(run_id, stage=name)
            await _emit_run(run_id, "stage", {"stage": name, "message": message})

        provider = build_provider(cfg)
        await stage("fetch_mr", "Loading merged MR and promoting tests into the library…")
        built = await build_full_test_cases_from_mr(project_id, mr_ref, cfg=cfg)
        info_row = built.get("mr") or {}
        mrs = await db.list_qe_merge_requests(project_id)
        mr_row = next(
            (
                m
                for m in mrs
                if str(m.get("iid") or "") == str(mr_ref)
                or str(m.get("external_id") or "") == str(mr_ref)
            ),
            None,
        )
        await db.update_qe_run(
            run_id,
            mr_id=(mr_row or {}).get("id"),
            summary={
                "trigger": "after_merge",
                "head_sha": info_row.get("head_sha"),
                "mr": info_row,
                "build": {
                    "promoted": built.get("promoted"),
                    "generated_count": len(built.get("generated") or []),
                },
            },
        )
        await _emit_run(
            run_id,
            "analysis",
            {
                **(built.get("analysis") or {}),
                "promoted": built.get("promoted"),
                "generated": len(built.get("generated") or []),
            },
        )

        await stage("coverage", "Assembling full regression suite from the test library…")
        default_branch = str(cfg.get("default_branch") or "main")
        specs = await _library_specs_for_suite(
            project_id, provider=provider, default_branch=default_branch
        )
        await _emit_run(
            run_id,
            "coverage",
            {"suite_size": len(specs), "reused": len(specs), "to_generate": 0},
        )
        if not specs:
            raise ValueError(
                "No runnable tests in the library yet. Run an open-MR regression first "
                "(or enable generate_tests) so cases can be promoted after merge."
            )

        base_url = str(
            options.get("review_url")
            or cfg.get("post_merge_url")
            or cfg.get("review_url_template")
            or ""
        ).strip()
        # Template may still use {mr_iid}/{branch} — expand for default branch deploy.
        if base_url and ("{" in base_url or "$" in base_url):
            from .review_env import format_review_url_template

            base_url = format_review_url_template(
                base_url,
                mr_iid=str(info_row.get("iid") or mr_ref),
                branch=default_branch,
                head_sha=str(info_row.get("head_sha") or ""),
            )
        if not base_url:
            raise ValueError(
                "No post-merge application URL. Set Configuration → Post-merge / staging URL "
                "(the deployed app after merge), or pass review_url."
            )

        await stage("execute", f"Running full suite ({len(specs)} specs) against {base_url}…")
        login_user = str(cfg.get("login_username") or "").strip()
        login_pass = str(cfg.get("login_password") or "").strip()
        if not cfg.get("login_auto", True):
            login_user, login_pass = "", ""
        enable_heal = bool(
            options.get("enable_heal") if "enable_heal" in options else cfg.get("enable_heal", True)
        )
        headed = bool(options.get("headed") if "headed" in options else cfg.get("headed", False))
        run_result = await runner.run_specs(
            project_id,
            base_url=base_url,
            specs=specs,
            timeout_s=int(cfg.get("run_timeout_s") or 900),
            login_username=login_user,
            login_password=login_pass,
            run_id=run_id,
            emit=lambda etype, payload: _emit_run(run_id, etype, payload),
            enable_heal=enable_heal,
            max_heal_rounds=int(cfg.get("max_heal_rounds") or 1),
            headed=headed,
        )
        for t in run_result.get("results") or []:
            t["origin"] = t.get("origin") or "library"

        await stage("report", "Building full-suite evidence report…")
        analysis = built.get("analysis") or {}
        coverage_for_report = {
            "reused": [{"title": s.get("title"), "matched_test": s} for s in specs],
            "to_generate": built.get("generated") or [],
        }
        report_meta = await report.build_and_store_report(
            project_id=project_id,
            run_id=run_id,
            project_name=str(project.get("name") or "QE project"),
            mr=info_row,
            analysis=analysis,
            coverage=coverage_for_report,
            run_result=run_result,
        )
        # Refresh last_result on library tests from this suite run.
        from pathlib import Path as _Path

        for t in run_result.get("results") or []:
            fname = str(t.get("file") or "").replace("\\", "/").split("/")[-1]
            status = str(t.get("status") or "")
            if not fname or status not in ("passed", "failed"):
                continue
            for lib in await db.list_qe_tests(project_id):
                if str(lib.get("path") or "").endswith(fname) or _Path(
                    str(lib.get("path") or "")
                ).name == fname:
                    await db.upsert_qe_test(
                        project_id,
                        path=str(lib.get("path") or ""),
                        title=str(lib.get("title") or ""),
                        tags=lib.get("tags") or [],
                        features=lib.get("features") or [],
                        fingerprint=str(lib.get("fingerprint") or ""),
                        source=str(lib.get("source") or "existing"),
                        last_result=status,
                    )

        final_summary = {
            "trigger": "after_merge",
            "analysis": analysis,
            "coverage": {
                "reused": coverage_for_report["reused"],
                "generated": built.get("generated") or [],
            },
            "build": {
                "promoted": built.get("promoted"),
                "generated_count": len(built.get("generated") or []),
                "suite_size": len(specs),
            },
            "run_result": {k: v for k, v in run_result.items() if k != "log_tail"},
            "report_html_path": report_meta["report_html_path"],
            "mr": info_row,
            "base_url": base_url,
        }
        await db.update_qe_run(
            run_id, status="completed", stage="done", summary=final_summary, finished_at=_now()
        )
        await _emit_run(run_id, "done", {"summary": final_summary})
    except asyncio.CancelledError:
        await db.update_qe_run(run_id, status="cancelled", stage="cancelled", finished_at=_now())
        await _emit_run(run_id, "status", {"status": "cancelled"})
        raise
    except Exception as exc:
        logger.exception("QE full-suite run %s failed", run_id)
        await db.update_qe_run(
            run_id, status="failed", stage="error", error=str(exc)[:500], finished_at=_now()
        )
        await _emit_run(run_id, "error", {"message": str(exc)[:500]})
    finally:
        _RUN_TASKS.pop(run_id, None)


async def create_full_suite_run(
    project_id: str,
    *,
    mr_ref: str | None = None,
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Start a post-merge full regression: build library cases, then run all of them."""
    project = await db.get_qe_project(project_id)
    if not project:
        raise ValueError("Project not found")
    mr = await pick_merged_mr_for_suite(project_id, mr_ref=mr_ref)
    if not mr and mr_ref:
        # Allow forcing a specific merged iid even if already suite-tested.
        mrs = await sync_merge_requests(project_id, state="merged")
        mr = next(
            (
                m
                for m in mrs
                if str(m.get("iid") or "") == str(mr_ref)
                or str(m.get("external_id") or "") == str(mr_ref)
            ),
            None,
        )
    if not mr:
        mrs = await sync_merge_requests(project_id, state="merged")
        if not mrs:
            raise ValueError("No merged merge requests found to build a full suite from")
        mrs_sorted = sorted(mrs, key=lambda m: m.get("updated_at") or "", reverse=True)
        mr = mrs_sorted[0]
    ref = str(mr.get("iid") or mr.get("external_id") or "").strip()
    if not ref:
        raise ValueError("Merged MR is missing an iid")
    run = await db.create_qe_run(project_id, mr_id=mr.get("id"))
    await db.update_qe_run(
        run["id"],
        status="running",
        stage="fetch_mr",
        summary={"trigger": "after_merge", "mr": {"iid": ref, "title": mr.get("title")}},
    )
    opts = {**(options or {}), "trigger": "after_merge"}
    task = asyncio.create_task(_full_suite_job(project_id, run["id"], ref, opts))
    _RUN_TASKS[run["id"]] = task
    return await db.get_qe_run(run["id"])  # type: ignore[return-value]


def _normalize_auto_run_mode(value: str | None, *, fallback: str = "off") -> str:
    mode = str(value or fallback).strip().lower()
    return mode if mode in ("off", "latest", "all_open", "after_merge") else fallback


async def get_project_schedule(project_id: str) -> dict[str, Any]:
    project = await db.get_qe_project(project_id)
    if not project:
        raise ValueError("Project not found")
    cfg_mode = _normalize_auto_run_mode((_cfg(project) or {}).get("auto_run_mode"), fallback="off")
    job = await db.find_qe_scheduled_job(project_id)
    if job:
        payload = job.get("payload") if isinstance(job.get("payload"), dict) else {}
        mode = _normalize_auto_run_mode(payload.get("auto_run_mode"), fallback=cfg_mode or "latest")
        return {
            "enabled": bool(job.get("enabled")),
            "schedule": job.get("schedule") or "every_day",
            "mr_ref": payload.get("mr_ref"),
            "auto_run_mode": mode,
            "job_id": job.get("id"),
            "job_type": "qe_regression",
            "next_run_at": job.get("next_run_at"),
            "last_run_at": job.get("last_run_at"),
            "last_run_id": job.get("last_run_id"),
            "last_error": job.get("last_error"),
            "status": job.get("status"),
            "reuses_scheduled_jobs": True,
        }
    return {
        "enabled": False,
        "schedule": "every_day",
        "mr_ref": None,
        "auto_run_mode": cfg_mode,
        "job_id": None,
        "job_type": "qe_regression",
        "next_run_at": None,
        "last_run_at": None,
        "last_run_id": None,
        "last_error": None,
        "status": "inactive",
        "reuses_scheduled_jobs": True,
    }


async def upsert_project_schedule(
    project_id: str,
    *,
    enabled: bool = True,
    schedule: str = "every_day",
    mr_ref: str | None = None,
    auto_run_mode: str | None = None,
) -> dict[str, Any]:
    """Create/update a scheduled_jobs row for recurring QE regression runs."""
    from ..scheduler import next_run_after, to_iso

    project = await db.get_qe_project(project_id)
    if not project:
        raise ValueError("Project not found")
    if schedule not in ("every_hour", "every_day", "every_week"):
        schedule = "every_day"

    cfg = _cfg(project)
    mode = _normalize_auto_run_mode(
        auto_run_mode if auto_run_mode is not None else cfg.get("auto_run_mode"),
        fallback="latest" if enabled else "off",
    )
    # Enabling the schedule with mode still "off" defaults to latest open MR.
    if enabled and mode == "off":
        mode = "latest"

    job = await db.find_qe_scheduled_job(project_id)
    name = f"QE regression: {project.get('name') or project_id} ({schedule}/{mode})"
    task = f"[qe_regression] Regress {project_id}"
    payload: dict[str, Any] = {"project_id": project_id, "auto_run_mode": mode}
    if mr_ref:
        payload["mr_ref"] = mr_ref
    next_at = to_iso(next_run_after(schedule))

    if job:
        job = await db.update_scheduled_job(
            job["id"],
            name=name,
            task=task,
            schedule=schedule,
            enabled=enabled,
            job_type="qe_regression",
            payload=payload,
            next_run_at=next_at if enabled else job.get("next_run_at"),
            status="active",
        )
    else:
        job = await db.create_scheduled_job(
            task=task,
            name=name,
            schedule=schedule,
            enabled=enabled,
            job_type="qe_regression",
            payload=payload,
            next_run_at=next_at,
        )
    assert job is not None

    # Keep project config in sync so Configuration UI and scheduler agree.
    await db.update_qe_project(project_id, config={**cfg, "auto_run_mode": mode})
    return await get_project_schedule(project_id)


async def run_project_schedule_now(project_id: str) -> dict[str, Any]:
    """Manually fire the project's QE regression schedule (uses scheduled_jobs fire path)."""
    from ..scheduler import fire_job

    schedule = await get_project_schedule(project_id)
    job_id = schedule.get("job_id")
    if not job_id:
        schedule = await upsert_project_schedule(
            project_id,
            enabled=True,
            schedule="every_day",
            auto_run_mode=schedule.get("auto_run_mode") or "latest",
        )
        job_id = schedule.get("job_id")
    job = await db.get_scheduled_job(str(job_id))
    if not job:
        raise ValueError("Scheduled job not found")
    run_id = await fire_job(job)
    return {
        "ok": True,
        "run_id": run_id,
        "auto_run_mode": schedule.get("auto_run_mode"),
        "schedule": await get_project_schedule(project_id),
    }
