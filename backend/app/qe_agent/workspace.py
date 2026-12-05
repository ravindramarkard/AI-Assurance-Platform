"""Local git workspace management for QE Agent runs — shallow clone + checkout.

Token-authenticated remote URLs are only ever passed as subprocess arguments (never
logged) and the remote is scrubbed back to a non-authenticated placeholder once a
checkout completes, so a token does not linger in .git/config on disk longer than
a single clone/fetch operation.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
from pathlib import Path

from ..config import settings

logger = logging.getLogger(__name__)


class GitCommandError(RuntimeError):
    pass


def workspace_root(project_id: str) -> Path:
    root = Path(settings.data_dir) / "qe_workspaces" / project_id
    root.mkdir(parents=True, exist_ok=True)
    return root


def run_workspace(project_id: str, run_id: str) -> Path:
    """Per-run sandbox so concurrent MR pipelines do not clash on checkout/runner."""
    d = workspace_root(project_id) / "runs" / run_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def repo_dir(project_id: str, *, run_id: str | None = None) -> Path:
    if run_id:
        d = run_workspace(project_id, run_id) / "repo"
    else:
        d = workspace_root(project_id) / "repo"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _redact(arg: str) -> str:
    if "://" in arg and "@" in arg:
        scheme, rest = arg.split("://", 1)
        if "@" in rest:
            _, host_path = rest.split("@", 1)
            return f"{scheme}://***@{host_path}"
    return arg


async def _run_git(args: list[str], *, cwd: Path, timeout: float = 180.0) -> str:
    proc = await asyncio.create_subprocess_exec(
        "git",
        *args,
        cwd=str(cwd),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError as exc:
        proc.kill()
        safe_args = [_redact(a) for a in args]
        raise GitCommandError(f"git {' '.join(safe_args)} timed out after {timeout}s") from exc
    if proc.returncode != 0:
        safe_args = [_redact(a) for a in args]
        raise GitCommandError(
            f"git {' '.join(safe_args)} failed ({proc.returncode}): "
            f"{_redact(stderr.decode(errors='replace'))[:800]}"
        )
    return stdout.decode(errors="replace")


async def _sanitize_remote(d: Path) -> None:
    try:
        await _run_git(["remote", "set-url", "origin", "about:blank"], cwd=d)
    except GitCommandError:
        pass


async def ensure_repo(
    project_id: str,
    auth_clone_url: str,
    *,
    run_id: str | None = None,
) -> Path:
    """Ensure a local clone exists and is reachable; (re)initialize if missing/corrupt.

    When ``run_id`` is set, uses an isolated clone under ``runs/<run_id>/repo`` so
    concurrent pipelines can checkout different MRs at the same time. A shared
    project clone (no run_id) is reused as ``--reference`` to speed up per-run clones.
    """
    d = repo_dir(project_id, run_id=run_id)
    git_dir = d / ".git"
    if not git_dir.exists():
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True, exist_ok=True)
        clone_args = ["clone", "--filter=blob:none", "--no-checkout"]
        # Reuse objects from the shared project clone when spinning a per-run sandbox.
        if run_id:
            shared = workspace_root(project_id) / "repo" / ".git"
            if shared.exists():
                clone_args.extend(["--reference", str(workspace_root(project_id) / "repo")])
        clone_args.extend([auth_clone_url, "."])
        await _run_git(clone_args, cwd=d, timeout=300.0)
    else:
        await _run_git(["remote", "set-url", "origin", auth_clone_url], cwd=d)
    return d


async def checkout_ref(
    project_id: str,
    auth_clone_url: str,
    *,
    ref: str,
    default_branch: str = "main",
    fallback_refs: list[str] | None = None,
    run_id: str | None = None,
) -> str:
    """Fetch and checkout a ref (branch, server-side PR ref, or sha), trying fallbacks in
    order — a merged MR's source branch is often deleted, but refs/pull/N/head (GitHub)
    or refs/merge-requests/N/head (GitLab) and the head sha remain fetchable.
    Returns the resolved HEAD sha."""
    candidates = [r for r in [ref, *(fallback_refs or [])] if r]
    # de-dupe while preserving order
    seen: set[str] = set()
    candidates = [c for c in candidates if not (c in seen or seen.add(c))]
    if not candidates:
        raise ValueError("No branch/ref to checkout for this merge request")
    # Warm the shared project clone first (best-effort) so --reference helps.
    if run_id:
        try:
            await ensure_repo(project_id, auth_clone_url, run_id=None)
        except Exception:
            logger.debug("shared repo warm failed; continuing with per-run clone", exc_info=True)
    d = await ensure_repo(project_id, auth_clone_url, run_id=run_id)
    last_error: Exception | None = None
    fetched = False
    for candidate in candidates:
        try:
            await _run_git(["fetch", "--depth", "50", "origin", candidate], cwd=d, timeout=300.0)
            fetched = True
            logger.info("QE checkout: fetched %s (run=%s)", candidate, run_id or "-")
            break
        except GitCommandError as exc:
            last_error = exc
            logger.info("QE checkout: could not fetch %s, trying next ref", candidate)
    if not fetched:
        await _sanitize_remote(d)
        raise GitCommandError(
            f"Could not fetch any of {candidates} from origin: {last_error}"
        ) from last_error
    await _run_git(["checkout", "--force", "FETCH_HEAD"], cwd=d)
    try:
        await _run_git(["fetch", "--depth", "1", "origin", default_branch], cwd=d, timeout=120.0)
    except GitCommandError:
        logger.debug("could not fetch default branch %s for diffing", default_branch)
    head = (await _run_git(["rev-parse", "HEAD"], cwd=d)).strip()
    await _sanitize_remote(d)
    return head


async def diff_against_target(
    project_id: str, *, target_ref: str, run_id: str | None = None
) -> str:
    """Unified diff of the checked-out ref against origin/<target_ref> (best effort)."""
    d = repo_dir(project_id, run_id=run_id)
    try:
        return await _run_git(["diff", f"origin/{target_ref}...HEAD"], cwd=d, timeout=120.0)
    except GitCommandError:
        return ""


def cleanup_run(project_id: str, run_id: str) -> None:
    shutil.rmtree(run_workspace(project_id, run_id), ignore_errors=True)


def cleanup(project_id: str) -> None:
    shutil.rmtree(workspace_root(project_id), ignore_errors=True)
