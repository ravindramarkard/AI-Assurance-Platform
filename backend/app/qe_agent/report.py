"""Evidence report builder for QE Agent runs — summary.json + HTML index, MR/PR comment text."""

from __future__ import annotations

import html
import json
import logging
import shutil
from pathlib import Path
from typing import Any

from .. import blob_store, db
from ..config import settings

logger = logging.getLogger(__name__)


def report_root(project_id: str, run_id: str) -> Path:
    d = Path(settings.data_dir) / "qe_run_reports" / project_id / run_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def _row(label: str, value: str) -> str:
    return f"<tr><th>{html.escape(label)}</th><td>{value}</td></tr>"


def _test_row(t: dict[str, Any]) -> str:
    status = str(t.get("status") or "unknown")
    color = {"passed": "#16a34a", "failed": "#dc2626", "skipped": "#64748b"}.get(status, "#64748b")
    origin = str(t.get("origin") or "")
    if t.get("self_healed"):
        origin = f"{origin + ' · ' if origin else ''}self-healed"
    err = html.escape(str(t.get("error") or t.get("heal_from_error") or ""))[:400]
    status_label = status + (" (healed)" if t.get("self_healed") else "")
    return (
        "<tr>"
        f"<td>{html.escape(str(t.get('title') or ''))}</td>"
        f"<td>{html.escape(origin)}</td>"
        f'<td style="color:{color};font-weight:600">{html.escape(status_label)}</td>'
        f"<td>{int(t.get('duration_ms') or 0)} ms</td>"
        f'<td style="font-family:monospace;font-size:11px">{err}</td>'
        "</tr>"
    )


def build_report_html(
    *,
    project_name: str,
    mr: dict[str, Any],
    analysis: dict[str, Any],
    coverage: dict[str, Any],
    run_result: dict[str, Any],
    run_id: str,
) -> str:
    summary = run_result.get("summary") or {}
    tests = run_result.get("results") or []
    reused_n = len(coverage.get("reused") or [])
    generated_n = len(coverage.get("to_generate") or [])
    total = int(summary.get("total") or 0)
    failed = int(summary.get("failed") or 0)
    verdict = "NO TESTS RAN" if total == 0 else ("PASS" if failed == 0 else "FAIL")
    verdict_color = {"PASS": "#16a34a", "FAIL": "#dc2626"}.get(verdict, "#b45309")
    rows = "\n".join(_test_row(t) for t in tests) or '<tr><td colspan="5">No tests executed</td></tr>'
    scenarios_html = (
        "".join(
            f"<li><b>{html.escape(str(s.get('title', '')))}</b> — "
            f"{html.escape(str(s.get('feature', '')))} "
            f"<i>({html.escape(str(s.get('priority', 'medium')))})</i></li>"
            for s in analysis.get("scenarios") or []
        )
        or "<li>None proposed</li>"
    )
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><title>QE Agent report — {html.escape(project_name)}</title>
<style>
body{{font-family:-apple-system,Segoe UI,Roboto,sans-serif;background:#0b0f14;color:#e2e8f0;margin:0;padding:24px}}
h1,h2{{color:#f1f5f9}}
table{{width:100%;border-collapse:collapse;margin:12px 0}}
th,td{{border:1px solid #1f2937;padding:8px 10px;text-align:left;font-size:13px}}
th{{background:#111827;color:#93c5fd;width:170px}}
.card{{background:#111827;border:1px solid #1f2937;border-radius:10px;padding:16px;margin-bottom:16px}}
.badge{{display:inline-block;padding:4px 10px;border-radius:999px;font-weight:700;color:#0b0f14;background:{verdict_color}}}
.kpis{{display:flex;gap:16px;flex-wrap:wrap}}
.kpi{{background:#0f172a;border:1px solid #1f2937;border-radius:8px;padding:10px 16px;min-width:120px}}
.kpi b{{display:block;font-size:22px}}
a{{color:#60a5fa}}
</style></head>
<body>
<h1>QE Agent — Evidence Report <span class="badge">{verdict}</span></h1>
<div class="card">
<table>
{_row("Project", html.escape(project_name))}
{_row("Merge/Pull Request", f'<a href="{html.escape(str(mr.get("web_url", "")))}">{html.escape(str(mr.get("title", "")))}</a> (#{html.escape(str(mr.get("iid", "")))})')}
{_row("Branches", f'{html.escape(str(mr.get("source_branch", "")))} \u2192 {html.escape(str(mr.get("target_branch", "")))}')}
{_row("Run", run_id)}
{_row("Risk", html.escape(str(analysis.get("risk", "")).upper()))}
</table>
</div>
<div class="card">
<h2>Summary</h2>
<div class="kpis">
<div class="kpi"><b>{summary.get("total", 0)}</b>Total</div>
<div class="kpi"><b>{summary.get("passed", 0)}</b>Passed</div>
<div class="kpi"><b>{summary.get("failed", 0)}</b>Failed</div>
<div class="kpi"><b>{summary.get("self_healed", 0)}</b>Self-healed</div>
<div class="kpi"><b>{reused_n}</b>Reused tests</div>
<div class="kpi"><b>{generated_n}</b>Generated tests</div>
</div>
<p>{html.escape(str(analysis.get("summary") or ""))}</p>
</div>
<div class="card">
<h2>Affected features</h2>
<p>{", ".join(html.escape(str(f)) for f in analysis.get("features") or []) or "\u2014"}</p>
<h2>Proposed scenarios</h2>
<ul>{scenarios_html}</ul>
</div>
<div class="card">
<h2>Test results</h2>
<table>
<tr><th>Test</th><th>Origin</th><th>Status</th><th>Duration</th><th>Error</th></tr>
{rows}
</table>
</div>
</body></html>"""


async def build_and_store_report(
    *,
    project_id: str,
    run_id: str,
    project_name: str,
    mr: dict[str, Any],
    analysis: dict[str, Any],
    coverage: dict[str, Any],
    run_result: dict[str, Any],
) -> dict[str, Any]:
    root = report_root(project_id, run_id)
    html_doc = build_report_html(
        project_name=project_name,
        mr=mr,
        analysis=analysis,
        coverage=coverage,
        run_result=run_result,
        run_id=run_id,
    )
    (root / "index.html").write_text(html_doc, encoding="utf-8")
    report_payload = {
        "analysis": analysis,
        "coverage": {"reused": coverage.get("reused"), "generated": coverage.get("to_generate")},
        "run_result": {k: v for k, v in run_result.items() if k != "log_tail"},
    }
    (root / "summary.json").write_text(
        json.dumps(report_payload, indent=2, default=str), encoding="utf-8"
    )

    html_report_dir = run_result.get("html_report_dir")
    if html_report_dir and Path(html_report_dir).exists():
        dest = root / "playwright-report"
        shutil.rmtree(dest, ignore_errors=True)
        try:
            shutil.copytree(html_report_dir, dest, dirs_exist_ok=True)
        except OSError:
            logger.exception("Failed to copy Playwright HTML report for run %s", run_id)

    n = await blob_store.sync_tree_to_qe_run(project_id, run_id, root)
    logger.info("QE run %s: synced %d report files to blob store", run_id, n)
    return {"report_dir": str(root), "report_html_path": "index.html", "files_synced": n}


async def get_run_report(run_id: str) -> dict[str, Any]:
    run = await db.get_qe_run(run_id)
    if not run:
        raise ValueError("Run not found")
    summary = run.get("summary") or {}
    return {
        "run_id": run_id,
        "status": run.get("status"),
        "stage": run.get("stage"),
        "summary": summary,
        "report_html_path": summary.get("report_html_path") or "index.html",
    }


def build_comment_markdown(
    *,
    analysis: dict[str, Any],
    coverage: dict[str, Any],
    run_result: dict[str, Any],
    report_url: str,
) -> str:
    summary = run_result.get("summary") or {}
    lines = [
        "### QE Agent regression report",
        "",
        f"- **Risk:** {str(analysis.get('risk', '')).upper()}",
        f"- **Affected features:** {', '.join(analysis.get('features') or []) or '\u2014'}",
        f"- **Tests:** {summary.get('total', 0)} total \u00b7 {summary.get('passed', 0)} passed \u00b7 "
        f"{summary.get('failed', 0)} failed"
        + (
            f" \u00b7 {summary.get('self_healed', 0)} self-healed"
            if int(summary.get("self_healed") or 0) > 0
            else ""
        ),
        f"- **Reused:** {len(coverage.get('reused') or [])} \u00b7 "
        f"**Generated:** {len(coverage.get('to_generate') or [])}",
    ]
    if report_url:
        lines += ["", f"[Full evidence report]({report_url})"]
    return "\n".join(lines)
