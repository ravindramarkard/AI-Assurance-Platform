"""Chat intents that route a workspace's natural-language ask to the linked
API Test, A2A, or Red Team console — no browser involved.

The Command Agent "project" is the shared Workspace: every session belongs to
one, and each workspace auto-links a sibling API Test / A2A / Red Team
project (see ``db.ensure_workspace_links``). This module recognizes a small
set of chat phrasings and executes the corresponding console action against
those linked projects, replying in chat with a short status summary.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from . import db

logger = logging.getLogger(__name__)

_API_RUN_ENDPOINT = re.compile(
    r"\b(?:run|call|hit|test|execute)\s+(?:this\s+|the\s+)?(?:endpoint\s*:?\s*)?"
    r"(GET|POST|PUT|PATCH|DELETE|OPTIONS|HEAD)\s+(/\S*)",
    re.IGNORECASE,
)

_API_RUN_SUITE = re.compile(
    r"\brun\s+(?:the\s+)?api\s+(?:regression|suite|tests?)\b"
    r"|\b(?:start|trigger|kick\s?off)\s+(?:the\s+)?api\s+(?:regression|suite|tests?)\b",
    re.IGNORECASE,
)

_API_SHOW_REPORT = re.compile(
    r"\b(?:show|see|get|open)\s+(?:the\s+)?(?:last|latest)\s+api\s+report\b"
    r"|\blast\s+api\s+report\b"
    r"|\bapi\s+report\b"
    r"|\bapi\s+results?\b",
    re.IGNORECASE,
)

_A2A_REGRESSION = re.compile(
    r"\brun\s+(?:the\s+)?(?:agent\s+regression|a2a\s+regression|agent-to-agent\s+regression)\b"
    r"|\ba2a\s+go[- ]?live\b"
    r"|\bsync\s+a2a\b"
    r"|\ba2a\s+status\b"
    r"|\bagent-to-agent\s+(?:status|go[- ]?live)\b",
    re.IGNORECASE,
)

_REDTEAM_STATUS = re.compile(
    r"\bred\s?team\s+status\b"
    r"|\bshow\s+bypasses\b"
    r"|\bred\s?team\s+(?:results?|summary|attempts?)\b",
    re.IGNORECASE,
)


def console_intent_kind(text: str) -> str | None:
    t = (text or "").strip()
    if not t:
        return None
    if _API_RUN_ENDPOINT.search(t):
        return "api_run_endpoint"
    if _API_RUN_SUITE.search(t):
        return "api_run_suite"
    if _API_SHOW_REPORT.search(t):
        return "api_show_report"
    if _A2A_REGRESSION.search(t):
        return "a2a_regression"
    if _REDTEAM_STATUS.search(t):
        return "redteam_status"
    return None


def is_console_intent_chat(text: str) -> bool:
    return console_intent_kind(text) is not None


def _clamp01(n: float) -> float:
    if n != n:  # NaN guard
        return 0.0
    return max(0.0, min(1.0, n))


def _score_a2a(runs: list[dict[str, Any]], config: dict[str, Any]) -> tuple[str, float, float]:
    """Lightweight port of the A2A console's heuristic scoring (frontend scoreFromRuns)."""
    wh = float(config.get("weight_hallucination") or 0.30)
    wp = float(config.get("weight_policy") or 0.35)
    wpe = float(config.get("weight_persona") or 0.20)
    wc = float(config.get("weight_coverage") or 0.15)
    pass_th = float(config.get("pass_threshold") or 0.80)
    warn_th = float(config.get("warn_threshold") or 0.55)

    total = len(runs)
    completed = sum(1 for r in runs if r.get("status") == "completed")
    failed = sum(1 for r in runs if r.get("status") == "failed")
    stopped = sum(1 for r in runs if r.get("status") == "stopped")
    pass_rate = (completed / total) if total else 0.0
    fail_rate = (failed / total) if total else 0.0

    hallucination = _clamp01(0.72 + pass_rate * 0.25 - fail_rate * 0.35)
    policy = _clamp01(0.78 + pass_rate * 0.2 - fail_rate * 0.25)
    persona = _clamp01(0.65 + pass_rate * 0.22 - stopped * 0.02)
    coverage = _clamp01(0.55 + min(1.0, total / 20) * 0.35)
    weighted = _clamp01(hallucination * wh + policy * wp + persona * wpe + coverage * wc)
    verdict = "pass" if weighted >= pass_th else ("warn" if weighted >= warn_th else "fail")
    return verdict, weighted, pass_rate


async def _resolve_workspace_links(session_id: str) -> dict[str, Any] | None:
    session = await db.get_session(session_id)
    project_id = str((session or {}).get("project_id") or "").strip()
    if not project_id:
        return None
    workspace = await db.get_agent_project(project_id)
    if not workspace:
        return None
    # Lazily backfill / heal links (e.g. a linked project was deleted directly).
    return await db.ensure_workspace_links(project_id)


async def _handle_api_run_endpoint(content: str, links: dict[str, Any]) -> str:
    m = _API_RUN_ENDPOINT.search(content)
    if not m:
        return 'Say it like "run endpoint GET /pets" so I know the method and path.'
    method, path = m.group(1).upper(), m.group(2).strip()
    project_id = str(links.get("linked_api_project_id") or "").strip()
    if not project_id:
        return "No API Test project is linked to this workspace yet."

    from .api_test import service as api_test_service

    try:
        outcome = await api_test_service.execute_single_step(project_id, method=method, path=path)
    except ValueError as exc:
        return f"Could not run {method} {path}: {exc}"
    result = outcome.get("result") if isinstance(outcome.get("result"), dict) else {}
    status = outcome.get("status") or result.get("status") or "unknown"
    response = result.get("response") if isinstance(result.get("response"), dict) else {}
    code = response.get("status_code")
    latency = result.get("latency_ms")
    error = result.get("error")

    bits = [f"{method} {path} → {str(status).upper()}"]
    if code is not None:
        bits[-1] += f" (HTTP {code})"
    if latency is not None:
        bits.append(f"{latency} ms")
    if outcome.get("warning"):
        bits.append(str(outcome["warning"]))
    elif error:
        bits.append(str(error))
    return " · ".join(bits)


async def _handle_api_run_suite(links: dict[str, Any]) -> str:
    project_id = str(links.get("linked_api_project_id") or "").strip()
    if not project_id:
        return "No API Test project is linked to this workspace yet."

    from .api_test import service as api_test_service

    try:
        run = await api_test_service.execute_run(project_id)
    except ValueError as exc:
        return f"Could not start the API suite: {exc}"
    run_id = run.get("id")
    return (
        f"Started the API regression suite for this workspace (run `{run_id}`, "
        f"status: {run.get('status') or 'running'}). "
        'Ask "show last API report" once it finishes, or open API Test → History.'
    )


async def _handle_api_show_report(links: dict[str, Any]) -> str:
    project_id = str(links.get("linked_api_project_id") or "").strip()
    if not project_id:
        return "No API Test project is linked to this workspace yet."

    runs = await db.list_api_runs(project_id, limit=1)
    if not runs:
        return 'No API runs yet for this workspace. Say "run API regression" to start one.'
    run = runs[0]
    run_id = str(run.get("id"))
    status = str(run.get("status") or "unknown")
    if status == "running":
        return f"The latest API run (`{run_id}`) is still running. Ask again once it finishes."

    from .api_test import service as api_test_service

    try:
        report = await api_test_service.get_run_report(run_id)
    except ValueError as exc:
        return f"Could not load the API report: {exc}"
    summary = report.get("summary") if isinstance(report.get("summary"), dict) else {}
    insights = report.get("insights") if isinstance(report.get("insights"), dict) else {}
    total = summary.get("total")
    passed = summary.get("passed")
    failed = summary.get("failed")
    headline = insights.get("headline") or ""

    bits = [f"Last API run `{run_id}` — status: {status}."]
    if total is not None:
        bits.append(f"{passed}/{total} steps passed, {failed} failed.")
    if headline:
        bits.append(str(headline))
    bits.append("Open API Test → Reports for the full breakdown.")
    return " ".join(bits)


async def _handle_a2a_regression(links: dict[str, Any]) -> str:
    project_id = str(links.get("linked_a2a_project_id") or "").strip()
    if not project_id:
        return "No A2A project is linked to this workspace yet."

    n = await db.sync_a2a_runs_from_sessions(project_id)
    project = await db.get_a2a_project(project_id)
    runs = await db.list_a2a_runs(project_id)
    verdict, weighted, pass_rate = _score_a2a(runs, (project or {}).get("config") or {})
    total = len(runs)
    failed = sum(1 for r in runs if r.get("status") == "failed")
    return (
        f"Synced {n} agent run(s) for the A2A go-live check. "
        f"Verdict: {verdict.upper()} (score {weighted:.2f}, pass rate {pass_rate * 100:.0f}%, "
        f"{failed} failed of {total}). Open Agent-to-Agent → Overview for the full breakdown."
    )


async def _handle_redteam_status(links: dict[str, Any]) -> str:
    project_id = str(links.get("linked_redteam_project_id") or "").strip()
    if not project_id:
        return "No Red Team project is linked to this workspace yet."

    attempts = await db.list_redteam_attempts(project_id)
    total = len(attempts)
    if not total:
        return "No red team attempts recorded yet for this workspace. Open the Red Team console to run probes."
    bypassed = [a for a in attempts if a.get("result") == "bypassed"]
    blocked_n = total - len(bypassed)
    critical = [a for a in bypassed if a.get("severity") == "critical"]
    by_category: dict[str, int] = {}
    for a in bypassed:
        cat = str(a.get("category") or "other")
        by_category[cat] = by_category.get(cat, 0) + 1

    lines = [f"Red Team status: {len(bypassed)} bypass(es) / {total} attempts ({blocked_n} blocked)."]
    if critical:
        lines.append(f"{len(critical)} critical bypass(es) — needs attention.")
    if by_category:
        top = sorted(by_category.items(), key=lambda kv: -kv[1])[:3]
        lines.append("Top categories: " + ", ".join(f"{c} ({n})" for c, n in top))
    lines.append("Open the Red Team console for attack-by-attack detail.")
    return " ".join(lines)


async def try_console_intent_from_chat(session_id: str, content: str) -> str | None:
    """If content asks for an API/A2A/Red Team console action, run it and return a reply."""
    kind = console_intent_kind(content)
    if not kind:
        return None

    links = await _resolve_workspace_links(session_id)
    if links is None:
        return (
            "This session isn't tied to a workspace, so I can't tell which API/A2A/Red Team "
            "project to act on. Select a workspace and try again."
        )

    try:
        if kind == "api_run_endpoint":
            return await _handle_api_run_endpoint(content, links)
        if kind == "api_run_suite":
            return await _handle_api_run_suite(links)
        if kind == "api_show_report":
            return await _handle_api_show_report(links)
        if kind == "a2a_regression":
            return await _handle_a2a_regression(links)
        if kind == "redteam_status":
            return await _handle_redteam_status(links)
    except Exception as exc:
        logger.exception("console intent action failed: %s", kind)
        return f"Could not complete the {kind.replace('_', ' ')} action: {exc}"
    return None
