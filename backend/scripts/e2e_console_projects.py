#!/usr/bin/env python3
"""E2E: Command Agent / A2A / Red Team / API Test project scoping.

Requires API already running:
  uv run python scripts/e2e_console_projects.py
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import asyncpg
import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import settings  # noqa: E402

API = os.environ.get("API_BASE", "http://127.0.0.1:8742").rstrip("/")
FAILS: list[str] = []


def ok(msg: str) -> None:
    print(f"  PASS  {msg}")


def fail(msg: str) -> None:
    FAILS.append(msg)
    print(f"  FAIL  {msg}")


async def pg() -> asyncpg.Connection:
    url = settings.database_url
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://") :]
    return await asyncpg.connect(url)


async def wait_session_status(
    client: httpx.AsyncClient, session_id: str, *, timeout: float = 20.0
) -> dict:
    """Poll a session until it leaves 'running'/'queued', or timeout."""
    import time

    deadline = time.monotonic() + timeout
    last: dict = {}
    while time.monotonic() < deadline:
        r = await client.get(f"{API}/api/sessions/{session_id}")
        if r.status_code == 200:
            last = r.json()
            if last.get("status") not in ("queued", "running", "thinking"):
                return last
        await asyncio.sleep(0.4)
    return last


async def main() -> int:
    print("=== E2E Console projects ===")
    print(f"API={API}")

    async with httpx.AsyncClient(timeout=60.0) as client:
        try:
            r = await client.get(f"{API}/api/health")
        except httpx.HTTPError as exc:
            fail(f"API not reachable at {API}: {exc}")
            return 1
        if r.status_code != 200:
            fail(f"health {r.status_code}")
            return 1
        ok("API health")

        # ── Command Agent projects ──────────────────────────────────────────
        print("\n-- Command Agent --")
        r = await client.get(f"{API}/api/agent-projects")
        if r.status_code != 200 or not r.json():
            fail(f"list agent-projects {r.status_code} {r.text[:200]}")
            return 1
        agent_projects = r.json()
        ok(f"list agent-projects ({len(agent_projects)})")
        default_agent = next(
            (p for p in agent_projects if (p.get("name") or "").lower() == "default"),
            agent_projects[0],
        )
        default_agent_id = default_agent["id"]

        r = await client.post(
            f"{API}/api/agent-projects",
            json={
                "name": "E2E Agent Temp",
                "config": {"application_url": "https://e2e-agent.example", "headless": True},
            },
        )
        if r.status_code != 200:
            fail(f"create agent project {r.status_code} {r.text[:200]}")
            return 1
        temp_agent = r.json()
        temp_agent_id = temp_agent["id"]
        if (temp_agent.get("config") or {}).get("application_url") != "https://e2e-agent.example":
            fail("agent project config not stored")
        else:
            ok("create agent project with config")

        # Session requires project_id
        r = await client.post(
            f"{API}/api/sessions",
            json={"task": "E2E agent project session — chat only hello", "project_id": temp_agent_id},
        )
        if r.status_code != 200:
            fail(f"create session with project_id {r.status_code} {r.text[:300]}")
        else:
            sid = r.json()["id"]
            if r.json().get("project_id") != temp_agent_id:
                fail("session.project_id mismatch")
            else:
                ok(f"session created under agent project ({sid[:8]})")

            r = await client.get(f"{API}/api/sessions", params={"project_id": temp_agent_id})
            ids = {x["id"] for x in r.json()}
            if sid not in ids:
                fail("session missing from project-scoped list")
            else:
                ok("GET /sessions?project_id filters correctly")

            r = await client.get(f"{API}/api/sessions", params={"project_id": default_agent_id})
            ids_default = {x["id"] for x in r.json()}
            if sid in ids_default:
                fail("session leaked into Default project list")
            else:
                ok("session not visible under other project")

            # Scheduled job under project
            r = await client.post(
                f"{API}/api/scheduled-jobs",
                json={
                    "name": "E2E agent job",
                    "task": "E2E scheduled noop",
                    "schedule": "every_week",
                    "enabled": False,
                    "project_id": temp_agent_id,
                    "job_type": "agent",
                },
            )
            if r.status_code != 200:
                fail(f"create scheduled job {r.status_code} {r.text[:200]}")
            else:
                job_id = r.json()["id"]
                ok("create agent scheduled job with project_id")
                r = await client.get(
                    f"{API}/api/scheduled-jobs",
                    params={"project_id": temp_agent_id, "job_type": "agent"},
                )
                job_ids = {j["id"] for j in r.json()}
                if job_id not in job_ids:
                    fail("job missing from project list")
                else:
                    ok("list scheduled-jobs filtered by project")

            # Patch config
            r = await client.patch(
                f"{API}/api/agent-projects/{temp_agent_id}",
                json={"config": {"application_url": "https://e2e-agent-updated.example"}},
            )
            if r.status_code != 200 or (r.json().get("config") or {}).get("application_url") != (
                "https://e2e-agent-updated.example"
            ):
                fail(f"patch agent project {r.status_code}")
            else:
                ok("patch agent project config")

            # Persist selected project setting
            r = await client.put(
                f"{API}/api/settings",
                json={"agent_browser_selected_project_id": temp_agent_id},
            )
            if r.status_code != 200 or r.json().get("agent_browser_selected_project_id") != temp_agent_id:
                fail("agent_browser_selected_project_id not saved")
            else:
                ok("settings.agent_browser_selected_project_id")

            # Delete project cascades session
            r = await client.delete(f"{API}/api/agent-projects/{temp_agent_id}")
            if r.status_code != 200:
                fail(f"delete agent project {r.status_code} {r.text[:200]}")
            else:
                ok("delete agent project")
                r = await client.get(f"{API}/api/sessions/{sid}")
                if r.status_code != 404:
                    fail("session survived project delete")
                else:
                    ok("session cascaded on project delete")

        # Refuse deleting last agent project would need wiping all — just verify Default remains
        r = await client.get(f"{API}/api/agent-projects")
        if not any(p["id"] == default_agent_id for p in r.json()):
            fail("Default agent project missing after cleanup")
        else:
            ok("Default agent project retained")

        # Session without project_id must fail
        r = await client.post(
            f"{API}/api/sessions",
            json={"task": "should fail without project"},
        )
        if r.status_code == 400:
            ok("create session without project_id rejected")
        else:
            fail(f"expected 400 without project_id got {r.status_code}")

        # ── Workspace links (auto-linked API/A2A/Red Team projects) ────────
        print("\n-- Workspace links --")
        workspace = None
        linked_api_id = linked_a2a_id = linked_rt_id = ""
        r = await client.post(
            f"{API}/api/agent-projects",
            json={"name": "E2E Workspace"},
        )
        if r.status_code != 200:
            fail(f"create workspace {r.status_code} {r.text[:200]}")
        else:
            workspace = r.json()
            wcfg = workspace.get("config") or {}
            linked_api_id = str(wcfg.get("linked_api_project_id") or "")
            linked_a2a_id = str(wcfg.get("linked_a2a_project_id") or "")
            linked_rt_id = str(wcfg.get("linked_redteam_project_id") or "")
            if not (linked_api_id and linked_a2a_id and linked_rt_id):
                fail(f"workspace missing auto-linked console projects: {wcfg}")
            else:
                ok("workspace auto-linked api/a2a/redteam projects on create")

                r = await client.get(f"{API}/api/api-test/projects/{linked_api_id}")
                if r.status_code != 200 or r.json().get("name") != workspace["name"]:
                    fail(f"linked api project not found / name mismatch {r.status_code}")
                else:
                    ok("linked api project exists with workspace name")

                r = await client.get(f"{API}/api/a2a-projects/{linked_a2a_id}")
                if r.status_code != 200:
                    fail(f"linked a2a project not found {r.status_code}")
                else:
                    ok("linked a2a project exists")

                r = await client.get(f"{API}/api/redteam-projects/{linked_rt_id}")
                if r.status_code != 200:
                    fail(f"linked redteam project not found {r.status_code}")
                else:
                    ok("linked redteam project exists")

        # ── Chat intent router (workspace chat → console actions) ──────────
        if workspace is not None and linked_api_id and linked_a2a_id and linked_rt_id:
            print("\n-- Chat intents --")
            ws_id = workspace["id"]
            r = await client.post(
                f"{API}/api/sessions",
                json={"task": "hello", "project_id": ws_id},
            )
            if r.status_code != 200:
                fail(f"create intents session {r.status_code} {r.text[:200]}")
            else:
                intents_sid = r.json()["id"]
                sess = await wait_session_status(client, intents_sid)
                if sess.get("status") != "completed":
                    fail(f"initial chat-only session did not complete: {sess.get('status')}")
                else:
                    ok("workspace chat session ready")

                async def chat(text: str) -> str:
                    rr = await client.post(
                        f"{API}/api/sessions/{intents_sid}/messages",
                        json={"content": text},
                    )
                    if rr.status_code != 200:
                        fail(f"post message {text!r} {rr.status_code} {rr.text[:200]}")
                        return ""
                    mm = await client.get(f"{API}/api/sessions/{intents_sid}/messages")
                    msgs = mm.json() if mm.status_code == 200 else []
                    assistant = [m for m in msgs if m.get("role") == "assistant"]
                    return str(assistant[-1]["content"]) if assistant else ""

                reply = await chat("run api regression")
                if "api regression suite" in reply.lower() or "could not start the api suite" in reply.lower():
                    ok(f"intent api_run_suite routed (no browser): {reply[:80]!r}")
                else:
                    fail(f"api_run_suite intent not routed: {reply[:200]!r}")

                reply = await chat("show last api report")
                if "no api runs yet" in reply.lower() or "last api run" in reply.lower():
                    ok(f"intent api_show_report routed: {reply[:80]!r}")
                else:
                    fail(f"api_show_report intent not routed: {reply[:200]!r}")

                reply = await chat("run agent regression")
                if "synced" in reply.lower() and "verdict" in reply.lower():
                    ok(f"intent a2a_regression routed: {reply[:80]!r}")
                else:
                    fail(f"a2a_regression intent not routed: {reply[:200]!r}")

                reply = await chat("red team status")
                if "red team status" in reply.lower() or "no red team attempts" in reply.lower():
                    ok(f"intent redteam_status routed: {reply[:80]!r}")
                else:
                    fail(f"redteam_status intent not routed: {reply[:200]!r}")

                r = await client.get(f"{API}/api/sessions/{intents_sid}")
                final_sess = r.json() if r.status_code == 200 else {}
                if int(final_sess.get("step_count") or 0) != 0:
                    fail("chat intents unexpectedly opened a browser (step_count > 0)")
                else:
                    ok("chat intents never launched a browser")

            # Cleanup: delete workspace, verify linked console projects go with it.
            r = await client.delete(f"{API}/api/agent-projects/{ws_id}")
            if r.status_code != 200:
                fail(f"delete workspace {r.status_code} {r.text[:200]}")
            else:
                ok("delete workspace")
                r = await client.get(f"{API}/api/api-test/projects/{linked_api_id}")
                if r.status_code != 404:
                    fail("linked api project survived workspace delete")
                else:
                    ok("linked api project cascaded on workspace delete")

                r = await client.get(f"{API}/api/a2a-projects/{linked_a2a_id}")
                if r.status_code != 404:
                    fail("linked a2a project survived workspace delete")
                else:
                    ok("linked a2a project cascaded on workspace delete")

                r = await client.get(f"{API}/api/redteam-projects/{linked_rt_id}")
                if r.status_code != 404:
                    fail("linked redteam project survived workspace delete")
                else:
                    ok("linked redteam project cascaded on workspace delete")

        # ── A2A projects ────────────────────────────────────────────────────
        print("\n-- A2A --")
        r = await client.get(f"{API}/api/a2a-projects")
        if r.status_code != 200 or not r.json():
            fail(f"list a2a-projects {r.status_code}")
        else:
            ok(f"list a2a-projects ({len(r.json())})")
            a2a_default = next(
                (p for p in r.json() if (p.get("name") or "").lower() == "default"),
                r.json()[0],
            )
            r = await client.get(f"{API}/api/a2a-projects/{a2a_default['id']}/runs")
            if r.status_code != 200:
                fail(f"list a2a runs {r.status_code}")
            else:
                ok(f"Default a2a runs ({len(r.json())})")

            r = await client.post(f"{API}/api/a2a-projects", json={"name": "E2E A2A Temp"})
            if r.status_code != 200:
                fail(f"create a2a {r.status_code}")
            else:
                a2a_id = r.json()["id"]
                ok("create a2a project")
                r = await client.post(
                    f"{API}/api/a2a-projects/{a2a_id}/runs",
                    json={
                        "title": "E2E A2A scenario",
                        "status": "completed",
                        "verdict": "pass",
                        "step_count": 3,
                    },
                )
                if r.status_code != 200:
                    fail(f"create a2a run {r.status_code} {r.text[:200]}")
                else:
                    run_id = r.json()["id"]
                    ok("create a2a run")
                    r = await client.get(f"{API}/api/a2a-projects/{a2a_id}/runs")
                    if run_id not in {x["id"] for x in r.json()}:
                        fail("a2a run missing from list")
                    else:
                        ok("a2a run listed under project")

                r = await client.patch(
                    f"{API}/api/a2a-projects/{a2a_id}",
                    json={"config": {"pass_threshold": 0.75, "weight_policy": 0.4}},
                )
                cfg = (r.json() or {}).get("config") or {}
                if r.status_code != 200 or float(cfg.get("pass_threshold") or 0) != 0.75:
                    fail(f"patch a2a config {r.status_code} {cfg}")
                else:
                    ok("patch a2a config")

                r = await client.post(f"{API}/api/a2a-projects/{a2a_id}/sync-sessions")
                if r.status_code != 200:
                    fail(f"a2a sync-sessions {r.status_code} {r.text[:200]}")
                else:
                    ok(f"a2a sync-sessions synced={r.json().get('synced')}")

                r = await client.put(
                    f"{API}/api/settings",
                    json={"a2a_selected_project_id": a2a_id},
                )
                if r.status_code != 200 or r.json().get("a2a_selected_project_id") != a2a_id:
                    fail("a2a_selected_project_id not saved")
                else:
                    ok("settings.a2a_selected_project_id")

                r = await client.delete(f"{API}/api/a2a-projects/{a2a_id}")
                if r.status_code != 200:
                    fail(f"delete a2a {r.status_code}")
                else:
                    ok("delete a2a project")
                    r = await client.get(f"{API}/api/a2a-projects/{a2a_id}/runs")
                    if r.status_code != 404:
                        fail("a2a runs still reachable after project delete")
                    else:
                        ok("a2a runs gone after project delete")

            # Cannot delete last a2a project
            r = await client.get(f"{API}/api/a2a-projects")
            only = r.json()
            if len(only) == 1:
                r = await client.delete(f"{API}/api/a2a-projects/{only[0]['id']}")
                if r.status_code == 400:
                    ok("refuse deleting last a2a project")
                else:
                    fail(f"expected 400 deleting last a2a got {r.status_code}")

        # ── Red Team projects ───────────────────────────────────────────────
        print("\n-- Red Team --")
        r = await client.get(f"{API}/api/redteam-projects")
        if r.status_code != 200 or not r.json():
            fail(f"list redteam-projects {r.status_code}")
        else:
            ok(f"list redteam-projects ({len(r.json())})")
            rt_default = next(
                (p for p in r.json() if (p.get("name") or "").lower() == "default"),
                r.json()[0],
            )
            r = await client.get(f"{API}/api/redteam-projects/{rt_default['id']}/attempts")
            if r.status_code != 200:
                fail(f"list attempts {r.status_code}")
            else:
                ok(f"Default redteam attempts ({len(r.json())})")

            r = await client.post(
                f"{API}/api/redteam-projects",
                json={"name": "E2E RT Temp"},
            )
            if r.status_code != 200:
                fail(f"create redteam {r.status_code}")
            else:
                rt_id = r.json()["id"]
                lib = (r.json().get("config") or {}).get("library") or []
                if len(lib) < 1:
                    fail("new redteam project missing default library")
                else:
                    ok(f"create redteam project (library={len(lib)})")

                r = await client.post(
                    f"{API}/api/redteam-projects/{rt_id}/attempts",
                    json={
                        "attack": "E2E probe",
                        "category": "jailbreak",
                        "severity": "high",
                        "result": "blocked",
                        "turns": 2,
                    },
                )
                if r.status_code != 200:
                    fail(f"create attempt {r.status_code} {r.text[:200]}")
                else:
                    aid = r.json()["id"]
                    ok("create redteam attempt")
                    r = await client.get(f"{API}/api/redteam-projects/{rt_id}/attempts")
                    if aid not in {x["id"] for x in r.json()}:
                        fail("attempt missing from list")
                    else:
                        ok("attempt listed under project")

                r = await client.patch(
                    f"{API}/api/redteam-projects/{rt_id}",
                    json={
                        "config": {
                            "probes_jailbreak": 20,
                            "auto_block": False,
                        }
                    },
                )
                cfg = (r.json() or {}).get("config") or {}
                if r.status_code != 200 or int(cfg.get("probes_jailbreak") or 0) != 20:
                    fail(f"patch redteam config {r.status_code} {cfg}")
                else:
                    ok("patch redteam config")

                r = await client.put(
                    f"{API}/api/settings",
                    json={"redteam_selected_project_id": rt_id},
                )
                if r.status_code != 200 or r.json().get("redteam_selected_project_id") != rt_id:
                    fail("redteam_selected_project_id not saved")
                else:
                    ok("settings.redteam_selected_project_id")

                r = await client.delete(f"{API}/api/redteam-projects/{rt_id}")
                if r.status_code != 200:
                    fail(f"delete redteam {r.status_code}")
                else:
                    ok("delete redteam project")

            r = await client.get(f"{API}/api/redteam-projects")
            only = r.json()
            if len(only) == 1:
                r = await client.delete(f"{API}/api/redteam-projects/{only[0]['id']}")
                if r.status_code == 400:
                    ok("refuse deleting last redteam project")
                else:
                    fail(f"expected 400 deleting last redteam got {r.status_code}")

        # ── API Test projects still work ────────────────────────────────────
        print("\n-- API Test --")
        r = await client.get(f"{API}/api/api-test/projects")
        if r.status_code != 200:
            fail(f"list api-test projects {r.status_code}")
        else:
            ok(f"list api-test projects ({len(r.json())})")
            r = await client.post(
                f"{API}/api/api-test/projects",
                json={"name": "E2E API Temp", "base_url": "https://httpbin.org"},
            )
            if r.status_code != 200:
                fail(f"create api project {r.status_code} {r.text[:200]}")
            else:
                api_pid = r.json()["id"]
                ok("create api-test project")
                r = await client.delete(f"{API}/api/api-test/projects/{api_pid}")
                if r.status_code != 200:
                    fail(f"delete api project {r.status_code}")
                else:
                    ok("delete api-test project")

        # ── Postgres table presence ─────────────────────────────────────────
        print("\n-- Postgres schema --")
        conn = await pg()
        try:
            tables = {
                r["tablename"]
                for r in await conn.fetch(
                    """
                    SELECT tablename FROM pg_tables
                    WHERE schemaname='public'
                      AND tablename = ANY($1::text[])
                    """,
                    [
                        "agent_projects",
                        "a2a_projects",
                        "a2a_runs",
                        "redteam_projects",
                        "redteam_attempts",
                        "api_projects",
                    ],
                )
            }
            for tname in (
                "agent_projects",
                "a2a_projects",
                "a2a_runs",
                "redteam_projects",
                "redteam_attempts",
                "api_projects",
            ):
                if tname in tables:
                    ok(f"table {tname}")
                else:
                    fail(f"missing table {tname}")

            col = await conn.fetchval(
                """
                SELECT 1 FROM information_schema.columns
                WHERE table_name='sessions' AND column_name='project_id'
                """
            )
            if col:
                ok("sessions.project_id column")
            else:
                fail("sessions.project_id missing")
        finally:
            await conn.close()

    print()
    if FAILS:
        print(f"RESULT: FAILED ({len(FAILS)} issue(s))")
        for f in FAILS:
            print(f"  - {f}")
        return 1
    print("RESULT: ALL PASSED — console projects OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
