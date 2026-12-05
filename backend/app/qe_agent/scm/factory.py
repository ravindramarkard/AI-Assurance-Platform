"""Build an ScmProvider instance from a QE project config."""

from __future__ import annotations

from typing import Any

from .github import GitHubProvider
from .gitlab import GitLabProvider


def build_provider(config: dict[str, Any]) -> GitHubProvider | GitLabProvider:
    provider = str((config or {}).get("provider") or "gitlab").strip().lower()
    base_url = str((config or {}).get("base_url") or "").strip()
    token = str((config or {}).get("access_token") or "").strip()
    repo_id = str((config or {}).get("repo_id") or "").strip()
    if provider == "github":
        return GitHubProvider(base_url=base_url, token=token, repo_id=repo_id)
    return GitLabProvider(base_url=base_url, token=token, repo_id=repo_id)
