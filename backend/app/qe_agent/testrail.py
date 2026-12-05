"""Minimal TestRail API helpers for QE Agent (auth check + future case/result sync)."""

from __future__ import annotations

import base64
import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)


def _normalize_base(url: str) -> str:
    return (url or "").strip().rstrip("/")


def _auth_header(email: str, api_key: str) -> str:
    raw = f"{email.strip()}:{api_key.strip()}".encode("utf-8")
    return "Basic " + base64.b64encode(raw).decode("ascii")


async def test_testrail(base_url: str, email: str, api_key: str) -> dict[str, Any]:
    """Validate TestRail credentials via GET /index.php?/api/v2/get_user_by_email."""
    base = _normalize_base(base_url)
    if not base:
        raise ValueError("TestRail base URL is required")
    if not email.strip() or not api_key.strip():
        raise ValueError("TestRail email and API key are required")

    # Prefer get_current_user when available; fall back to get_user_by_email.
    headers = {
        "Authorization": _auth_header(email, api_key),
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        me = await client.get(f"{base}/index.php?/api/v2/get_current_user", headers=headers)
        if me.status_code == 404:
            me = await client.get(
                f"{base}/index.php?/api/v2/get_user_by_email",
                params={"email": email.strip()},
                headers=headers,
            )
        if me.status_code >= 400:
            detail = me.text[:400]
            raise RuntimeError(f"TestRail auth failed ({me.status_code}): {detail}")
        data = me.json() if me.content else {}

    name = str(data.get("name") or data.get("email") or email).strip()
    return {
        "ok": True,
        "service": "testrail",
        "display_name": name,
        "user_id": data.get("id"),
        "email": data.get("email") or email,
    }


async def get_projects(base_url: str, email: str, api_key: str) -> list[dict[str, Any]]:
    base = _normalize_base(base_url)
    headers = {
        "Authorization": _auth_header(email, api_key),
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        r = await client.get(f"{base}/index.php?/api/v2/get_projects", headers=headers)
        if r.status_code >= 400:
            raise RuntimeError(f"TestRail get_projects failed ({r.status_code}): {r.text[:400]}")
        data = r.json()
    projects = data.get("projects") if isinstance(data, dict) else data
    if not isinstance(projects, list):
        return []
    return [
        {"id": str(p.get("id")), "name": str(p.get("name") or p.get("id"))}
        for p in projects
        if isinstance(p, dict) and p.get("id") is not None
    ]


async def get_cases(
    base_url: str, email: str, api_key: str, project_id: str, *, limit: int = 250
) -> list[dict[str, Any]]:
    """List test cases for a project (client-side keyword filtering happens by caller)."""
    base = _normalize_base(base_url)
    headers = {"Authorization": _auth_header(email, api_key), "Accept": "application/json"}
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        r = await client.get(
            f"{base}/index.php?/api/v2/get_cases/{project_id}", headers=headers
        )
        if r.status_code >= 400:
            raise RuntimeError(f"TestRail get_cases failed ({r.status_code}): {r.text[:400]}")
        data = r.json()
    cases = data.get("cases") if isinstance(data, dict) else data
    if not isinstance(cases, list):
        return []
    return [
        {
            "id": c.get("id"),
            "title": str(c.get("title") or ""),
            "priority_id": c.get("priority_id"),
            "url": f"{base}/index.php?/cases/view/{c.get('id')}",
        }
        for c in cases[:limit]
        if isinstance(c, dict)
    ]


async def get_runs(
    base_url: str, email: str, api_key: str, project_id: str, *, limit: int = 50
) -> list[dict[str, Any]]:
    """List test runs for a project, most recent first."""
    base = _normalize_base(base_url)
    headers = {"Authorization": _auth_header(email, api_key), "Accept": "application/json"}
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        r = await client.get(
            f"{base}/index.php?/api/v2/get_runs/{project_id}", headers=headers
        )
        if r.status_code >= 400:
            raise RuntimeError(f"TestRail get_runs failed ({r.status_code}): {r.text[:400]}")
        data = r.json()
    runs = data.get("runs") if isinstance(data, dict) else data
    if not isinstance(runs, list):
        return []
    out = [
        {
            "id": r.get("id"),
            "name": str(r.get("name") or ""),
            "passed_count": r.get("passed_count"),
            "failed_count": r.get("failed_count"),
            "blocked_count": r.get("blocked_count"),
            "is_completed": r.get("is_completed"),
            "url": f"{base}/index.php?/runs/view/{r.get('id')}",
        }
        for r in runs
        if isinstance(r, dict)
    ]
    out.sort(key=lambda x: x.get("id") or 0, reverse=True)
    return out[:limit]


async def get_suites(
    base_url: str, email: str, api_key: str, project_id: str
) -> list[dict[str, Any]]:
    """List test suites for a project."""
    base = _normalize_base(base_url)
    headers = {"Authorization": _auth_header(email, api_key), "Accept": "application/json"}
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        r = await client.get(f"{base}/index.php?/api/v2/get_suites/{project_id}", headers=headers)
        if r.status_code >= 400:
            raise RuntimeError(f"TestRail get_suites failed ({r.status_code}): {r.text[:400]}")
        data = r.json()
    suites = data if isinstance(data, list) else (data.get("suites") if isinstance(data, dict) else None)
    if not isinstance(suites, list):
        return []
    return [
        {"id": str(s.get("id")), "name": str(s.get("name") or s.get("id"))}
        for s in suites
        if isinstance(s, dict) and s.get("id") is not None
    ]


async def get_sections(
    base_url: str, email: str, api_key: str, project_id: str, suite_id: str
) -> list[dict[str, Any]]:
    """List sections within a suite."""
    base = _normalize_base(base_url)
    headers = {"Authorization": _auth_header(email, api_key), "Accept": "application/json"}
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        r = await client.get(
            f"{base}/index.php?/api/v2/get_sections/{project_id}&suite_id={suite_id}",
            headers=headers,
        )
        if r.status_code >= 400:
            raise RuntimeError(f"TestRail get_sections failed ({r.status_code}): {r.text[:400]}")
        data = r.json()
    sections = data.get("sections") if isinstance(data, dict) else data
    if not isinstance(sections, list):
        return []
    return [
        {"id": s.get("id"), "name": str(s.get("name") or "")}
        for s in sections
        if isinstance(s, dict) and s.get("id") is not None
    ]


async def add_section(
    base_url: str, email: str, api_key: str, project_id: str, suite_id: str, name: str
) -> dict[str, Any]:
    """Create a new section within a suite; returns {id, name}."""
    base = _normalize_base(base_url)
    headers = {
        "Authorization": _auth_header(email, api_key),
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    body = {"suite_id": int(suite_id), "name": name}
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        r = await client.post(
            f"{base}/index.php?/api/v2/add_section/{project_id}", headers=headers, json=body
        )
        if r.status_code >= 400:
            raise RuntimeError(f"TestRail add_section failed ({r.status_code}): {r.text[:400]}")
        data = r.json()
    return {"id": data.get("id"), "name": str(data.get("name") or name)}


async def add_case(
    base_url: str,
    email: str,
    api_key: str,
    section_id: str | int,
    *,
    title: str,
    steps: list[dict[str, str]] | None = None,
    preconditions: str = "",
    priority_id: int | None = None,
) -> dict[str, Any]:
    """Create a test case in a section. ``steps``: [{"content": "...", "expected": "..."}, ...]."""
    base = _normalize_base(base_url)
    headers = {
        "Authorization": _auth_header(email, api_key),
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    body: dict[str, Any] = {"title": (title or "Untitled test case")[:250]}
    if preconditions:
        body["custom_preconds"] = preconditions[:2000]
    if priority_id:
        body["priority_id"] = priority_id
    if steps:
        body["custom_steps_separated"] = [
            {"content": str(s.get("content") or "")[:2000], "expected": str(s.get("expected") or "")[:2000]}
            for s in steps
        ]
        body["custom_steps"] = "\n".join(
            f"{i + 1}. {s.get('content') or ''} (expected: {s.get('expected') or ''})"
            for i, s in enumerate(steps)
        )[:4000]
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        r = await client.post(
            f"{base}/index.php?/api/v2/add_case/{section_id}", headers=headers, json=body
        )
        if r.status_code >= 400 and "custom_steps_separated" in body:
            # Some projects use a plain-text case template; retry without the separated field.
            body.pop("custom_steps_separated", None)
            r = await client.post(
                f"{base}/index.php?/api/v2/add_case/{section_id}", headers=headers, json=body
            )
        if r.status_code >= 400:
            raise RuntimeError(f"TestRail add_case failed ({r.status_code}): {r.text[:400]}")
        data = r.json()
    cid = data.get("id")
    return {
        "id": cid,
        "title": str(data.get("title") or title),
        "url": f"{base}/index.php?/cases/view/{cid}",
    }


async def get_results_for_run(
    base_url: str, email: str, api_key: str, run_id: str, *, limit: int = 20
) -> list[dict[str, Any]]:
    """Recent results (pass/fail + comment) for a run."""
    base = _normalize_base(base_url)
    headers = {"Authorization": _auth_header(email, api_key), "Accept": "application/json"}
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        r = await client.get(
            f"{base}/index.php?/api/v2/get_results_for_run/{run_id}&limit={limit}",
            headers=headers,
        )
        if r.status_code >= 400:
            raise RuntimeError(
                f"TestRail get_results_for_run failed ({r.status_code}): {r.text[:400]}"
            )
        data = r.json()
    results = data.get("results") if isinstance(data, dict) else data
    if not isinstance(results, list):
        return []
    status_map = {1: "passed", 2: "blocked", 3: "untested", 4: "retest", 5: "failed"}
    return [
        {
            "test_id": r.get("test_id"),
            "status": status_map.get(r.get("status_id"), str(r.get("status_id"))),
            "comment": str(r.get("comment") or "")[:300],
        }
        for r in results[:limit]
        if isinstance(r, dict)
    ]
