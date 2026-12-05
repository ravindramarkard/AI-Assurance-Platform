"""Diff analysis — map a merge request diff to affected features/screens, risk, and proposed scenarios."""

from __future__ import annotations

import hashlib
import logging
import re
from typing import Any

from ..api_test.ai import invoke_llm_json
from .scm.base import DiffFile

logger = logging.getLogger(__name__)

_TEST_PATTERNS = (
    re.compile(r"\.(spec|test)\.(t|j)sx?$", re.I),
    re.compile(r"(^|/)(tests?|e2e|__tests__|cypress|playwright)/", re.I),
)

_FEATURE_HINTS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(^|/)(login|auth|session)", re.I), "Authentication"),
    (re.compile(r"(^|/)(checkout|payment|billing|cart)", re.I), "Checkout & Payments"),
    (re.compile(r"(^|/)(search)", re.I), "Search"),
    (re.compile(r"(^|/)(profile|account|settings)", re.I), "Account Settings"),
    (re.compile(r"(^|/)(api|routes?|controllers?)", re.I), "API Layer"),
    (re.compile(r"(^|/)(nav|header|footer|layout)", re.I), "Navigation / Layout"),
]


_GENERATED_PATTERNS = (
    re.compile(r"(^|/)(package-lock\.json|yarn\.lock|pnpm-lock\.yaml|poetry\.lock|Cargo\.lock|go\.sum|composer\.lock|Gemfile\.lock)$", re.I),
    re.compile(r"\.(min\.js|min\.css|map|snap|lock)$", re.I),
    re.compile(r"(^|/)(dist|build|vendor|node_modules)/", re.I),
)


def is_test_file(path: str) -> bool:
    return any(p.search(path) for p in _TEST_PATTERNS)


def is_generated_file(path: str) -> bool:
    """Lockfiles / build artefacts: listed as changed, but excluded from LLM diff excerpts."""
    return any(p.search(path) for p in _GENERATED_PATTERNS)


def _smoke_scenarios(features: list[str], mr_title: str) -> list[dict[str, Any]]:
    """Deterministic fallback when the LLM is unavailable: one smoke scenario per feature.

    Cap at 2 scenarios so a local-LLM outage doesn't explode into a long suite of
    near-identical page-load checks. Prefer non-generic feature labels first.
    """
    preferred = [f for f in features if f and f.lower() not in ("general",)]
    ordered = (preferred + [f for f in features if f not in preferred]) or ["General"]
    out: list[dict[str, Any]] = []
    for feat in ordered[:2]:
        out.append(
            {
                "title": f"Smoke: {feat} still loads and renders after '{mr_title[:60] or 'change'}'",
                "feature": feat,
                "steps": [
                    "Open the application base URL",
                    "Wait for the page to finish loading and verify the document has a non-empty title",
                    "Verify the login form or primary content is visible",
                    "Check the page shows no uncaught exceptions",
                ],
                "priority": "medium",
            }
        )
    return out


def heuristic_feature_for(path: str) -> str:
    for pattern, label in _FEATURE_HINTS:
        if pattern.search(path):
            return label
    parts = [p for p in path.split("/") if p]
    if len(parts) >= 2:
        return parts[-2].replace("-", " ").replace("_", " ").title()
    return "General"


def diff_fingerprint(files: list[DiffFile]) -> str:
    blob = "\n".join(sorted(f.path for f in files))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def _changed_summary(files: list[DiffFile]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for f in files:
        if is_test_file(f.path):
            continue
        out.append(
            {
                "path": f.path,
                "status": f.status,
                "feature": heuristic_feature_for(f.path),
                "diff_excerpt": (f.diff or "")[:1200],
            }
        )
    return out


async def analyze_diff(
    files: list[DiffFile], *, mr_title: str = "", mr_description: str = ""
) -> dict[str, Any]:
    """Return {features, risk, summary, scenarios, changed_files}."""
    changed = _changed_summary(files)
    features = sorted({c["feature"] for c in changed}) or ["General"]
    heuristic: dict[str, Any] = {
        "features": features,
        "risk": "high" if len(changed) > 20 else ("medium" if len(changed) > 5 else "low"),
        "summary": f"{len(changed)} non-test file(s) changed across {len(features)} feature area(s).",
        "scenarios": _smoke_scenarios(features, mr_title) if changed else [],
        "changed_files": changed,
        "ai_used": False,
    }
    if not changed:
        return heuristic

    system = (
        "You are a senior QA engineer reviewing a merge request diff. "
        "Identify the user-facing features affected and propose concrete Playwright test scenarios. "
        'Return ONLY JSON: {"features":[string], "risk":"low|medium|high", "summary":string, '
        '"scenarios":[{"title":string,"feature":string,"steps":[string],"priority":"low|medium|high"}]}. '
        "No markdown, no commentary."
    )
    # Keep prompts small enough for slow local models: skip lockfiles/build output
    # from the excerpts and cap the overall budget.
    excerpt_sources = [c for c in changed if not is_generated_file(c["path"])] or changed
    diff_excerpts = "\n".join(
        f"--- {c['path']} ---\n{c['diff_excerpt'][:600]}" for c in excerpt_sources[:12]
    )[:4000]
    file_list = "\n".join(f"- {c['path']} [{c['status']}] ({c['feature']})" for c in changed[:60])
    user = (
        f"MR title: {mr_title}\nMR description: {(mr_description or '')[:800]}\n\n"
        f"Changed files (heuristic feature guess in parentheses):\n{file_list}\n\n"
        f"Diff excerpts (truncated):\n{diff_excerpts}\n\n"
        "Propose 3-8 high-value end-to-end scenarios a QE would regression-test for this change. "
        "Favor scenarios that exercise the actual UI flow a user would take."
    )
    try:
        data = await invoke_llm_json(system, user, required=True)
    except Exception as exc:
        logger.warning("QE diff analysis LLM call failed, using heuristics: %s", exc)
        return heuristic
    if not isinstance(data, dict):
        return heuristic

    out = dict(heuristic)
    if isinstance(data.get("features"), list) and data["features"]:
        cleaned = sorted({str(x).strip() for x in data["features"] if str(x).strip()})
        if cleaned:
            out["features"] = cleaned
    if data.get("risk") in ("low", "medium", "high"):
        out["risk"] = data["risk"]
    if isinstance(data.get("summary"), str) and data["summary"].strip():
        out["summary"] = data["summary"].strip()[:1000]

    scenarios: list[dict[str, Any]] = []
    for s in data.get("scenarios") or []:
        if not isinstance(s, dict) or not str(s.get("title") or "").strip():
            continue
        steps = [str(x) for x in (s.get("steps") or []) if str(x).strip()]
        priority = s.get("priority") if s.get("priority") in ("low", "medium", "high") else "medium"
        scenarios.append(
            {
                "title": str(s["title"]).strip()[:160],
                "feature": str(s.get("feature") or out["features"][0]).strip()[:80],
                "steps": steps[:12],
                "priority": priority,
            }
        )
    # Keep deterministic smoke scenarios when the LLM returns none (common with
    # lockfile-only / truncated responses from slow local models).
    if scenarios:
        out["scenarios"] = scenarios
        out["ai_used"] = True
    else:
        out["scenarios"] = heuristic["scenarios"]
        out["ai_used"] = False
    return out
