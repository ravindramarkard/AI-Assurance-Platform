"""Seed application settings into Postgres once (never keep runtime config in SQLite/local files).

Infrastructure-only keys stay in env: DATABASE_URL, HOST, PORT, DATA_DIR.
All LLM / browser / integration / UI prefs live in app_settings.
"""
from __future__ import annotations

import logging
from typing import Any

from . import db
from .config import settings

logger = logging.getLogger("bu_local.settings")

# Keys written to Postgres on first boot when missing (values from env / code defaults).
_SEED_FROM_ENV: tuple[str, ...] = (
    "llm_provider",
    "llm_base_url",
    "llm_api_key",
    "llm_model",
    "llm_vision_mode",
    "llm_temperature",
    "browser_use_api_key",
    "openai_api_key",
    "anthropic_api_key",
    "headless",
    "browser_engine",
    "browser_executable",
    "application_url",
    "max_concurrent_agents",
    "ui_theme",
    "ui_locale",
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
    "keycloak_enabled",
    "keycloak_base_url",
    "keycloak_realm",
    "keycloak_client_id",
    "keycloak_client_secret",
    "keycloak_username",
    "keycloak_password",
    "keycloak_redirect_uri",
)

# UI / layout prefs — code defaults only (not env).
_UI_DEFAULTS: dict[str, str] = {
    "ui_font": "inter",
    "ui_font_size": "md",
    "ui_console_agentbrowser": "true",
    "ui_console_a2a": "true",
    "ui_console_redteam": "true",
    "ui_console_apitest": "true",
    "ui_sidebar_collapsed": "false",
    "ui_sidebar_width": "288",
    "ui_right_panel_hidden": "false",
    "ui_right_panel_width": "380",
    "api_test_selected_project_id": "",
    "agent_browser_selected_project_id": "",
    "a2a_selected_project_id": "",
    "redteam_selected_project_id": "",
}


def _stringify(key: str, value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


async def seed_app_settings() -> int:
    """Insert missing app_settings rows from env/defaults. Never overwrites Postgres."""
    stored = await db.get_all_settings()
    inserted = 0
    for key in _SEED_FROM_ENV:
        if key in stored:
            continue
        if not hasattr(settings, key):
            continue
        raw = getattr(settings, key)
        if raw is None:
            continue
        # Skip empty optional secrets so UI can still show "not set"
        if key.endswith("_api_key") or key.endswith("_api_token") or key.endswith("_password") or key.endswith(
            "_client_secret"
        ):
            if not str(raw).strip():
                continue
        await db.set_setting(key, _stringify(key, raw))
        inserted += 1
    for key, default in _UI_DEFAULTS.items():
        if key in stored:
            continue
        await db.set_setting(key, default)
        inserted += 1
    if inserted:
        logger.info("Seeded %s app_settings key(s) into Postgres", inserted)
    return inserted
