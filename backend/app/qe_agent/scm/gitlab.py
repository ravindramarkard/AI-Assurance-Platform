"""GitLab provider for the QE Agent — merge requests, diffs, review URLs, comments."""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import quote, urlsplit, urlunsplit

import httpx

from .base import DiffFile, MergeRequestInfo
from ..review_env import extract_review_url_from_text

logger = logging.getLogger(__name__)


def _normalize_base_url(url: str) -> str:
    return (url or "").strip().rstrip("/")


def _project_ref(repo_id: str) -> str:
    repo_id = str(repo_id or "").strip()
    if repo_id.isdigit():
        return repo_id
    return quote(repo_id, safe="")


class GitLabProvider:
    name = "gitlab"

    def __init__(self, *, base_url: str, token: str, repo_id: str) -> None:
        self.base_url = _normalize_base_url(base_url) or "https://gitlab.com"
        self.token = (token or "").strip()
        self.repo_id = str(repo_id or "").strip()
        if not self.token:
            raise ValueError("GitLab access token is required")

    def _headers(self) -> dict[str, str]:
        return {"PRIVATE-TOKEN": self.token}

    def _require_repo(self) -> str:
        if not self.repo_id:
            raise ValueError("GitLab project (repo id or path) is required")
        return _project_ref(self.repo_id)

    async def test_connection(self) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.get(f"{self.base_url}/api/v4/user", headers=self._headers())
            r.raise_for_status()
            user = r.json()
        repos = await self.list_repos()
        return {"ok": True, "display_name": user.get("name") or user.get("username"), "repos": repos}

    async def list_repos(self, *, limit: int = 100) -> list[dict[str, str]]:
        params = {"membership": "true", "simple": "true", "per_page": min(max(limit, 1), 100)}
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.get(
                f"{self.base_url}/api/v4/projects", headers=self._headers(), params=params
            )
            r.raise_for_status()
            rows = r.json()
        out: list[dict[str, str]] = []
        for p in rows if isinstance(rows, list) else []:
            pid = str(p.get("id") or "")
            path = str(p.get("path_with_namespace") or p.get("name") or pid)
            if pid:
                out.append({"id": pid, "name": path})
        return out

    def _to_info(self, mr: dict[str, Any]) -> MergeRequestInfo:
        return MergeRequestInfo(
            external_id=str(mr.get("id") or mr.get("iid") or ""),
            iid=str(mr.get("iid") or ""),
            title=str(mr.get("title") or ""),
            author=str((mr.get("author") or {}).get("username") or ""),
            source_branch=str(mr.get("source_branch") or ""),
            target_branch=str(mr.get("target_branch") or ""),
            head_sha=str(mr.get("sha") or (mr.get("diff_refs") or {}).get("head_sha") or ""),
            state=str(mr.get("state") or "opened"),
            web_url=str(mr.get("web_url") or ""),
            review_url="",
            raw=mr,
        )

    async def _resolve_review_url(self, iid: str, *, description: str = "") -> str:
        """Prefer Review App / pipeline env URL; fall back to links in the MR description."""
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                r = await client.get(
                    f"{self.base_url}/api/v4/projects/{self._require_repo()}/merge_requests/{iid}/pipelines",
                    headers=self._headers(),
                )
                if r.status_code == 200:
                    pipelines = r.json()
                    if isinstance(pipelines, list) and pipelines:
                        pid = pipelines[0].get("id")
                        r = await client.get(
                            f"{self.base_url}/api/v4/projects/{self._require_repo()}/pipelines/{pid}/jobs",
                            headers=self._headers(),
                        )
                        if r.status_code == 200:
                            jobs = r.json()
                            for job in jobs if isinstance(jobs, list) else []:
                                env = job.get("deployment") or {}
                                url = str((env.get("environment") or {}).get("external_url") or "")
                                if url:
                                    return url
                                # Some GitLab versions nest environment on the job itself.
                                url = str((job.get("environment") or {}).get("external_url") or "")
                                if url:
                                    return url
        except Exception as exc:
            logger.debug("GitLab pipeline review URL resolution skipped: %s", exc)
        return extract_review_url_from_text(description)

    async def list_merge_requests(self, *, state: str = "opened", limit: int = 50) -> list[MergeRequestInfo]:
        params = {"state": state, "per_page": min(max(limit, 1), 100), "order_by": "updated_at"}
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.get(
                f"{self.base_url}/api/v4/projects/{self._require_repo()}/merge_requests",
                headers=self._headers(),
                params=params,
            )
            r.raise_for_status()
            rows = r.json()
        out: list[MergeRequestInfo] = []
        for mr in rows if isinstance(rows, list) else []:
            info = self._to_info(mr)
            # List endpoint is cheap: parse description only (no per-MR pipeline calls).
            info.review_url = extract_review_url_from_text(str(mr.get("description") or ""))
            out.append(info)
        return out

    async def get_merge_request(self, mr_ref: str) -> MergeRequestInfo:
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.get(
                f"{self.base_url}/api/v4/projects/{self._require_repo()}/merge_requests/{mr_ref}",
                headers=self._headers(),
            )
            r.raise_for_status()
            mr = r.json()
        info = self._to_info(mr)
        info.review_url = await self._resolve_review_url(
            info.iid or mr_ref,
            description=str(mr.get("description") or ""),
        )
        return info

    async def get_file_text(self, path: str, *, ref: str) -> str:
        """Fetch a single file via GitLab API (no clone)."""
        file_path = quote(str(path or "").lstrip("/"), safe="")
        if not file_path or not ref:
            return ""
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.get(
                f"{self.base_url}/api/v4/projects/{self._require_repo()}/repository/files/{file_path}/raw",
                headers=self._headers(),
                params={"ref": ref},
            )
            if r.status_code != 200:
                return ""
            return r.text

    async def get_diff(self, mr_ref: str) -> list[DiffFile]:
        async with httpx.AsyncClient(timeout=45.0) as client:
            r = await client.get(
                f"{self.base_url}/api/v4/projects/{self._require_repo()}/merge_requests/{mr_ref}/changes",
                headers=self._headers(),
            )
            r.raise_for_status()
            data = r.json()
        changes = data.get("changes") or []
        out: list[DiffFile] = []
        for c in changes:
            status = "modified"
            if c.get("new_file"):
                status = "added"
            elif c.get("deleted_file"):
                status = "deleted"
            elif c.get("renamed_file"):
                status = "renamed"
            out.append(
                DiffFile(
                    path=str(c.get("new_path") or c.get("old_path") or ""),
                    old_path=str(c.get("old_path") or ""),
                    status=status,
                    diff=str(c.get("diff") or ""),
                )
            )
        return out

    async def _get_repo_http_url(self) -> str:
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.get(
                f"{self.base_url}/api/v4/projects/{self._require_repo()}",
                headers=self._headers(),
            )
            r.raise_for_status()
            data = r.json()
        return str(data.get("http_url_to_repo") or data.get("web_url") or "")

    def pull_ref(self, iid: str) -> str:
        return f"refs/merge-requests/{iid}/head"

    async def clone_auth_url(self) -> str:
        http_url = await self._get_repo_http_url()
        if not http_url:
            raise ValueError("Could not resolve GitLab repository clone URL")
        parts = urlsplit(http_url)
        netloc = f"oauth2:{self.token}@{parts.netloc}"
        return urlunsplit((parts.scheme, netloc, parts.path, "", ""))

    async def post_comment(self, mr_ref: str, body: str) -> None:
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.post(
                f"{self.base_url}/api/v4/projects/{self._require_repo()}/merge_requests/{mr_ref}/notes",
                headers=self._headers(),
                json={"body": body},
            )
            r.raise_for_status()
