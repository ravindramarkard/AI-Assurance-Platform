"""Per-project Playwright Test runner — bootstrap + execute generated/reused specs."""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
from pathlib import Path
from typing import Any, Awaitable, Callable

from ..config import settings

logger = logging.getLogger(__name__)

EmitFn = Callable[[str, dict[str, Any]], Awaitable[None]]

_PACKAGE_JSON = {
    "name": "qe-agent-runner",
    "private": True,
    "version": "1.0.0",
    "devDependencies": {"@playwright/test": "^1.47.0"},
}


def shared_runner_dir(project_id: str) -> Path:
    """Shared npm/Playwright install for the project (safe to reuse across concurrent runs)."""
    d = Path(settings.data_dir) / "qe_workspaces" / project_id / "runner"
    d.mkdir(parents=True, exist_ok=True)
    return d


def runner_dir(project_id: str, *, run_id: str | None = None) -> Path:
    """Execution cwd. With ``run_id``, an isolated sandbox under ``runs/<run_id>/runner``."""
    if run_id:
        from .workspace import run_workspace

        d = run_workspace(project_id, run_id) / "runner"
        d.mkdir(parents=True, exist_ok=True)
        return d
    return shared_runner_dir(project_id)


def browsers_dir(project_id: str) -> Path:
    """Stable per-project browser cache — avoids Cursor/sandbox PLAYWRIGHT_BROWSERS_PATH leaks."""
    d = shared_runner_dir(project_id) / "ms-playwright"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _runner_env(
    project_id: str,
    *,
    login_username: str = "",
    login_password: str = "",
) -> dict[str, str]:
    import os

    env = {**os.environ, "PLAYWRIGHT_BROWSERS_PATH": str(browsers_dir(project_id))}
    if login_username:
        env["QE_LOGIN_USERNAME"] = login_username
    if login_password:
        env["QE_LOGIN_PASSWORD"] = login_password
    return env


_QE_AUTH_HELPER = """\
import { type Page } from '@playwright/test';

/**
 * Optional login using credentials from QE Agent Configuration
 * (QE_LOGIN_USERNAME / QE_LOGIN_PASSWORD). No-ops when unset or no login form.
 */
export async function loginIfConfigured(page: Page): Promise<boolean> {
  const username = process.env.QE_LOGIN_USERNAME || '';
  const password = process.env.QE_LOGIN_PASSWORD || '';
  if (!username || !password) return false;

  const user = page.locator(
    'input[type="text"], input[type="email"], #user-name, [data-test="username"], input[name="username"]'
  );
  const pass = page.locator(
    'input[type="password"], #password, [data-test="password"], input[name="password"]'
  );
  if (!(await user.count()) || !(await pass.count())) return false;

  await user.first().fill(username);
  await pass.first().fill(password);

  const submit = page.locator(
    'button[type="submit"], input[type="submit"], #login-button, [data-test="login-button"], button:has-text("Login"), button:has-text("Sign in")'
  );
  if (await submit.count()) {
    await submit.first().click();
  } else {
    await pass.first().press('Enter');
  }
  await page.waitForLoadState('domcontentloaded');
  return true;
}
"""


def _ensure_auth_helper(project_id: str, *, run_id: str | None = None) -> None:
    helpers = runner_dir(project_id, run_id=run_id) / "helpers"
    helpers.mkdir(parents=True, exist_ok=True)
    (helpers / "qeAuth.ts").write_text(_QE_AUTH_HELPER, encoding="utf-8")


def _link_shared_node_modules(project_id: str, run_id: str) -> None:
    """Point a per-run runner at the shared node_modules (and package.json)."""
    shared = shared_runner_dir(project_id)
    d = runner_dir(project_id, run_id=run_id)
    pkg = d / "package.json"
    if not pkg.exists() and (shared / "package.json").exists():
        shutil.copy2(shared / "package.json", pkg)
    nm = d / "node_modules"
    shared_nm = shared / "node_modules"
    if nm.exists() or nm.is_symlink():
        return
    if shared_nm.exists():
        try:
            nm.symlink_to(shared_nm, target_is_directory=True)
        except OSError:
            # Fallback: leave missing — ensure_bootstrapped will install into this run dir.
            logger.warning("Could not symlink node_modules for run %s; will install locally", run_id)


def _config_ts(base_url: str, timeout_s: int, *, headed: bool = False) -> str:
    # headed=True → visible browser (headless: false); default is headless CI-style runs.
    headless_js = "false" if headed else "true"
    return (
        "import { defineConfig } from '@playwright/test';\n\n"
        "export default defineConfig({\n"
        "  testDir: './specs',\n"
        f"  timeout: {max(10, timeout_s)} * 1000,\n"
        "  retries: 0,\n"
        "  fullyParallel: false,\n"
        "  workers: 1,\n"
        "  reporter: [['json', { outputFile: 'results.json' }], "
        "['html', { outputFolder: 'html-report', open: 'never' }]],\n"
        "  use: {\n"
        f"    baseURL: {json.dumps(base_url)},\n"
        f"    headless: {headless_js},\n"
        "    trace: 'on',\n"
        "    screenshot: 'on',\n"
        "    video: 'retain-on-failure',\n"
        "  },\n"
        "});\n"
    )


async def _run(
    cmd: list[str], *, cwd: Path, timeout: float, env: dict[str, str] | None = None
) -> tuple[int, str]:
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=str(cwd),
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
    except FileNotFoundError as exc:
        return 127, f"command not found: {cmd[0]} ({exc})"
    assert proc.stdout is not None
    buf: list[bytes] = []
    try:
        while True:
            chunk = await asyncio.wait_for(proc.stdout.readline(), timeout=timeout)
            if not chunk:
                break
            buf.append(chunk)
    except asyncio.TimeoutError:
        proc.kill()
        return 124, (b"".join(buf)).decode(errors="replace") + "\n[timed out]"
    await proc.wait()
    return proc.returncode or 0, (b"".join(buf)).decode(errors="replace")


async def ensure_bootstrapped(
    project_id: str,
    *,
    run_id: str | None = None,
    emit: EmitFn | None = None,
) -> None:
    # Always bootstrap the shared install first (npm + browsers).
    d = shared_runner_dir(project_id)
    _ensure_auth_helper(project_id)
    env = _runner_env(project_id)
    pkg = d / "package.json"
    node_modules = d / "node_modules" / "@playwright" / "test"
    browser_marker = browsers_dir(project_id) / ".installed"
    need_npm = not (pkg.exists() and node_modules.exists())
    need_browser = not browser_marker.exists()
    if need_npm:
        pkg.write_text(json.dumps(_PACKAGE_JSON, indent=2), encoding="utf-8")
        if emit:
            await emit("step", {"stage": "bootstrap", "message": "Installing Playwright Test runner…"})
        code, log = await _run(
            ["npm", "install", "--no-audit", "--no-fund"], cwd=d, timeout=600.0, env=env
        )
        if code != 0:
            raise RuntimeError(f"npm install failed: {log[-1500:]}")
    if need_browser:
        if emit:
            await emit("step", {"stage": "bootstrap", "message": "Downloading Chromium for QE runner…"})
        code, log = await _run(
            ["npx", "playwright", "install", "--with-deps", "chromium"], cwd=d, timeout=600.0, env=env
        )
        if code != 0:
            # Containers without OS package access: fall back to browser binaries only.
            code2, log2 = await _run(
                ["npx", "playwright", "install", "chromium"], cwd=d, timeout=300.0, env=env
            )
            if code2 != 0:
                raise RuntimeError(f"playwright install failed: {(log + log2)[-1500:]}")
        browser_marker.write_text("ok\n", encoding="utf-8")

    # Per-run sandbox: link shared node_modules + write helpers/config cwd.
    if run_id:
        _link_shared_node_modules(project_id, run_id)
        _ensure_auth_helper(project_id, run_id=run_id)
        run_d = runner_dir(project_id, run_id=run_id)
        run_nm = run_d / "node_modules" / "@playwright" / "test"
        if not run_nm.exists():
            # Symlink failed — install into the run dir as a last resort.
            if emit:
                await emit("step", {"stage": "bootstrap", "message": "Installing runner deps for this run…"})
            (run_d / "package.json").write_text(json.dumps(_PACKAGE_JSON, indent=2), encoding="utf-8")
            code, log = await _run(
                ["npm", "install", "--no-audit", "--no-fund"], cwd=run_d, timeout=600.0, env=env
            )
            if code != 0:
                raise RuntimeError(f"npm install (run sandbox) failed: {log[-1500:]}")

    if emit:
        await emit("step", {"stage": "bootstrap", "message": "Playwright runner ready."})


def _place_specs(d: Path, specs: list[dict[str, Any]]) -> list[str]:
    specs_dir = d / "specs"
    if specs_dir.exists():
        shutil.rmtree(specs_dir)
    specs_dir.mkdir(parents=True, exist_ok=True)
    names: list[str] = []
    for s in specs:
        name = s.get("filename") or f"{s.get('title', 'spec')}.spec.ts"
        code = s.get("code")
        if code is None and s.get("path"):
            try:
                code = Path(s["path"]).read_text(encoding="utf-8", errors="replace")
            except OSError:
                code = None
        if not code:
            continue
        dest = specs_dir / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(code, encoding="utf-8")
        names.append(name)
    return names


def _walk_suite(suite: dict[str, Any], out: list[dict[str, Any]], prefix: str = "") -> None:
    title = str(suite.get("title") or "")
    full_prefix = f"{prefix} > {title}" if prefix else title
    for spec in suite.get("specs") or []:
        spec_title = str(spec.get("title") or "")
        status = "failed"
        duration = 0
        error_msg = ""
        for test in spec.get("tests") or []:
            results = test.get("results") or []
            if not results:
                continue
            last = results[-1]
            status = str(last.get("status") or status)
            duration += int(last.get("duration") or 0)
            if status != "passed":
                errs = last.get("errors") or []
                if errs:
                    error_msg = str(errs[0].get("message") or "")[:600]
        out.append(
            {
                "title": f"{full_prefix} > {spec_title}".strip(" >"),
                "file": spec.get("file") or suite.get("file"),
                "status": status,
                "duration_ms": duration,
                "error": error_msg,
            }
        )
    for child in suite.get("suites") or []:
        _walk_suite(child, out, full_prefix)


def _summarize_report(report: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    per_test: list[dict[str, Any]] = []
    for suite in report.get("suites") or []:
        _walk_suite(suite, per_test)
    passed = sum(1 for t in per_test if t["status"] == "passed")
    skipped = sum(1 for t in per_test if t["status"] == "skipped")
    failed = len(per_test) - passed - skipped
    summary = {"total": len(per_test), "passed": passed, "failed": failed, "skipped": skipped}
    return per_test, summary


async def _execute_placed(
    project_id: str,
    d: Path,
    *,
    timeout_s: int,
    login_username: str,
    login_password: str,
    only_files: list[str] | None = None,
    headed: bool = False,
) -> tuple[int, str, list[dict[str, Any]], dict[str, Any]]:
    results_json = d / "results.json"
    results_json.unlink(missing_ok=True)
    cmd = ["npx", "playwright", "test"]
    if headed:
        cmd.append("--headed")
    if only_files:
        cmd.extend(only_files)
    code, log = await _run(
        cmd,
        cwd=d,
        timeout=float(max(60, timeout_s)),
        env=_runner_env(
            project_id,
            login_username=login_username,
            login_password=login_password,
        ),
    )
    report: dict[str, Any] = {}
    if results_json.exists():
        try:
            report = json.loads(results_json.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            logger.exception("Failed to parse Playwright results.json")
    per_test, summary = _summarize_report(report)
    return code, log, per_test, summary


def _merge_healed_results(
    original: list[dict[str, Any]],
    retry: list[dict[str, Any]],
    *,
    healed_files: set[str],
) -> list[dict[str, Any]]:
    """Prefer retry outcomes for healed files; mark passes as self_healed."""
    by_key: dict[str, dict[str, Any]] = {}
    for t in original:
        fname = str(t.get("file") or "").replace("\\", "/").split("/")[-1]
        key = f"{fname}::{t.get('title')}"
        by_key[key] = dict(t)

    for t in retry:
        fname = str(t.get("file") or "").replace("\\", "/").split("/")[-1]
        if fname not in healed_files and not any(fname == h or h.endswith(fname) for h in healed_files):
            continue
        key = f"{fname}::{t.get('title')}"
        row = dict(t)
        if row.get("status") == "passed":
            row["self_healed"] = True
            prev = by_key.get(key) or {}
            row["heal_from_error"] = (prev.get("error") or "")[:300]
        by_key[key] = row

    return list(by_key.values())


async def run_specs(
    project_id: str,
    *,
    base_url: str,
    specs: list[dict[str, Any]],
    timeout_s: int = 900,
    login_username: str = "",
    login_password: str = "",
    run_id: str | None = None,
    emit: EmitFn | None = None,
    enable_heal: bool = True,
    max_heal_rounds: int = 1,
    headed: bool = False,
) -> dict[str, Any]:
    """Run the given specs (list of {filename|title, code|path}) with Playwright Test.

    When ``enable_heal`` is true and tests fail, rewrite brittle locators (heuristic + LLM)
    and re-run only the healed specs once (or ``max_heal_rounds`` times).

    ``headed=True`` shows a visible browser; default is headless.
    """
    from . import heal as heal_mod

    d = runner_dir(project_id, run_id=run_id)
    await ensure_bootstrapped(project_id, run_id=run_id, emit=emit)
    (d / "playwright.config.ts").write_text(
        _config_ts(base_url, timeout_s, headed=headed), encoding="utf-8"
    )
    names = _place_specs(d, specs)
    if not names:
        return {
            "status": "skipped",
            "results": [],
            "summary": {
                "total": 0,
                "passed": 0,
                "failed": 0,
                "skipped": 0,
                "self_healed": 0,
            },
        }

    if emit:
        auth_note = " (with login credentials)" if login_username and login_password else ""
        mode_note = "headed" if headed else "headless"
        await emit(
            "step",
            {
                "stage": "execute",
                "message": (
                    f"Running {len(names)} spec(s) against {base_url} "
                    f"({mode_note}){auth_note}"
                ),
            },
        )

    code, log, per_test, summary = await _execute_placed(
        project_id,
        d,
        timeout_s=timeout_s,
        login_username=login_username,
        login_password=login_password,
        headed=headed,
    )
    if emit:
        for t in per_test:
            await emit("step", {"stage": "execute", **t})

    heal_actions_all: list[str] = []
    self_healed = 0
    working_specs = list(specs)
    rounds = max(0, int(max_heal_rounds)) if enable_heal else 0

    for round_i in range(rounds):
        failed = [t for t in per_test if t.get("status") not in ("passed", "skipped")]
        if not failed:
            break
        if emit:
            await emit(
                "step",
                {
                    "stage": "heal",
                    "message": f"Self-heal round {round_i + 1}: repairing {len(failed)} failing spec(s)…",
                },
            )

        healed_specs: list[dict[str, Any]] = []
        healed_files: set[str] = set()
        for failure in failed:
            matched = heal_mod.match_spec_for_failure(working_specs, failure)
            if not matched:
                continue
            original_code = heal_mod.read_spec_code(matched)
            if not original_code:
                continue
            result = await heal_mod.heal_spec(
                original_code,
                error=str(failure.get("error") or ""),
                title=str(failure.get("title") or matched.get("title") or ""),
                base_url=base_url,
                use_llm=True,
            )
            if not result.get("healed"):
                continue
            fname = str(matched.get("filename") or Path(str(matched.get("path") or "")).name)
            if not fname:
                continue
            new_code = str(result["code"])
            # Persist healed source next to original generated path when available.
            src_path = matched.get("path")
            if src_path:
                try:
                    Path(src_path).write_text(new_code, encoding="utf-8")
                except OSError:
                    pass
            healed_entry = {
                **matched,
                "filename": fname,
                "code": new_code,
                "healed": True,
                "heal_actions": result.get("actions") or [],
            }
            healed_specs.append(healed_entry)
            healed_files.add(fname)
            heal_actions_all.extend(result.get("actions") or [])
            # Update working set so further rounds see healed code.
            for i, s in enumerate(working_specs):
                if s is matched or s.get("filename") == fname:
                    working_specs[i] = healed_entry
                    break

        if not healed_specs:
            if emit:
                await emit(
                    "step",
                    {"stage": "heal", "message": "No healable changes produced; keeping original failures."},
                )
            break

        _place_specs(d, working_specs)
        only = [f"specs/{s['filename']}" for s in healed_specs]
        if emit:
            await emit(
                "step",
                {
                    "stage": "heal",
                    "message": f"Re-running {len(only)} healed spec(s)…",
                    "files": [s["filename"] for s in healed_specs],
                    "actions": heal_actions_all[-12:],
                },
            )

        # Give heal retries a bit less wall time so a stuck heal cannot dominate the run.
        heal_timeout = max(60, min(timeout_s, max(120, timeout_s // 2)))
        code2, log2, retry_tests, _ = await _execute_placed(
            project_id,
            d,
            timeout_s=heal_timeout,
            login_username=login_username,
            login_password=login_password,
            only_files=only,
            headed=headed,
        )
        log = (log or "") + "\n--- heal retry ---\n" + (log2 or "")
        code = code2 if code2 in (0, 1) else code
        before_failed = sum(1 for t in per_test if t.get("status") not in ("passed", "skipped"))
        per_test = _merge_healed_results(per_test, retry_tests, healed_files=healed_files)
        after_failed = sum(1 for t in per_test if t.get("status") not in ("passed", "skipped"))
        newly = max(0, before_failed - after_failed)
        self_healed += newly
        if emit:
            for t in retry_tests:
                await emit("step", {"stage": "heal", **t, "heal_round": round_i + 1})
            await emit(
                "step",
                {
                    "stage": "heal",
                    "message": f"Heal round {round_i + 1} recovered {newly} test(s).",
                    "self_healed": self_healed,
                },
            )

    passed = sum(1 for t in per_test if t.get("status") == "passed")
    skipped = sum(1 for t in per_test if t.get("status") == "skipped")
    failed = len(per_test) - passed - skipped
    summary = {
        "total": len(per_test),
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "self_healed": self_healed,
        "heal_actions": heal_actions_all[:40],
    }

    return {
        "status": "completed" if code in (0, 1) else "error",
        "exit_code": code,
        "log_tail": log[-4000:],
        "results": per_test,
        "summary": summary,
        "html_report_dir": str(d / "html-report"),
        "trace_dir_hint": str(d / "test-results"),
        "self_healed": self_healed,
    }
