"""Coverage indexing — scan the repo for existing Playwright specs, map them to features,
and dedupe proposed regression scenarios against what already exists."""

from __future__ import annotations

import hashlib
import logging
import re
from pathlib import Path
from typing import Any

from .. import db

logger = logging.getLogger(__name__)

_TEST_RE = re.compile(r"""test(?:\.(?:skip|only))?\(\s*(['"`])(.*?)\1""", re.S)
_DESCRIBE_RE = re.compile(r"""describe(?:\.(?:skip|only))?\(\s*(['"`])(.*?)\1""", re.S)

DEFAULT_TEST_GLOBS = [
    "**/*.spec.ts",
    "**/*.spec.tsx",
    "**/*.e2e.ts",
    "e2e/**/*.ts",
    "tests/**/*.spec.ts",
]

_SKIP_DIRS = {"node_modules", ".git", "dist", "build", ".next", "coverage"}
_MAX_SCAN_FILES = 400


def _iter_candidate_files(root: Path, globs: list[str]) -> list[Path]:
    seen: set[Path] = set()
    for pattern in globs or DEFAULT_TEST_GLOBS:
        try:
            for p in root.glob(pattern):
                if not p.is_file():
                    continue
                if any(part in _SKIP_DIRS for part in p.parts):
                    continue
                seen.add(p)
        except (OSError, ValueError):
            continue
    return sorted(seen)[:_MAX_SCAN_FILES]


def _extract_titles(text: str) -> tuple[list[str], list[str]]:
    describes = [m.group(2).strip() for m in _DESCRIBE_RE.finditer(text)]
    tests = [m.group(2).strip() for m in _TEST_RE.finditer(text)]
    return describes, tests


def fingerprint_title(title: str) -> str:
    norm = re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def guess_features_for_spec(rel_path: str, titles: list[str]) -> list[str]:
    from .analyze import heuristic_feature_for

    feats = {heuristic_feature_for(rel_path)}
    for t in titles:
        low = t.lower()
        if "login" in low or "auth" in low:
            feats.add("Authentication")
        if "checkout" in low or "payment" in low or "cart" in low:
            feats.add("Checkout & Payments")
        if "search" in low:
            feats.add("Search")
        if "profile" in low or "account" in low or "settings" in low:
            feats.add("Account Settings")
    return sorted(feats)


async def index_repo_tests(
    project_id: str, repo_root: Path, *, test_globs: list[str] | None = None
) -> int:
    """Scan the checked-out repo for existing Playwright specs and upsert into qe_tests."""
    files = _iter_candidate_files(repo_root, test_globs or DEFAULT_TEST_GLOBS)
    n = 0
    skipped_non_playwright = 0
    for f in files:
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        # Only Playwright Test specs can be re-executed by the QE runner. Other
        # frameworks (WebdriverIO, Cypress, Jest …) are skipped so they are never
        # proposed as "reusable" coverage.
        if "@playwright/test" not in text:
            skipped_non_playwright += 1
            continue
        rel = str(f.relative_to(repo_root)).replace("\\", "/")
        describes, tests = _extract_titles(text)
        titles = tests or describes or [f.stem]
        for title in titles:
            features = guess_features_for_spec(rel, [title, *describes])
            row = await db.upsert_qe_test(
                project_id,
                path=rel,
                title=title[:200],
                tags=[],
                features=features,
                fingerprint=fingerprint_title(title),
                source="existing",
            )
            for feat in features:
                await db.add_qe_test_link(row["id"], "feature", feat)
            await db.add_qe_test_link(row["id"], "file", rel)
            n += 1
    if skipped_non_playwright:
        logger.info(
            "QE coverage index: skipped %d non-Playwright spec file(s) in %s",
            skipped_non_playwright,
            repo_root,
        )
    return n


async def match_tests_for_features(project_id: str, features: list[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for feat in features:
        for t in await db.find_qe_tests_by_feature(project_id, feat):
            if t["id"] in seen:
                continue
            seen.add(t["id"])
            out.append(t)
    return out


def is_duplicate_scenario(
    title: str, existing_tests: list[dict[str, Any]], *, threshold: float = 0.6
) -> dict[str, Any] | None:
    """Token-overlap duplicate check against existing test titles (cheap, dependency-free)."""
    norm_title = set(re.sub(r"[^a-z0-9]+", " ", title.lower()).split())
    if not norm_title:
        return None
    best: dict[str, Any] | None = None
    best_score = 0.0
    for t in existing_tests:
        norm_existing = set(re.sub(r"[^a-z0-9]+", " ", str(t.get("title") or "").lower()).split())
        if not norm_existing:
            continue
        overlap = len(norm_title & norm_existing)
        union = len(norm_title | norm_existing)
        score = overlap / union if union else 0.0
        if score > best_score:
            best_score = score
            best = t
    if best and best_score >= threshold:
        return {**best, "similarity": round(best_score, 2)}
    return None


async def plan_coverage(project_id: str, scenarios: list[dict[str, Any]]) -> dict[str, Any]:
    """For each proposed scenario, decide reuse (existing test) vs generate (new test)."""
    features = sorted({s.get("feature") or "General" for s in scenarios}) or ["General"]
    candidates = await match_tests_for_features(project_id, features)
    reused: list[dict[str, Any]] = []
    to_generate: list[dict[str, Any]] = []
    for s in scenarios:
        dup = is_duplicate_scenario(str(s.get("title") or ""), candidates)
        if dup:
            reused.append({**s, "matched_test": dup})
        else:
            to_generate.append(s)
    return {"reused": reused, "to_generate": to_generate, "existing_candidates": candidates}
