"""GitHub provider for the QE Agent — pull requests, diffs, review URLs, comments."""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any
from urllib.parse import urlsplit

import httpx

from .base import DiffFile, MergeRequestInfo
from ..review_env import extract_review_url_from_text

logger = logging.getLogger(__name__)


def _normalize_base_url(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    return url or "https://api.github.com"


def _is_rate_limited(response: httpx.Response) -> bool:
    if response.status_code != 403:
        return False
    body = (response.text or "").lower()
    return "rate limit" in body or "secondary rate limit" in body


def _parse_unified_diff(text: str) -> list[DiffFile]:
    """Parse a GitHub .diff / patch-diff payload into DiffFile entries."""
    out: list[DiffFile] = []
    current: DiffFile | None = None
    hunk_lines: list[str] = []

    def flush() -> None:
        nonlocal current, hunk_lines
        if current is not None:
            current.diff = "\n".join(hunk_lines)
            out.append(current)
        current = None
        hunk_lines = []

    for line in text.splitlines():
        if line.startswith("diff --git "):
            flush()
            # diff --git a/path b/path
            m = re.match(r"diff --git a/(.+?) b/(.+)$", line)
            path = m.group(2) if m else "unknown"
            current = DiffFile(path=path, old_path=path, status="modified", diff="")
            continue
        if current is None:
            continue
        if line.startswith("new file mode"):
            current.status = "added"
        elif line.startswith("deleted file mode"):
            current.status = "deleted"
        elif line.startswith("rename from "):
            current.status = "renamed"
            current.old_path = line[len("rename from ") :].strip()
        elif line.startswith("rename to "):
            current.path = line[len("rename to ") :].strip()
        elif line.startswith("--- ") or line.startswith("+++ ") or line.startswith("index "):
            continue
        else:
            hunk_lines.append(line)
    flush()
    return out


class GitHubProvider:
    name = "github"

    def __init__(self, *, base_url: str, token: str, repo_id: str) -> None:
        self.base_url = _normalize_base_url(base_url)
        # Token is optional: public repositories can be read anonymously (GitHub
        # rate-limits unauthenticated calls to 60/hour and comments require auth).
        self.token = (token or "").strip()
        self.repo_full_name = str(repo_id or "").strip().strip("/")

    def _require_repo(self) -> str:
        if not self.repo_full_name or "/" not in self.repo_full_name:
            raise ValueError("GitHub repo must be set as owner/repo")
        return self.repo_full_name

    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    async def test_connection(self) -> dict[str, Any]:
        if not self.token:
            # Anonymous: verify the public repo is reachable instead of /user.
            async with httpx.AsyncClient(timeout=30.0) as client:
                r = await client.get(
                    f"{self.base_url}/repos/{self._require_repo()}", headers=self._headers()
                )
                r.raise_for_status()
                repo = r.json()
            return {
                "ok": True,
                "display_name": "anonymous (public repo, read-only)",
                "repos": [{"id": repo.get("full_name", ""), "name": repo.get("full_name", "")}],
            }
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.get(f"{self.base_url}/user", headers=self._headers())
            r.raise_for_status()
            user = r.json()
        repos = await self.list_repos()
        return {"ok": True, "display_name": user.get("name") or user.get("login"), "repos": repos}

    async def list_repos(self, *, limit: int = 100) -> list[dict[str, str]]:
        if not self.token:
            full = self.repo_full_name
            return [{"id": full, "name": full}] if full else []
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.get(
                f"{self.base_url}/user/repos",
                headers=self._headers(),
                params={"per_page": min(max(limit, 1), 100), "sort": "updated"},
            )
            r.raise_for_status()
            rows = r.json()
        out: list[dict[str, str]] = []
        for p in rows if isinstance(rows, list) else []:
            full = str(p.get("full_name") or "")
            if full:
                out.append({"id": full, "name": full})
        return out

    @staticmethod
    def _normalize_state(pr: dict[str, Any]) -> str:
        """Map GitHub's open/closed(+merged_at) onto the platform's opened/merged/closed."""
        if pr.get("merged_at") or pr.get("merged"):
            return "merged"
        return "opened" if str(pr.get("state") or "open") == "open" else "closed"

    def _to_info(self, pr: dict[str, Any]) -> MergeRequestInfo:
        head = pr.get("head") or {}
        return MergeRequestInfo(
            external_id=str(pr.get("id") or pr.get("number") or ""),
            iid=str(pr.get("number") or ""),
            title=str(pr.get("title") or ""),
            author=str((pr.get("user") or {}).get("login") or ""),
            source_branch=str(head.get("ref") or ""),
            target_branch=str((pr.get("base") or {}).get("ref") or ""),
            head_sha=str(head.get("sha") or ""),
            state=self._normalize_state(pr),
            web_url=str(pr.get("html_url") or ""),
            review_url="",
            raw=pr,
        )

    async def _deployment_url(self, ref: str) -> str:
        if not ref:
            return ""
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                r = await client.get(
                    f"{self.base_url}/repos/{self._require_repo()}/deployments",
                    headers=self._headers(),
                    params={"ref": ref, "per_page": 1},
                )
                if r.status_code != 200:
                    return ""
                deployments = r.json()
            if not isinstance(deployments, list) or not deployments:
                return ""
            dep_id = deployments[0].get("id")
            async with httpx.AsyncClient(timeout=20.0) as client:
                r = await client.get(
                    f"{self.base_url}/repos/{self._require_repo()}/deployments/{dep_id}/statuses",
                    headers=self._headers(),
                    params={"per_page": 1},
                )
                if r.status_code != 200:
                    return ""
                statuses = r.json()
            if isinstance(statuses, list) and statuses:
                return str(statuses[0].get("environment_url") or "")
        except Exception as exc:
            logger.debug("GitHub review URL resolution skipped: %s", exc)
        return ""

    async def list_merge_requests(self, *, state: str = "opened", limit: int = 50) -> list[MergeRequestInfo]:
        gh_state = (
            "open"
            if state in ("opened", "open")
            else "closed"
            if state in ("closed", "merged")
            else "all"
        )
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.get(
                f"{self.base_url}/repos/{self._require_repo()}/pulls",
                headers=self._headers(),
                params={"state": gh_state, "per_page": min(max(limit, 1), 100), "sort": "updated"},
            )
            if _is_rate_limited(r):
                # Anonymous GitHub REST is capped at ~60 req/hr; a PAT raises this to ~5000/hr.
                # Callers should fall back to cached MRs — do not confuse this with the LLM.
                auth = "authenticated" if self.token else "anonymous (no access token)"
                raise RuntimeError(
                    f"GitHub API rate limit exceeded ({auth}). "
                    "This is source-control sync, not the LLM. "
                    "Add a GitHub personal access token under QE Configuration → Access token "
                    "(public_repo / pull requests read), or wait for the quota to reset and use "
                    "cached merge requests."
                )
            r.raise_for_status()
            rows = r.json()
        out = [self._to_info(pr) for pr in (rows if isinstance(rows, list) else [])]
        if state in ("merged",):
            out = [info for info in out if info.state == "merged"]
        elif state in ("closed",):
            out = [info for info in out if info.state == "closed"]
        for info in out:
            dep = await self._deployment_url(info.source_branch)
            info.review_url = dep or extract_review_url_from_text(
                str((info.raw or {}).get("body") or "")
            )
        return out

    async def _resolve_head_sha(self, mr_ref: str) -> str:
        """Resolve refs/pull/N/head via git ls-remote (does not consume REST quota)."""
        url = await self.clone_auth_url()
        ref = self.pull_ref(str(mr_ref))
        try:
            proc = await asyncio.create_subprocess_exec(
                "git",
                "ls-remote",
                url,
                ref,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=60.0)
            line = (stdout or b"").decode(errors="replace").strip().splitlines()
            if line:
                return line[0].split()[0]
        except Exception as exc:
            logger.debug("git ls-remote for %s failed: %s", ref, exc)
        return ""

    async def _get_merge_request_via_html(self, mr_ref: str) -> MergeRequestInfo:
        """Fallback when the REST API is rate-limited — scrape the public PR page."""
        repo = self._require_repo()
        html_url = f"https://github.com/{repo}/pull/{mr_ref}"
        title = f"Pull Request #{mr_ref}"
        state = "opened"
        author = ""
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            r = await client.get(html_url, headers={"Accept": "text/html"})
            r.raise_for_status()
            html = r.text
        m = re.search(r'property="og:title"\s+content="([^"]+)"', html)
        if m:
            # "Title by author · Pull Request #N · owner/repo"
            raw = m.group(1)
            title = re.sub(r"\s+by\s+.+$", "", raw.split(" · ")[0]).strip() or title
            am = re.search(r"\sby\s+([^\s·]+)", raw)
            if am:
                author = am.group(1)
        if re.search(r"\bMerged\b", html):
            state = "merged"
        elif re.search(r"\bClosed\b", html) and not re.search(r"\bOpen\b", html[:5000]):
            state = "closed"
        head_sha = await self._resolve_head_sha(mr_ref)
        return MergeRequestInfo(
            external_id=str(mr_ref),
            iid=str(mr_ref),
            title=title,
            author=author,
            source_branch="",
            target_branch="main",
            head_sha=head_sha,
            state=state,
            web_url=html_url,
            review_url="",
            raw={"source": "html_fallback", "number": mr_ref},
        )

    async def _get_diff_via_patch(self, mr_ref: str) -> list[DiffFile]:
        """Fallback when the REST API is rate-limited — use patch-diff.githubusercontent.com."""
        repo = self._require_repo()
        url = f"https://patch-diff.githubusercontent.com/raw/{repo}/pull/{mr_ref}.diff"
        async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
            r = await client.get(url)
            r.raise_for_status()
            return _parse_unified_diff(r.text)

    async def get_merge_request(self, mr_ref: str) -> MergeRequestInfo:
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.get(
                f"{self.base_url}/repos/{self._require_repo()}/pulls/{mr_ref}",
                headers=self._headers(),
            )
            if _is_rate_limited(r):
                logger.warning("GitHub API rate-limited on get_merge_request; using HTML fallback")
                return await self._get_merge_request_via_html(mr_ref)
            r.raise_for_status()
            pr = r.json()
        info = self._to_info(pr)
        dep = await self._deployment_url(info.source_branch)
        info.review_url = dep or extract_review_url_from_text(str(pr.get("body") or ""))
        return info

    async def get_file_text(self, path: str, *, ref: str) -> str:
        """Fetch a single file via GitHub Contents API (no clone)."""
        file_path = str(path or "").lstrip("/")
        if not file_path or not ref:
            return ""
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.get(
                f"{self.base_url}/repos/{self._require_repo()}/contents/{file_path}",
                headers={**self._headers(), "Accept": "application/vnd.github.raw"},
                params={"ref": ref},
            )
            if r.status_code != 200:
                return ""
            return r.text

    async def get_diff(self, mr_ref: str) -> list[DiffFile]:
        async with httpx.AsyncClient(timeout=45.0) as client:
            r = await client.get(
                f"{self.base_url}/repos/{self._require_repo()}/pulls/{mr_ref}/files",
                headers=self._headers(),
                params={"per_page": 100},
            )
            if _is_rate_limited(r):
                logger.warning("GitHub API rate-limited on get_diff; using patch-diff fallback")
                return await self._get_diff_via_patch(mr_ref)
            r.raise_for_status()
            rows = r.json()
        status_map = {"added": "added", "removed": "deleted", "modified": "modified", "renamed": "renamed"}
        out: list[DiffFile] = []
        for f in rows if isinstance(rows, list) else []:
            out.append(
                DiffFile(
                    path=str(f.get("filename") or ""),
                    old_path=str(f.get("previous_filename") or f.get("filename") or ""),
                    status=status_map.get(str(f.get("status") or ""), "modified"),
                    diff=str(f.get("patch") or ""),
                )
            )
        return out

    async def post_comment(self, mr_ref: str, body: str) -> None:
        if not self.token:
            raise ValueError("A GitHub access token is required to post pull request comments")
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.post(
                f"{self.base_url}/repos/{self._require_repo()}/issues/{mr_ref}/comments",
                headers=self._headers(),
                json={"body": body},
            )
            r.raise_for_status()

    def pull_ref(self, iid: str) -> str:
        return f"refs/pull/{iid}/head"

    async def clone_auth_url(self) -> str:
        host = "github.com"
        if "api.github.com" not in self.base_url:
            # GitHub Enterprise: base_url like https://ghe.company.com/api/v3
            host = urlsplit(self.base_url).netloc or host
        if not self.token:
            return f"https://{host}/{self._require_repo()}.git"
        return f"https://x-access-token:{self.token}@{host}/{self._require_repo()}.git"
