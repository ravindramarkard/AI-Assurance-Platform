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
