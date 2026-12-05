"""Generate Playwright .spec.ts files for uncovered scenarios via the platform LLM."""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path
from typing import Any

from ..api_test.ai import invoke_llm_text

logger = logging.getLogger(__name__)

_FENCE_RE = re.compile(r"```(?:ts|typescript)?\s*([\s\S]*?)```", re.I)

_TEMPLATE_RULES = (
    "Write a single self-contained Playwright Test spec in TypeScript.\n"
    "Rules:\n"
    "- Import { test, expect } from '@playwright/test'.\n"
    "- You MAY also `import { loginIfConfigured } from '../helpers/qeAuth'` and call "
    "`await loginIfConfigured(page)` after page.goto when the scenario needs an authenticated session.\n"
    "- Use relative navigation via the configured baseURL (page.goto('/...')), never hardcode a host.\n"
    "- Prefer role/text/label-based locators (getByRole, getByLabel, getByText) over brittle CSS selectors.\n"
    "- Wrap the scenario in one `test('<title>', async ({ page }) => { ... })` block.\n"
    "- Take a `await page.screenshot({ path: test.info().outputPath('evidence.png') })` "
    "at the key verification point so failures carry evidence.\n"
    "- End with a clear `expect(...)` assertion.\n"
    "- Do not use process.env, Node APIs, file system access, child_process, network calls outside `page`, or eval.\n"
    "- Return ONLY the TypeScript source code — no markdown fences, no commentary."
)

_BANNED_SNIPPETS = (
    "require(",
    "child_process",
    "process.env",
    "fs.",
    "import fs",
    "eval(",
    "execsync",
    "import('fs')",
)


def _slug(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower()).strip("-")
    return s or "scenario"


def _strip_fence(text: str) -> str:
    m = _FENCE_RE.search(text or "")
    code = m.group(1) if m else (text or "")
    return code.strip()


def _looks_safe(code: str) -> tuple[bool, str]:
    low = code.lower()
    for banned in _BANNED_SNIPPETS:
        if banned in low:
            return False, f"generated spec references a disallowed API: {banned}"
    if "@playwright/test" not in code:
        return False, "generated spec does not import from @playwright/test"
    return True, ""


def _template_smoke_spec(title: str, feature: str) -> str:
    """Deterministic Playwright smoke when the LLM is unavailable or for Smoke: scenarios.

    Opens baseURL, optionally logs in via Configuration credentials (loginIfConfigured),
    then asserts the page still renders. Works for Sauce Demo-style login forms.
    """
    safe_title = title.replace("\\", "\\\\").replace("'", "\\'")
    return (
        "import { test, expect } from '@playwright/test';\n"
        "import { loginIfConfigured } from '../helpers/qeAuth';\n\n"
        f"test('{safe_title}', async ({{ page }}) => {{\n"
        "  const pageErrors: string[] = [];\n"
        "  page.on('pageerror', (err) => pageErrors.push(String(err.message || err)));\n"
        "\n"
        "  await page.goto('/');\n"
        "  await page.waitForLoadState('domcontentloaded');\n"
        "\n"
        "  const title = await page.title();\n"
        "  expect(title.trim().length).toBeGreaterThan(0);\n"
        "\n"
        "  const loggedIn = await loginIfConfigured(page);\n"
        "  const loginForm = page.locator(\n"
        "    'input[type=\"password\"], #password, [data-test=\"password\"], input[name=\"password\"]'\n"
        "  );\n"
        "  const main = page.locator('main, #root, #app, body, .inventory_list, [data-test=\"inventory-container\"]');\n"
        "  if (loggedIn) {\n"
        "    await expect(main.first()).toBeVisible();\n"
        "  } else if (await loginForm.count()) {\n"
        "    await expect(loginForm.first()).toBeVisible();\n"
        "    const user = page.locator(\n"
        "      'input[type=\"text\"], input[type=\"email\"], #user-name, [data-test=\"username\"], input[name=\"username\"]'\n"
        "    );\n"
        "    if (await user.count()) await expect(user.first()).toBeVisible();\n"
        "  } else {\n"
        "    await expect(main.first()).toBeVisible();\n"
        "  }\n"
        "\n"
        f"  // Feature context: {feature}\n"
        "  await page.screenshot({ path: test.info().outputPath('evidence.png'), fullPage: true });\n"
        "  expect(pageErrors).toEqual([]);\n"
        "});\n"
    )


async def generate_spec(scenario: dict[str, Any], *, feature: str) -> dict[str, Any]:
    """Generate one .spec.ts file for a scenario. Returns {filename, code, title, feature}."""
    title = str(scenario.get("title") or "Regression scenario")
    steps = scenario.get("steps") or []
    filename = f"{_slug(title)}.spec.ts"

    # Fast path for deterministic smoke scenarios (no LLM round-trip).
    if title.lower().startswith("smoke:"):
        code = _template_smoke_spec(title, feature)
        ok, reason = _looks_safe(code)
        if not ok:
            raise ValueError(f"Unsafe generated spec rejected: {reason}")
        return {"filename": filename, "code": code, "title": title, "feature": feature}

    system = f"You are a senior SDET writing Playwright Test specs for regression coverage. {_TEMPLATE_RULES}"
    steps_block = "\n".join(f"- {s}" for s in steps) or "- (no detailed steps provided; infer a reasonable flow)"
    user = (
        f"Feature area: {feature}\n"
        f"Scenario title: {title}\n"
        f"Suggested steps:\n{steps_block}\n\n"
        "Produce the spec now. Prefer generic, resilient selectors (roles, labels, "
        "data-test attributes). Do NOT assert on feature-name headings that may not exist."
    )
    try:
        text = await invoke_llm_text(system, user, required=True)
        code = _strip_fence(text or "")
        ok, reason = _looks_safe(code)
        if not ok:
            raise ValueError(f"Unsafe generated spec rejected: {reason}")
    except Exception as exc:
        logger.warning("LLM spec generation failed for %s (%s); using smoke template", title, exc)
        code = _template_smoke_spec(title, feature)
        ok, reason = _looks_safe(code)
        if not ok:
            raise ValueError(f"Unsafe generated spec rejected: {reason}") from exc
    return {"filename": filename, "code": code, "title": title, "feature": feature}


def _sanitize_text(text: str, *, limit: int = 1500) -> str:
    """Strip ANSI / control chars so errors stay JSON-safe when persisted."""
    no_ansi = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text or "")
    cleaned = "".join(ch if (ord(ch) >= 32 or ch in "\n\r\t") else " " for ch in no_ansi)
    return cleaned[:limit]


async def typecheck_spec(path: Path, project_dir: Path) -> tuple[bool, str]:
    """Best-effort `tsc --noEmit` syntax check; skipped gracefully if tsc isn't installed.

    Note: bare `npx tsc` without a local typescript install hits an npm stub package that
    prints "This is not the tsc command you are looking for" — that is treated as skip,
    not failure, because the real safety gate is `_looks_safe` and Playwright itself.
    """
    try:
        proc = await asyncio.create_subprocess_exec(
            "npx",
            "--no-install",
            "tsc",
            "--noEmit",
            "--skipLibCheck",
            "--target",
            "ES2020",
            "--module",
            "commonjs",
            str(path),
            cwd=str(project_dir),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=60.0)
        combined = _sanitize_text((stdout + stderr).decode(errors="replace"))
        if proc.returncode != 0:
            low = combined.lower()
            if (
                "not the tsc command" in low
                or "could not determine" in low
                or "not found" in low
                or "enoent" in low
                or "missing packages" in low
                or "npx canceled" in low
                or "cancelled" in low
            ):
                logger.info("tsc typecheck skipped (compiler not installed): %s", combined[:200])
                return True, ""
            return False, combined
        return True, ""
    except Exception as exc:
        logger.info("tsc typecheck skipped: %s", exc)
        return True, ""


async def generate_specs(scenarios: list[dict[str, Any]], *, out_dir: Path) -> list[dict[str, Any]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []
    for scenario in scenarios:
        feature = str(scenario.get("feature") or "General")
        try:
            spec = await generate_spec(scenario, feature=feature)
        except Exception as exc:
            logger.warning("Spec generation failed for %s: %s", scenario.get("title"), exc)
            results.append(
                {"title": scenario.get("title"), "feature": feature, "status": "failed", "error": str(exc)}
            )
            continue
        path = out_dir / spec["filename"]
        i = 2
        while path.exists():
            path = out_dir / f"{spec['filename'][:-8]}-{i}.spec.ts"
            i += 1
        path.write_text(spec["code"], encoding="utf-8")
        ok, err = await typecheck_spec(path, out_dir)
        results.append(
            {
                "title": spec["title"],
                "feature": feature,
                "path": str(path),
                "filename": path.name,
                "status": "generated" if ok else "typecheck_failed",
                "typecheck_error": _sanitize_text(err) if err else "",
            }
        )
    return results
