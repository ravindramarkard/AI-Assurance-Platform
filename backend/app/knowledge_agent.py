"""Knowledge Agent — answers natural-language questions in the Command Agent
chat by retrieving live context from Jira, Confluence, and TestRail (whichever
are configured for the workspace) and synthesizing a cited answer with the
platform's configured LLM.

Unlike ``integration_actions.py`` (structured actions: create/comment/search)
and ``console_intents.py`` (fixed console status commands), this module
handles open-ended questions, e.g.:

  "what's the status of PROJ-123 and any blockers?"
  "summarize the deployment runbook in Confluence"
  "how many test cases failed in the latest regression run?"
  "what does the on-call runbook say about DB failover?"

Flow: detect question -> pick source(s) by keyword -> fetch live
snippets -> hand them to the judge/answer LLM as grounding context ->
return a short, cited reply. No browser involved.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Literal

from . import atlassian, db
from .project_integrations import merged_integration_settings, project_id_for_session
from .qe_agent import testrail as testrail_client

logger = logging.getLogger(__name__)

Deployment = Literal["server", "cloud"]

_TICKET_KEY = re.compile(r"\b[A-Z][A-Z0-9]{1,9}-\d{1,6}\b")

_SOURCE_HINT = re.compile(
    r"\b(jira|confluence|test\s*rail|testrail|wiki|runbook|knowledge\s*base|"
    r"test\s*cases?|test\s*runs?|test\s*suites?|regression|ticket|tickets|issue|issues)\b",
    re.IGNORECASE,
)

_QUESTION_START = re.compile(
    r"^\s*(what|who|when|where|why|how|which|is|are|does|do|did|can|could|should|will|"
    r"summar(?:y|ize|ise)|explain|tell me|list|show me)\b",
    re.IGNORECASE,
)

_MAX_CONTEXT_BLOCKS = 12
_STOPWORDS = frozenset(
    "what who when where why how which is are does do did can could should will the a an "
    "and or of for to in on at with about this that these those it its status summarize "
    "summarise explain tell list show me my our your".split()
)


def is_knowledge_question(text: str) -> bool:
    """True for open-ended questions naming Jira/Confluence/TestRail (or a ticket key)."""
    t = (text or "").strip()
    if not t:
        return False
    has_source = bool(_SOURCE_HINT.search(t) or _TICKET_KEY.search(t))
    if not has_source:
        return False
    return t.rstrip().endswith("?") or bool(_QUESTION_START.match(t))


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
        "jira_project_key": str(s.get("jira_project_key") or "").strip(),
        "confluence_auth_type": _norm_auth_type(s.get("confluence_auth_type")),
        "confluence_base_url": str(
            s.get("confluence_base_url") or s.get("jira_base_url") or ""
        ).strip(),
        "confluence_email": str(s.get("confluence_email") or "").strip(),
        "confluence_api_token": str(s.get("confluence_api_token") or "").strip(),
        "confluence_space_key": str(s.get("confluence_space_key") or "").strip(),
        "testrail_base_url": str(s.get("testrail_base_url") or "").strip(),
        "testrail_email": str(s.get("testrail_email") or "").strip(),
        "testrail_api_key": str(s.get("testrail_api_key") or "").strip(),
        "testrail_project_id": str(s.get("testrail_project_id") or "").strip(),
    }


def _dep(s: dict[str, str]) -> Deployment:
    return "cloud" if s["atlassian_deployment"] == "cloud" else "server"


def _keywords(text: str, *, min_len: int = 4, limit: int = 8) -> list[str]:
    words = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z0-9]+", text) if len(w) >= min_len]
    out: list[str] = []
    seen: set[str] = set()
    for w in words:
        if w in _STOPWORDS or w in seen:
            continue
        seen.add(w)
        out.append(w)
        if len(out) >= limit:
            break
    return out


async def _fetch_jira_context(text: str, s: dict[str, str]) -> tuple[list[str], list[str]]:
    blocks: list[str] = []
    sources: list[str] = []
    if not (s["jira_base_url"] and s["jira_api_token"]):
        return blocks, sources
    username = atlassian.resolve_auth_username(s)
    dep = _dep(s)
    keys = _TICKET_KEY.findall(text)
    try:
        if keys:
            for k in keys[:3]:
                issue = await atlassian.get_jira_issue(
                    base_url=s["jira_base_url"],
                    username=username,
                    token=s["jira_api_token"],
                    issue_key=k,
                    deployment=dep,
                )
                if not issue:
                    continue
                bits = [f"status={issue['status']}", f"summary={issue['summary']}"]
                if issue.get("description"):
                    bits.append(f"description={issue['description']}")
                if issue.get("comments"):
                    bits.append("recent comments: " + " | ".join(issue["comments"]))
                blocks.append(f"[Jira {issue['key']}] " + "; ".join(bits))
                sources.append(issue["url"])
        else:
            jql_text = text.replace('"', "'").strip()[:120]
            jql = f'text ~ "{jql_text}"' if jql_text else "order by updated DESC"
            if s["jira_project_key"]:
                jql += f' AND project = {s["jira_project_key"]}'
            jql += " ORDER BY updated DESC"
            result = await atlassian.search_jira_issues(
                base_url=s["jira_base_url"],
                username=username,
                token=s["jira_api_token"],
                jql=jql,
                deployment=dep,
                max_results=5,
            )
            for issue in result.get("issues") or []:
                blocks.append(
                    f"[Jira {issue['key']}] status={issue['status']}; summary={issue['summary']}"
                )
                sources.append(issue["url"])
    except Exception:
        logger.exception("knowledge agent: jira retrieval failed")
    return blocks, sources


async def _fetch_confluence_context(text: str, s: dict[str, str]) -> tuple[list[str], list[str]]:
    blocks: list[str] = []
    sources: list[str] = []
    if not (s["confluence_base_url"] and s["confluence_api_token"]):
        return blocks, sources
    try:
        username = atlassian.resolve_confluence_auth_username(s)
        dep = _dep(s)
        pages = await atlassian.search_confluence_pages(
            base_url=s["confluence_base_url"],
            username=username,
            token=s["confluence_api_token"],
            query=text,
            space_key=s["confluence_space_key"] or None,
            deployment=dep,
            limit=3,
        )
        for p in pages:
            body = await atlassian.get_confluence_page_body(
                base_url=s["confluence_base_url"],
                username=username,
                token=s["confluence_api_token"],
                page_id=p["id"],
                deployment=dep,
            )
            blocks.append(f"[Confluence: {p['title']}] {body}")
            sources.append(p["url"])
    except Exception:
        logger.exception("knowledge agent: confluence retrieval failed")
    return blocks, sources


async def _fetch_testrail_context(text: str, s: dict[str, str]) -> tuple[list[str], list[str]]:
    blocks: list[str] = []
    sources: list[str] = []
    if not (s["testrail_base_url"] and s["testrail_email"] and s["testrail_api_key"]):
        return blocks, sources
    base, email, key, project_id = (
        s["testrail_base_url"],
        s["testrail_email"],
        s["testrail_api_key"],
        s["testrail_project_id"],
    )
    if not project_id:
        return blocks, sources
    try:
        runs = await testrail_client.get_runs(base, email, key, project_id, limit=5)
        for r in runs[:3]:
            blocks.append(
                f"[TestRail run: {r['name']}] passed={r['passed_count']} "
                f"failed={r['failed_count']} blocked={r['blocked_count']} "
                f"completed={r['is_completed']}"
            )
            sources.append(r["url"])

        kw = _keywords(text)
        if kw:
            cases = await testrail_client.get_cases(base, email, key, project_id, limit=250)
            matched = [c for c in cases if any(w in c["title"].lower() for w in kw)][:5]
            for c in matched:
                blocks.append(f"[TestRail case {c['id']}] {c['title']}")
                sources.append(c["url"])
    except Exception:
        logger.exception("knowledge agent: testrail retrieval failed")
    return blocks, sources


async def answer_knowledge_question(session_id: str, content: str) -> str:
    text = (content or "").strip()
    project_id = await project_id_for_session(session_id)
    s = _cfg(await merged_integration_settings(project_id))

    want_jira = bool(re.search(r"\bjira\b|\bticket|\bissue", text, re.IGNORECASE)) or bool(
        _TICKET_KEY.search(text)
    )
    want_confluence = bool(
        re.search(r"\bconfluence\b|\bwiki\b|\brunbook\b|\bpage\b|\bdoc(s|umentation)?\b", text, re.IGNORECASE)
    )
    want_testrail = bool(
        re.search(
            r"\btest\s*rail\b|\btestrail\b|\btest\s*cases?\b|\btest\s*runs?\b|"
            r"\btest\s*suites?\b|\bregression\b",
            text,
            re.IGNORECASE,
        )
    )
    if not (want_jira or want_confluence or want_testrail):
        # Ambiguous ask ("what's blocking the release?") — try everything configured.
        want_jira = want_confluence = want_testrail = True

    blocks: list[str] = []
    sources: list[str] = []
    if want_jira:
        b, u = await _fetch_jira_context(text, s)
        blocks += b
        sources += u
    if want_confluence:
        b, u = await _fetch_confluence_context(text, s)
        blocks += b
        sources += u
    if want_testrail:
        b, u = await _fetch_testrail_context(text, s)
        blocks += b
        sources += u

    if not blocks:
        configured = [
            name
            for name, ok in (
                ("Jira", bool(s["jira_base_url"])),
                ("Confluence", bool(s["confluence_base_url"])),
                ("TestRail", bool(s["testrail_base_url"])),
            )
            if ok
        ]
        if not configured:
            return (
                "Jira, Confluence, and TestRail aren't configured for this workspace yet, so I "
                "have nothing to search. Open Project → Configuration → Integrations to connect them."
            )
        return (
            f"I searched {', '.join(configured)} but couldn't find anything relevant to that "
            "question. Try mentioning a specific ticket key, page title, or test run name."
        )

    from .api_test.ai import invoke_llm_text

    context_text = "\n".join(f"- {b}" for b in blocks[:_MAX_CONTEXT_BLOCKS])
    system = (
        "You are a knowledge assistant answering a question using ONLY the CONTEXT below, "
        "which was retrieved live from the user's Jira, Confluence, and/or TestRail. "
        "Cite the bracketed source tag (e.g. [Jira PROJ-123], [Confluence: Title], "
        "[TestRail run: Name]) for every claim you make. If the context does not fully answer "
        "the question, say plainly what's missing instead of guessing. Be concise."
    )
    user = f"CONTEXT:\n{context_text}\n\nQUESTION: {text}"
    reply = await invoke_llm_text(system, user)
    if not reply:
        return "Found relevant context in Jira/Confluence/TestRail, but the answer LLM didn't respond. Please try again."
    if sources:
        unique_sources = list(dict.fromkeys(sources))[:6]
        reply += "\n\nSources: " + " · ".join(unique_sources)
    return reply


async def try_knowledge_agent_from_chat(session_id: str, content: str) -> str | None:
    """If content looks like a Jira/Confluence/TestRail question, answer it; else None."""
    if not is_knowledge_question(content):
        return None
    try:
        reply = await answer_knowledge_question(session_id, content)
    except Exception as exc:
        logger.exception("knowledge agent failed")
        return f"Could not answer that from Jira/Confluence/TestRail: {exc}"
    if reply and session_id:
        try:
            await db.add_event(session_id, "integration", {"service": "knowledge_agent", "question": content})
        except Exception:
            pass
    return reply
