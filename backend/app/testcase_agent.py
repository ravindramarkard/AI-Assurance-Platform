"""Command Agent chat pipeline: generate test cases from a Jira issue, let the
user review them in chat, then either push them into TestRail (respective
project/suite) or run them live via the Agent Browser.

Three chat phrasings drive this (no dedicated UI — it's conversational):

  "generate test cases from PROJ-123"
      -> fetch the Jira issue, ask the LLM for a structured test-case list,
         store them against this session, print them for review.

  "push these test cases to testrail" / "insert into testrail"
      -> take the most recently generated list for this session, create a
         section (if needed) under the configured TestRail project/suite,
         and add each case.

  "run these test cases on the browser" / "run test case 2 on the browser"
      -> take the generated list (or one case by number) and start a real
         Agent Browser session per case, using the steps as the task.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from . import atlassian, db
from .project_integrations import merged_integration_settings, project_id_for_session
from .qe_agent import testrail as testrail_client

logger = logging.getLogger(__name__)

_EVENT_TYPE = "generated_test_cases"

_TICKET_KEY = re.compile(r"\b[A-Z][A-Z0-9]{1,9}-\d{1,6}\b")

_GENERATE = re.compile(
    r"\b(?:generate|create|write|draft)\b.{0,40}\btest\s*cases?\b.{0,60}"
    r"\b(?:from|for|based\s+on|against)\b.{0,10}([A-Z][A-Z0-9]{1,9}-\d{1,6})",
    re.IGNORECASE,
)

_PUSH_TO_TESTRAIL = re.compile(
    r"\b(?:push|insert|add|save|sync|upload)\b.{0,60}\btestrail\b"
    r"|\btestrail\b.{0,40}\b(?:push|insert|add|save)\b",
    re.IGNORECASE,
)

_RUN_ON_BROWSER = re.compile(
    r"\brun\b.{0,40}\btest\s*cases?\b.{0,30}\bbrowser\b"
    r"|\brun\b.{0,10}\btest\s*case\s*(\d+)\b.{0,30}\bbrowser\b",
    re.IGNORECASE,
)

_CASE_NUMBER = re.compile(r"\btest\s*case\s*(\d+)\b", re.IGNORECASE)


def testcase_agent_kind(text: str) -> str | None:
    t = (text or "").strip()
    if not t:
        return None
    if _GENERATE.search(t):
        return "generate"
    if _PUSH_TO_TESTRAIL.search(t):
        return "push_testrail"
    if _RUN_ON_BROWSER.search(t):
        return "run_browser"
    return None


def is_testcase_agent_chat(text: str) -> bool:
    return testcase_agent_kind(text) is not None


def _norm_auth_type(raw: object) -> str:
    v = str(raw or "password").strip().lower()
    return "pat" if v == "pat" else "password"


def _cfg(s: dict[str, Any]) -> dict[str, str]:
    dep = str(s.get("atlassian_deployment") or "server").strip().lower()
    if dep not in ("server", "cloud"):
        dep = "server"
    return {
        "atlassian_deployment": dep,
        "jira_auth_type": _norm_auth_type(s.get("jira_auth_type")),
        "jira_base_url": str(s.get("jira_base_url") or "").strip(),
        "jira_email": str(s.get("jira_email") or "").strip(),
        "jira_api_token": str(s.get("jira_api_token") or "").strip(),
        "testrail_base_url": str(s.get("testrail_base_url") or "").strip(),
        "testrail_email": str(s.get("testrail_email") or "").strip(),
        "testrail_api_key": str(s.get("testrail_api_key") or "").strip(),
        "testrail_project_id": str(s.get("testrail_project_id") or "").strip(),
        "testrail_suite_id": str(s.get("testrail_suite_id") or "").strip(),
    }


def _dep(s: dict[str, str]) -> Any:
    return "cloud" if s["atlassian_deployment"] == "cloud" else "server"


def _format_cases_for_chat(source_key: str, cases: list[dict[str, Any]]) -> str:
    lines = [f"Generated {len(cases)} test case(s) from **{source_key}** — review before pushing:\n"]
    for i, c in enumerate(cases, start=1):
        lines.append(f"**{i}. {c.get('title') or 'Untitled'}**")
        if c.get("preconditions"):
            lines.append(f"   Preconditions: {c['preconditions']}")
        for j, step in enumerate(c.get("steps") or [], start=1):
            lines.append(f"   {j}. {step.get('content') or ''} → _expected:_ {step.get('expected') or ''}")
        lines.append("")
    lines.append(
        'Say "push these test cases to testrail" to add them to TestRail, or '
        '"run these test cases on the browser" to execute them now (one per step list).'
    )
    return "\n".join(lines)


async def _generate(session_id: str, content: str) -> str:
    m = _GENERATE.search(content)
    if not m:
        return 'Say it like "generate test cases from PROJ-123".'
    key = m.group(1).upper()

    project_id = await project_id_for_session(session_id)
    s = _cfg(await merged_integration_settings(project_id))
    if not (s["jira_base_url"] and s["jira_api_token"]):
        return (
            "Jira isn't configured for this workspace yet. Open Project → Configuration → "
            "Integrations to add Jira credentials, then try again."
        )

    username = atlassian.resolve_auth_username(s)
    try:
        issue = await atlassian.get_jira_issue(
            base_url=s["jira_base_url"],
            username=username,
            token=s["jira_api_token"],
            issue_key=key,
            deployment=_dep(s),
        )
    except Exception as exc:
        logger.exception("testcase agent: jira fetch failed")
        return f"Could not fetch {key} from Jira: {exc}"
    if not issue:
        return f"Could not find {key} in Jira — check the key and your project access."

    from .api_test.ai import invoke_llm_json

    system = (
        "You are a QA engineer writing manual test cases from a Jira issue. "
        "Return ONLY a JSON array (no prose) of 3-6 test cases covering the happy path, "
        "key edge cases, and any acceptance criteria implied by the issue. Each item: "
        '{"title": str, "preconditions": str, "steps": [{"content": str, "expected": str}, ...]}. '
        "Steps must be concrete and testable."
    )
    user = (
        f"Issue {issue['key']} — {issue['summary']}\n"
        f"Status: {issue['status']}\n"
        f"Description: {issue.get('description') or '(none)'}\n"
        + (f"Recent comments: {' | '.join(issue.get('comments') or [])}\n" if issue.get("comments") else "")
    )
    data = await invoke_llm_json(system, user)
    cases = data if isinstance(data, list) else None
    if not cases:
        return f"The LLM didn't return usable test cases for {key}. Try again or rephrase."

    clean_cases: list[dict[str, Any]] = []
    for c in cases[:8]:
        if not isinstance(c, dict) or not c.get("title"):
            continue
        steps = [
            {"content": str(st.get("content") or ""), "expected": str(st.get("expected") or "")}
            for st in (c.get("steps") or [])
            if isinstance(st, dict) and (st.get("content") or st.get("expected"))
        ]
        clean_cases.append(
            {
                "title": str(c["title"])[:250],
                "preconditions": str(c.get("preconditions") or "")[:1000],
                "steps": steps,
            }
        )
    if not clean_cases:
        return f"The LLM didn't return usable test cases for {key}. Try again or rephrase."

    await db.add_event(
        session_id, _EVENT_TYPE, {"source_key": key, "source_url": issue["url"], "cases": clean_cases}
    )
    return _format_cases_for_chat(key, clean_cases)


async def _latest_generated(session_id: str) -> dict[str, Any] | None:
    events = await db.list_events(session_id, limit=500)
    for e in reversed(events):
        if e.get("type") == _EVENT_TYPE:
            payload = e.get("payload") or {}
            if isinstance(payload, dict) and payload.get("cases"):
                return payload
    return None


async def _push_to_testrail(session_id: str, content: str) -> str:
    gen = await _latest_generated(session_id)
    if not gen:
        return (
            'No generated test cases found for this session yet. Say "generate test cases from '
            'PROJ-123" first.'
        )

    project_id = await project_id_for_session(session_id)
    s = _cfg(await merged_integration_settings(project_id))
    if not (s["testrail_base_url"] and s["testrail_email"] and s["testrail_api_key"]):
        return (
            "TestRail isn't configured for this workspace yet. Open Project → Configuration → "
            "Integrations → TestRail to add credentials, then try again."
        )
    if not s["testrail_project_id"]:
        return "Pick a TestRail project in Project → Configuration → Integrations → TestRail, then try again."

    base, email, key, tr_project = (
        s["testrail_base_url"],
        s["testrail_email"],
        s["testrail_api_key"],
        s["testrail_project_id"],
    )
    suite_id = s["testrail_suite_id"]
    try:
        if not suite_id:
            suites = await testrail_client.get_suites(base, email, key, tr_project)
            if not suites:
                return "Couldn't find any TestRail suite for the configured project. Create one in TestRail first."
            suite_id = suites[0]["id"]

        source_key = gen.get("source_key") or "Command Agent"
        section_name = f"From {source_key} (Command Agent)"
        sections = await testrail_client.get_sections(base, email, key, tr_project, suite_id)
        section = next((sec for sec in sections if sec.get("name") == section_name), None)
        if section is None:
            section = await testrail_client.add_section(base, email, key, tr_project, suite_id, section_name)
        section_id = section["id"]

        created: list[dict[str, Any]] = []
        for c in gen["cases"]:
            result = await testrail_client.add_case(
                base,
                email,
                key,
                section_id,
                title=c["title"],
                steps=c.get("steps") or None,
                preconditions=c.get("preconditions") or "",
            )
            created.append(result)
    except Exception as exc:
        logger.exception("testcase agent: push to testrail failed")
        return f"Could not push test cases to TestRail: {exc}"

    lines = [f"Added {len(created)} case(s) to TestRail under section **{section_name}**:"]
    for c in created:
        lines.append(f"- [{c['title']}]({c['url']})")
    return "\n".join(lines)


async def _run_on_browser(session_id: str, content: str) -> str:
    gen = await _latest_generated(session_id)
    if not gen:
        return (
            'No generated test cases found for this session yet. Say "generate test cases from '
            'PROJ-123" first.'
        )
    cases = gen["cases"]
    m = _CASE_NUMBER.search(content)
    if m:
        idx = int(m.group(1)) - 1
        if idx < 0 or idx >= len(cases):
            return f"There's no test case {m.group(1)} — only {len(cases)} were generated."
        chosen = [cases[idx]]
    else:
        chosen = cases

    project_id = await project_id_for_session(session_id)

    from .queue import enqueue

    created: list[str] = []
    for c in chosen:
        steps_text = "\n".join(
            f"{i + 1}. {st.get('content') or ''} (expected: {st.get('expected') or ''})"
            for i, st in enumerate(c.get("steps") or [])
        )
        task_lines = [f"Test case: {c['title']}"]
        if c.get("preconditions"):
            task_lines.append(f"Preconditions: {c['preconditions']}")
        task_lines.append("Steps:")
        task_lines.append(steps_text or "(no steps provided)")
        task_lines.append(
            "Perform each step in order on the actual page, verify the expected result, and "
            "report PASS/FAIL per step plus an overall verdict at the end."
        )
        task = "\n".join(task_lines)

        new_session = await db.create_session(task, None, None, project_id=project_id)
        await enqueue(new_session["id"], task)
        created.append(new_session["id"])

    plural = "s" if len(created) != 1 else ""
    return (
        f"Started {len(created)} browser run{plural} for the test case{plural}: "
        + ", ".join(f"`{sid[:8]}`" for sid in created)
        + ". Open Agent Browser → History to watch them live."
    )


async def try_testcase_agent_from_chat(session_id: str, content: str) -> str | None:
    kind = testcase_agent_kind(content)
    if not kind:
        return None
    try:
        if kind == "generate":
            return await _generate(session_id, content)
        if kind == "push_testrail":
            return await _push_to_testrail(session_id, content)
        if kind == "run_browser":
            return await _run_on_browser(session_id, content)
    except Exception as exc:
        logger.exception("testcase agent failed: %s", kind)
        return f"Could not complete that ({kind.replace('_', ' ')}): {exc}"
    return None
