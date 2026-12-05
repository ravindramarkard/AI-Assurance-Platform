"""Learn from merged changes — promote passed generated tests into the coverage library
so future analyses reuse them instead of regenerating equivalent specs."""

from __future__ import annotations

import logging
from typing import Any

from .. import db

logger = logging.getLogger(__name__)


def _suite_tags(title: str, filename: str = "") -> list[str]:
    blob = f"{title} {filename}".lower()
    if "smoke" in blob:
        return ["smoke"]
    if "sanity" in blob:
        return ["sanity"]
    if "regression" in blob:
        return ["regression"]
    return []


async def promote_run_tests(project_id: str, run_id: str) -> int:
    """Promote generated specs that passed in this run into the durable test library."""
    run = await db.get_qe_run(run_id)
    if not run:
        return 0
    summary = run.get("summary") or {}
    if not isinstance(summary, dict):
        return 0
    run_result = summary.get("run_result") or {}
    results = run_result.get("results") or []
    generated_list = (summary.get("coverage") or {}).get("generated") or []
    generated_by_filename = {g.get("filename"): g for g in generated_list if isinstance(g, dict)}

    promoted = 0
    for r in results:
        if r.get("status") != "passed":
            continue
        filename = str(r.get("file") or "").replace("\\", "/").split("/")[-1]
        gen = generated_by_filename.get(filename)
        if not gen:
            continue
        feature = gen.get("feature")
        title = str(r.get("title") or gen.get("title") or filename)
        tags = list(_suite_tags(title, filename))
        if "regression" not in tags:
            tags.append("regression")
        row = await db.upsert_qe_test(
            project_id,
            path=gen.get("path") or filename,
            title=title,
            tags=tags,
            features=[feature] if feature else [],
            source="generated_promoted",
            last_result="passed",
        )
        if feature:
            await db.add_qe_test_link(row["id"], "feature", feature)
        if run.get("mr_id"):
            await db.add_qe_test_link(row["id"], "mr", str(run["mr_id"]))
        promoted += 1
    return promoted


async def check_and_learn_merged(project_id: str) -> int:
    """Scan merged MRs with a completed run and promote their passing generated tests once."""
    mrs = await db.list_qe_merge_requests(project_id, state="merged")
    all_runs = await db.list_qe_runs(project_id, limit=200)
    total = 0
    for mr in mrs:
        candidate_runs = [
            r for r in all_runs if r.get("mr_id") == mr["id"] and r.get("status") == "completed"
        ]
        for run in candidate_runs[:1]:
            summary = run.get("summary") or {}
            if isinstance(summary, dict) and summary.get("learned"):
                continue
            n = await promote_run_tests(project_id, run["id"])
            await db.update_qe_run(
                run["id"], summary={**(summary if isinstance(summary, dict) else {}), "learned": True, "promoted_tests": n}
            )
            total += n
    return total
