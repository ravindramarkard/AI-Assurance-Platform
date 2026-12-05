"""Per-project integration settings (Jira, Confluence, GitLab) merged with global defaults."""

from __future__ import annotations

from typing import Any

from . import db
from .llm_factory import effective_settings

INTEGRATION_CONFIG_KEYS = (
    "atlassian_deployment",
    "jira_auth_type",
    "jira_base_url",
    "jira_email",
    "jira_api_token",
    "jira_project_key",
    "confluence_auth_type",
    "confluence_base_url",
    "confluence_email",
    "confluence_api_token",
    "confluence_space_key",
    "gitlab_base_url",
    "gitlab_access_token",
    "gitlab_project_id",
    "testrail_base_url",
    "testrail_email",
    "testrail_api_key",
    "testrail_project_id",
    "testrail_suite_id",
)

SECRET_KEYS = frozenset(
    {"jira_api_token", "confluence_api_token", "gitlab_access_token", "testrail_api_key"}
)


def default_integration_config() -> dict[str, Any]:
    return {
        "atlassian_deployment": "server",
        "jira_auth_type": "password",
        "jira_base_url": "",
        "jira_email": "",
        "jira_api_token": "",
        "jira_project_key": "",
        "confluence_auth_type": "password",
        "confluence_base_url": "",
        "confluence_email": "",
        "confluence_api_token": "",
        "confluence_space_key": "",
        "gitlab_base_url": "",
        "gitlab_access_token": "",
        "gitlab_project_id": "",
        "testrail_base_url": "",
        "testrail_email": "",
        "testrail_api_key": "",
        "testrail_project_id": "",
        "testrail_suite_id": "",
    }


def merge_project_config(prev: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    merged = {**prev, **incoming}
    for key in SECRET_KEYS:
        if key not in incoming:
            continue
        val = str(incoming.get(key) or "")
        if not val.strip() or "••" in val:
            if prev.get(key):
                merged[key] = prev[key]
            else:
                merged.pop(key, None)
    return merged


def _mask_secret(value: str | None) -> str | None:
    if not value:
        return None
    s = str(value)
    if len(s) <= 8:
        return "••••"
    return s[:3] + "••••" + s[-2:]


def public_project_config(cfg: dict[str, Any]) -> dict[str, Any]:
    out = {**default_integration_config(), **(cfg or {})}
    for key in SECRET_KEYS:
        raw = str(out.get(key) or "").strip()
        out[f"has_{key}"] = bool(raw)
        out[key] = _mask_secret(raw) if raw else ""
    return out


def public_agent_project(project: dict[str, Any]) -> dict[str, Any]:
    if not project:
        return project
    out = dict(project)
    base = dict(out.get("config") or {})
    # Preserve non-integration project keys; mask only integration secrets in API responses.
    integration_part = {k: base.get(k) for k in INTEGRATION_CONFIG_KEYS if k in base}
    masked = public_project_config(integration_part)
    safe_cfg = {**base}
    for k in INTEGRATION_CONFIG_KEYS:
        if k in masked:
            safe_cfg[k] = masked[k]
        if f"has_{k}" in masked:
            safe_cfg[f"has_{k}"] = masked[f"has_{k}"]
    for key in SECRET_KEYS:
        flag = f"has_{key}"
        if flag in masked:
            safe_cfg[flag] = masked[flag]
    out["config"] = safe_cfg
    return out


async def merged_integration_settings(project_id: str | None = None) -> dict[str, Any]:
    """Global app_settings with project config overrides (non-empty project values win)."""
    merged: dict[str, Any] = dict(await effective_settings())
    if not project_id:
        return merged
    project = await db.get_agent_project(project_id)
    if not project:
        return merged
    cfg = project.get("config") or {}
    for key in INTEGRATION_CONFIG_KEYS:
        val = cfg.get(key)
        if val is not None and str(val).strip():
            merged[key] = val
    return merged


async def project_id_for_session(session_id: str | None) -> str | None:
    if not session_id:
        return None
    sess = await db.get_session(session_id)
    if not sess:
        return None
    pid = str(sess.get("project_id") or "").strip()
    return pid or None
