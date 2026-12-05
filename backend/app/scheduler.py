"""Background loop that fires due scheduled jobs (agent tasks + API test suites)."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from . import db
from .config import session_dir, schedular_dir
from .queue import enqueue
from .run_opts import set_run_opts

logger = logging.getLogger(__name__)

_task: asyncio.Task | None = None
_POLL_SECONDS = 15

SCHEDULE_DELTAS = {
    "every_hour": timedelta(hours=1),
    "every_day": timedelta(days=1),
    "every_week": timedelta(weeks=1),
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def to_iso(dt: datetime) -> str:
    return dt.isoformat()


def next_run_after(schedule: str, from_dt: datetime | None = None) -> datetime:
    base = from_dt or utc_now()
    delta = SCHEDULE_DELTAS.get(schedule, SCHEDULE_DELTAS["every_hour"])
    return base + delta


def _build_task(job: dict) -> str:
    parts: list[str] = []
    start_url = (job.get("start_url") or "").strip()
    if start_url:
        parts.append(f"Start by opening {start_url}.")
    parts.append(job["task"].strip())
    sched = schedular_dir()
    parts.append(
        f"\n[Scheduled job — default file folder is schedular at {sched}. "
        "Read and write files there.]"
    )
    return "\n".join(parts)


async def _claim_job_slot(job: dict) -> str:
    jid = job["id"]
    nxt = next_run_after(job.get("schedule") or "every_hour")
    await db.update_scheduled_job(
        jid,
        last_run_at=to_iso(utc_now()),
        next_run_at=to_iso(nxt),
        last_error=None,
        status="active",
    )
    return to_iso(nxt)


async def _fire_agent_job(job: dict) -> str:
    """Create a browser-agent session and enqueue it. Returns session id."""
    nxt = await _claim_job_slot(job)
    task_text = _build_task(job)
    title_prefix = (job.get("name") or "Scheduled").strip() or "Scheduled"
    project_id = (job.get("project_id") or "").strip() or None
    session = await db.create_session(
        task_text,
        job.get("model"),
        job.get("llm_provider"),
        project_id=project_id,
    )
    sid = session["id"]
    await db.update_session(sid, title=f"[sched] {title_prefix}"[:60])
    session_dir(sid)

    set_run_opts(
        sid,
        max_steps=int(job.get("max_steps") or 100),
        extend_system_message=job.get("system_prompt") or None,
        use_schedular=True,
    )
    await enqueue(sid, task_text)
    await db.update_scheduled_job(job["id"], last_session_id=sid)
    logger.info("scheduled agent job %s fired → session %s; next=%s", job["id"], sid, nxt)
    return sid


async def _fire_api_test_job(job: dict) -> str:
    """Start an API Test Console suite run. Returns api_run id."""
    from .api_test import service as api_test_service

    nxt = await _claim_job_slot(job)
    payload = job.get("payload") if isinstance(job.get("payload"), dict) else {}
    project_id = str(payload.get("project_id") or "").strip()
    if not project_id:
        raise ValueError("api_test scheduled job missing payload.project_id")
    flow_ids = payload.get("flow_ids")
    if flow_ids is not None and not isinstance(flow_ids, list):
        flow_ids = None

    run = await api_test_service.execute_run(
        project_id,
        flow_ids=flow_ids,
        wait=False,
    )
    run_id = str(run.get("id") or "")
    await db.update_scheduled_job(job["id"], last_run_id=run_id or None)
    # Mirror last/next onto project config for the API Test UI
    try:
        project = await db.get_api_project(project_id, include_raw=False)
        if project:
            cfg = dict(project.get("config") or {})
            schedule_cfg = dict(cfg.get("schedule") or {})
            schedule_cfg.update(
                {
                    "enabled": True,
                    "schedule": job.get("schedule") or "every_day",
                    "job_id": job["id"],
                    "last_run_at": to_iso(utc_now()),
                    "next_run_at": nxt,
                    "last_run_id": run_id or None,
                    "flow_ids": flow_ids,
                }
            )
            cfg["schedule"] = schedule_cfg
            cfg["schedule_job_id"] = job["id"]
            await db.update_api_project(project_id, config=cfg)
    except Exception:
        logger.exception("failed to mirror schedule onto api project %s", project_id)

    logger.info(
        "scheduled api_test job %s fired → run %s (project=%s); next=%s",
        job["id"],
        run_id,
        project_id,
        nxt,
    )
    return run_id


async def _fire_qe_regression_job(job: dict) -> str:
    """Start QE Agent regression run(s). Returns the primary qe_run id.

    Modes (payload.auto_run_mode, default ``latest``):
    - ``latest`` — one run for a fixed mr_ref, or the most recently updated open MR
    - ``all_open`` — one concurrent run per open MR (up to 20)
    - ``after_merge`` — promote/build full library cases from a newly merged MR, then run the suite
    """
    from .qe_agent import service as qe_service

    nxt = await _claim_job_slot(job)
    payload = job.get("payload") if isinstance(job.get("payload"), dict) else {}
    project_id = str(payload.get("project_id") or "").strip()
    if not project_id:
        raise ValueError("qe_regression scheduled job missing payload.project_id")

    mode = str(payload.get("auto_run_mode") or "latest").strip().lower()
    if mode not in ("latest", "all_open", "after_merge", "off"):
        mode = "latest"
    if mode == "off":
        raise ValueError("Automatic MR runs are disabled for this QE project (auto_run_mode=off)")

    options = payload.get("options") if isinstance(payload.get("options"), dict) else {}
    mr_ref = str(payload.get("mr_ref") or "").strip()

    if mode == "after_merge":
        mr = await qe_service.pick_merged_mr_for_suite(
            project_id, mr_ref=mr_ref or None
        )
        if not mr:
            logger.info(
                "scheduled qe_regression job %s — no new merged MR needing full suite; next=%s",
                job["id"],
                nxt,
            )
            await db.update_scheduled_job(job["id"], last_run_id=job.get("last_run_id"))
            return str(job.get("last_run_id") or "")
        run = await qe_service.create_full_suite_run(
            project_id,
            mr_ref=str(mr.get("iid") or mr.get("external_id") or ""),
            options=options,
        )
        run_id = str(run.get("id") or "")
        await db.update_scheduled_job(job["id"], last_run_id=run_id or None)
        logger.info(
            "scheduled qe_regression job %s fired after_merge → run %s (project=%s mr=%s); next=%s",
            job["id"],
            run_id,
            project_id,
            mr.get("iid"),
            nxt,
        )
        return run_id

    if mode == "all_open" and not mr_ref:
        mrs = await qe_service.sync_merge_requests(project_id, state="opened")
        if not mrs:
            raise ValueError("No open merge requests to regress for this QE project")
        refs = [str(m.get("iid") or m.get("external_id") or "").strip() for m in mrs]
        refs = [r for r in refs if r][:20]
        # Skip MRs already completed/running at the same head_sha.
        runs = await qe_service.create_runs_bulk(
            project_id, refs, options=options, skip_already_tested=True
        )
        run_id = str((runs[0] if runs else {}).get("id") or "")
        await db.update_scheduled_job(job["id"], last_run_id=run_id or None)
        logger.info(
            "scheduled qe_regression job %s fired → %s new run(s) all_open "
            "(skipped already-tested; project=%s); next=%s",
            job["id"],
            len(runs),
            project_id,
            nxt,
        )
        return run_id

    if not mr_ref:
        mrs = await qe_service.sync_merge_requests(project_id, state="opened")
        if not mrs:
            raise ValueError("No open merge requests to regress for this QE project")
        mrs.sort(key=lambda m: m.get("updated_at") or "", reverse=True)
        # Prefer the latest open MR that still needs a test at current SHA.
        chosen = None
        for candidate in mrs:
            cov = await qe_service.mr_test_coverage(project_id, candidate)
            if cov.get("test_status") == "untested":
                chosen = candidate
                break
        if not chosen:
            logger.info(
                "scheduled qe_regression job %s — all open MRs already tested/running; next=%s",
                job["id"],
                nxt,
            )
            await db.update_scheduled_job(job["id"], last_run_id=job.get("last_run_id"))
            return str(job.get("last_run_id") or "")
        mr_ref = str(chosen.get("iid") or chosen.get("external_id"))

    # Fixed mr_ref: still skip if that commit was already tested (auto only).
    mrs = await db.list_qe_merge_requests(project_id)
    mr_row = next(
        (m for m in mrs if str(m.get("iid")) == mr_ref or str(m.get("external_id")) == mr_ref),
        None,
    )
    if mr_row:
        cov = await qe_service.mr_test_coverage(project_id, mr_row)
        if cov.get("test_status") in ("tested", "running"):
            logger.info(
                "scheduled qe_regression job %s skip MR %s — already %s at %s; next=%s",
                job["id"],
                mr_ref,
                cov.get("test_status"),
                (cov.get("tested_head_sha") or "")[:8],
                nxt,
            )
            existing = str(cov.get("tested_run_id") or job.get("last_run_id") or "")
            await db.update_scheduled_job(job["id"], last_run_id=existing or None)
            return existing

    run = await qe_service.create_run(project_id, mr_ref, options=options)
    run_id = str(run.get("id") or "")
    await db.update_scheduled_job(job["id"], last_run_id=run_id or None)
    logger.info(
        "scheduled qe_regression job %s fired → run %s (project=%s mr=%s); next=%s",
        job["id"],
        run_id,
        project_id,
        mr_ref,
        nxt,
    )
    return run_id


async def fire_job(job: dict) -> str | None:
    """
    Fire a due (or manual) scheduled job.
    Returns session_id for agent jobs, api_run id for api_test jobs, or qe_run id for
    qe_regression jobs.
    """
    job_type = (job.get("job_type") or "agent").lower()
    if job_type == "api_test":
        return await _fire_api_test_job(job)
    if job_type == "qe_regression":
        return await _fire_qe_regression_job(job)
    return await _fire_agent_job(job)


async def _tick() -> None:
    now = utc_now()
    due = await db.list_due_scheduled_jobs(to_iso(now))
    for job in due:
        try:
            await fire_job(job)
        except Exception as e:
            logger.exception("failed to fire job %s", job.get("id"))
            try:
                await db.update_scheduled_job(
                    job["id"],
                    last_error=f"{type(e).__name__}: {e}",
                    next_run_at=to_iso(next_run_after(job.get("schedule") or "every_hour")),
                )
            except Exception:
                pass


async def _loop() -> None:
    logger.info("scheduler loop started (poll=%ss)", _POLL_SECONDS)
    while True:
        try:
            await _tick()
        except Exception:
            logger.exception("scheduler tick failed")
        await asyncio.sleep(_POLL_SECONDS)


async def start_scheduler() -> None:
    global _task
    if _task is not None and not _task.done():
        return
    _task = asyncio.create_task(_loop())


async def stop_scheduler() -> None:
    global _task
    if _task is not None:
        _task.cancel()
        try:
            await _task
        except asyncio.CancelledError:
            pass
        _task = None
