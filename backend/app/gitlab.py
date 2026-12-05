"""GitLab REST API helpers (issues + connection test)."""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import quote

import httpx

logger = logging.getLogger(__name__)


def normalize_base_url(url: str) -> str:
    return (url or "").strip().rstrip("/")


async def test_gitlab(base_url: str, token: str) -> dict[str, Any]:
    base = normalize_base_url(base_url)
    if not base or not token.strip():
        raise ValueError("GitLab base URL and access token are required")
    headers = {"PRIVATE-TOKEN": token.strip()}
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.get(f"{base}/api/v4/user", headers=headers)
        r.raise_for_status()
        user = r.json()
        projects = await list_projects(base, token, limit=50)
        return {
            "ok": True,
            "display_name": user.get("name") or user.get("username"),
            "username": user.get("username"),
            "projects": projects,
        }


async def list_projects(base_url: str, token: str, *, limit: int = 100) -> list[dict[str, str]]:
    base = normalize_base_url(base_url)
    headers = {"PRIVATE-TOKEN": token.strip()}
    params = {"membership": "true", "simple": "true", "per_page": min(max(limit, 1), 100)}
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.get(f"{base}/api/v4/projects", headers=headers, params=params)
        r.raise_for_status()
        rows = r.json()
    out: list[dict[str, str]] = []
    for p in rows if isinstance(rows, list) else []:
        pid = str(p.get("id") or "")
        path = str(p.get("path_with_namespace") or p.get("name") or pid)
        if pid:
            out.append({"id": pid, "name": path})
    return out


async def create_issue(
    *,
    base_url: str,
    token: str,
    project_id: str,
    title: str,
    description: str = "",
) -> dict[str, Any]:
    base = normalize_base_url(base_url)
    pid = str(project_id or "").strip()
    if not base or not token.strip() or not pid:
        raise ValueError("GitLab base URL, token, and project id are required")
    # Accept numeric id or URL-encoded path
    if pid.isdigit():
        project_ref = pid
    else:
        project_ref = quote(pid, safe="")
    headers = {"PRIVATE-TOKEN": token.strip()}
    payload = {"title": title.strip(), "description": description or ""}
    async with httpx.AsyncClient(timeout=45.0) as client:
        r = await client.post(
            f"{base}/api/v4/projects/{project_ref}/issues",
            headers=headers,
            json=payload,
        )
        r.raise_for_status()
        data = r.json()
    iid = data.get("iid")
    web = data.get("web_url") or ""
    return {
        "id": str(data.get("id") or ""),
        "iid": str(iid) if iid is not None else "",
        "title": data.get("title") or title,
        "url": web,
    }
