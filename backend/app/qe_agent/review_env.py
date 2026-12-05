"""Resolve the deployed / review-app URL for an open MR without cloning the repo.

Sources (first match wins when callers combine them):
1. Explicit run option / SCM deployment environment URL
2. HTTP(S) links in the MR description (Review App, Preview, temp env, …)
3. Project review_url_template with {mr_iid}/{branch}/… placeholders
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

# Prefer links that look like ephemeral / preview environments.
_PREFERRED_HINTS = (
    "review",
    "preview",
    "deploy",
    "staging",
    "temp",
    "ephemeral",
    "vercel",
    "netlify",
    "pages.dev",
    "herokuapp",
    "cloudfront",
    "ngrok",
    "trycloudflare",
    "onrender",
    "railway",
    "fly.dev",
)

_URL_RE = re.compile(r"https?://[^\s<>\)\]\"']+", re.I)

# Hosts that are almost never the app under test.
_SKIP_HOST_FRAGMENTS = (
    "gitlab.com",
    "github.com",
    "githubusercontent.com",
    "atlassian.net",
    "jira.",
    "confluence.",
    "youtube.com",
    "youtu.be",
    "twitter.com",
    "x.com",
    "linkedin.com",
    "docs.google.com",
    "notion.so",
    "slack.com",
    "microsoft.com",
    "office.com",
)


def _clean_url(raw: str) -> str:
    u = (raw or "").strip().rstrip(".,);]\">'")
    return u


def _host_ok(url: str) -> bool:
    try:
        host = (urlparse(url).hostname or "").lower()
    except Exception:
        return False
    if not host:
        return False
    return not any(frag in host for frag in _SKIP_HOST_FRAGMENTS)


def extract_review_url_from_text(text: str) -> str:
    """Pick the best candidate app URL from MR description / comments text."""
    if not text:
        return ""
    urls = [_clean_url(m.group(0)) for m in _URL_RE.finditer(text)]
    urls = [u for u in urls if u.startswith(("http://", "https://")) and _host_ok(u)]
    if not urls:
        return ""

    scored: list[tuple[int, str]] = []
    for u in urls:
        low = u.lower()
        score = 0
        for hint in _PREFERRED_HINTS:
            if hint in low:
                score += 3
        # Label proximity: "Review app: https://…"
        idx = text.lower().find(low[:40]) if len(low) >= 12 else -1
        if idx > 0:
            window = text[max(0, idx - 48) : idx].lower()
            if any(h in window for h in ("review", "preview", "deploy", "env", "app", "url", "demo")):
                score += 4
        scored.append((score, u))
    scored.sort(key=lambda t: (-t[0], len(t[1])))
    # Prefer a hinted URL; otherwise first remaining HTTP(S) link that isn't SCM/docs.
    best_score, best = scored[0]
    if best_score > 0:
        return best
    return scored[0][1]


def format_review_url_template(
    template: str,
    *,
    mr_iid: str = "",
    branch: str = "",
    head_sha: str = "",
) -> str:
    """Expand common placeholders in review_url_template. Unknown keys stay literal."""
    tpl = (template or "").strip()
    if not tpl:
        return ""
    if not any(tok in tpl for tok in ("{", "$", "%")):
        # Literal fallback URL (same for every MR) — still valid.
        return tpl
    branch_slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", (branch or "").strip()).strip("-").lower()
    short_sha = (head_sha or "")[:8]
    mapping = {
        "mr_iid": mr_iid,
        "iid": mr_iid,
        "mr": mr_iid,
        "branch": branch or branch_slug,
        "branch_slug": branch_slug,
        "source_branch": branch or branch_slug,
        "sha": head_sha,
        "head_sha": head_sha,
        "short_sha": short_sha,
    }
    out = tpl
    # ${var} and {var}
    for key, val in mapping.items():
        out = out.replace(f"${{{key}}}", str(val))
        out = out.replace(f"{{{key}}}", str(val))
    # %s-style not supported; leave as-is
    return out.strip()


def resolve_review_url(
    *,
    options: dict[str, Any] | None = None,
    info_review_url: str = "",
    mr_description: str = "",
    review_url_template: str = "",
    mr_iid: str = "",
    branch: str = "",
    head_sha: str = "",
) -> str:
    """Unified resolution used by analyze/run pipelines."""
    opts = options or {}
    explicit = str(opts.get("review_url") or "").strip()
    if explicit:
        return explicit
    scm = (info_review_url or "").strip()
    if scm:
        return scm
    from_desc = extract_review_url_from_text(mr_description)
    if from_desc:
        return from_desc
    return format_review_url_template(
        review_url_template,
        mr_iid=mr_iid,
        branch=branch,
        head_sha=head_sha,
    )
