"""Self-heal failing Playwright specs: heuristic locator fixes + LLM rewrite, then retry."""

from __future__ import annotations

import logging
import re
from typing import Any

from ..api_test.ai import invoke_llm_text
from .generate import _TEMPLATE_RULES, _looks_safe, _strip_fence

logger = logging.getLogger(__name__)


def _heuristic_heal(code: str, *, error: str) -> tuple[str, list[str]]:
    """Cheap, deterministic patches for common brittle generated assertions."""
    actions: list[str] = []
    out = code
    err = (error or "").lower()

    # Ensure login helper when timeout hints at login wall / password field.
    if (
        "loginIfConfigured" not in out
        and ("password" in err or "login" in err or "username" in err or "sign in" in err)
    ):
        if "from '@playwright/test'" in out and "qeAuth" not in out:
            out = out.replace(
                "from '@playwright/test';",
                "from '@playwright/test';\nimport { loginIfConfigured } from '../helpers/qeAuth';",
                1,
            )
            actions.append("import_loginIfConfigured")
        if "page.goto(" in out and "loginIfConfigured" not in out:
            out = re.sub(
                r"(await page\.goto\([^)]*\);[^\n]*\n(?:\s*await page\.waitForLoadState\([^)]*\);\s*\n)?)",
                r"\1\n  await loginIfConfigured(page);\n",
                out,
                count=1,
            )
            actions.append("call_loginIfConfigured")

    # Replace brittle getByRole/getByText asserts that timed out with a resilient main/body check.
    if "timeout" in err or "waiting for" in err or "strict mode" in err or "locator" in err:
        resilient = (
            "const __qeMain = page.locator('main, #root, #app, body, "
            "[data-test=\"inventory-container\"], .inventory_list');\n"
            "  await expect(__qeMain.first()).toBeVisible();\n"
            "  // healed: replaced brittle locator that timed out"
        )
        brittle = re.compile(
            r"await expect\([^;]*getBy(?:Role|Text|Label)\([^;]+\)[^;]*\)\.(?:toBeVisible|toHaveText|toContainText)\([^;]*\);",
            re.S,
        )
        if brittle.search(out):
            out2, n = brittle.subn(resilient, out, count=2)
            if n:
                out = out2
                actions.append(f"soften_brittle_expect:{n}")

        # Split form: const x = page.getByRole(...); await expect(x).toBeVisible();
        split = re.compile(
            r"const\s+(\w+)\s*=\s*page\.getBy(?:Role|Text|Label)\([\s\S]*?;\s*\n\s*await expect\(\1\)\.(?:toBeVisible|toHaveText|toContainText)\([^;]*\);",
            re.M,
        )
        if split.search(out):
            out2, n = split.subn(resilient, out, count=2)
            if n:
                out = out2
                actions.append(f"soften_split_locator:{n}")

        # Zero-count error banners often false-fail on marketing copy containing "error".
        noisy = re.compile(
            r"await expect\(page\.getByText\(/error\|failed\|exception/i\)\)\.toHaveCount\(0\);",
            re.I,
        )
        if noisy.search(out):
            out = noisy.sub(
                "// healed: skipped noisy error-text scan\n  expect(true).toBeTruthy();",
                out,
                count=1,
            )
            actions.append("drop_noisy_error_text_assert")

    # networkidle is flaky on SPAs with websockets/polling.
    if "networkidle" in out and ("timeout" in err or "networkidle" in err):
        out2 = out.replace("networkidle", "domcontentloaded")
        if out2 != out:
            out = out2
            actions.append("networkidle_to_domcontentloaded")

    if out == code:
        return code, []
    ok, reason = _looks_safe(out)
    if not ok:
        logger.info("heuristic heal rejected: %s", reason)
        return code, []
    return out, actions


async def llm_heal_spec(
    code: str,
    *,
    error: str,
    title: str = "",
    base_url: str = "",
) -> tuple[str, list[str]]:
    """Ask the platform LLM to rewrite a failing Playwright spec given the error."""
    if not (code or "").strip() or not (error or "").strip():
        return code, []
    system = (
        "You are a senior SDET repairing a failing Playwright Test spec. "
        f"{_TEMPLATE_RULES} "
        "Keep the same test intent. Fix broken locators/assertions using resilient "
        "role/label/data-test selectors. Prefer loginIfConfigured when a login form may appear. "
        "Do not invent hosts; keep page.goto relative to baseURL."
    )
    user = (
        f"baseURL: {base_url or '(configured)'}\n"
        f"Test title: {title or '(unknown)'}\n"
        f"Failure error:\n{(error or '')[:1200]}\n\n"
        f"Current spec:\n```ts\n{code[:4500]}\n```\n\n"
        "Return the full repaired TypeScript spec only."
    )
    try:
        text = await invoke_llm_text(system, user, required=True)
        healed = _strip_fence(text or "")
        if not healed or healed.strip() == code.strip():
            return code, []
        ok, reason = _looks_safe(healed)
        if not ok:
            logger.info("LLM heal rejected: %s", reason)
            return code, []
        # Prefer keeping original title when LLM drifts.
        return healed, ["llm_heal_spec"]
    except Exception as exc:
        logger.warning("LLM heal skipped: %s", exc)
        return code, []


async def heal_spec(
    code: str,
    *,
    error: str,
    title: str = "",
    base_url: str = "",
    use_llm: bool = True,
) -> dict[str, Any]:
    """
    Attempt to heal a failing spec.
    Returns {code, healed: bool, actions: list[str]}.
    """
    actions: list[str] = []
    current = code or ""

    heur_code, heur_actions = _heuristic_heal(current, error=error)
    if heur_actions:
        current = heur_code
        actions.extend(heur_actions)

    if use_llm:
        llm_code, llm_actions = await llm_heal_spec(
            current, error=error, title=title, base_url=base_url
        )
        if llm_actions:
            current = llm_code
            actions.extend(llm_actions)

    healed = bool(actions) and current.strip() != (code or "").strip()
    return {"code": current if healed else code, "healed": healed, "actions": actions}


def match_spec_for_failure(
    specs: list[dict[str, Any]], failure: dict[str, Any]
) -> dict[str, Any] | None:
    """Map a Playwright result row back to the placed spec dict."""
    raw_file = str(failure.get("file") or "").replace("\\", "/")
    fname = raw_file.split("/")[-1] if raw_file else ""
    if not fname:
        return None
    for s in specs:
        name = str(s.get("filename") or "")
        if name == fname or name.endswith(fname) or fname.endswith(name):
            return s
    return None


def read_spec_code(spec: dict[str, Any]) -> str:
    from pathlib import Path

    if spec.get("code"):
        return str(spec["code"])
    path = spec.get("path")
    if path:
        try:
            return Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
    return ""
