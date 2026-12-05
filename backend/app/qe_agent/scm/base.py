"""Common data shapes for QE Agent source-control providers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable


@dataclass
class MergeRequestInfo:
    external_id: str
    iid: str
    title: str
    author: str
    source_branch: str
    target_branch: str
    head_sha: str
    state: str
    web_url: str
    review_url: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    def to_row(self) -> dict[str, Any]:
        return {
            "external_id": self.external_id,
            "iid": self.iid,
            "title": self.title,
            "author": self.author,
            "source_branch": self.source_branch,
            "target_branch": self.target_branch,
            "head_sha": self.head_sha,
            "state": self.state,
            "web_url": self.web_url,
            "review_url": self.review_url,
            "raw": self.raw,
        }


@dataclass
class DiffFile:
    path: str
    old_path: str
    status: str  # added | modified | deleted | renamed
    diff: str


@runtime_checkable
class ScmProvider(Protocol):
    """Structural interface implemented by GitLabProvider / GitHubProvider."""

    name: str

    async def test_connection(self) -> dict[str, Any]: ...

    async def list_repos(self) -> list[dict[str, str]]: ...

    async def list_merge_requests(self, *, state: str = "opened") -> list[MergeRequestInfo]: ...

    async def get_merge_request(self, mr_ref: str) -> MergeRequestInfo: ...

    async def get_diff(self, mr_ref: str) -> list[DiffFile]: ...

    async def clone_auth_url(self) -> str: ...

    def pull_ref(self, iid: str) -> str:
        """Server-side ref that survives source-branch deletion (e.g. refs/pull/N/head)."""
        ...

    async def post_comment(self, mr_ref: str, body: str) -> None: ...
