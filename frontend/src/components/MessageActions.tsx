import { useEffect, useMemo, useState } from 'react'
import { api, type Event } from '../api'
import {
  buildExportPreview,
  copyText,
  downloadExcel,
  embedStepScreenshots,
  eventsToReportSteps,
  extractMentionedFiles,
  type ExportPreview,
  type ReportMeta,
} from '../messageExport'

type Props = {
  content: string
  title?: string
  /** User prompt that produced this assistant reply */
  prompt?: string
  sessionId?: string | null
  /** Session events — used to include step screenshots in HTML/PDF */
  events?: Event[]
  onOpenFile?: (path: string) => void
  /** Show HTML/PDF in the right-panel preview (download from there). */
  onPreviewExport: (preview: ExportPreview) => void
}

// Only offer the HTML/PDF/Excel "report" actions when a browser actually ran
// in this session, or the user explicitly asked for a report/export — not on
// every plain chat / console-intent reply (e.g. "red team status").
const REPORT_REQUEST_RE =
  /\b(report|export|download|excel|pdf|test\s*cases?|documentation)\b|\bhtml\b/i

function promptRequestsReport(prompt?: string): boolean {
  return !!prompt && REPORT_REQUEST_RE.test(prompt)
}

// Mirrors backend/app/console_intents.py's console_intent_kind() patterns.
// These prompts are routed to the linked API Test / A2A / Red Team console and
// answered with a short text status (no browser run, nothing to export) —
// e.g. "show last API report" contains the word "report" but there's no
// browser-generated report to preview here, just a one-line status/error.
const _CONSOLE_INTENT_RE =
  /\b(?:run|call|hit|test|execute)\s+(?:this\s+|the\s+)?(?:endpoint\s*:?\s*)?(?:GET|POST|PUT|PATCH|DELETE|OPTIONS|HEAD)\s+\/\S*/i
const _CONSOLE_INTENT_RE_2 =
  /\brun\s+(?:the\s+)?api\s+(?:regression|suite|tests?)\b|\b(?:start|trigger|kick\s?off)\s+(?:the\s+)?api\s+(?:regression|suite|tests?)\b/i
const _CONSOLE_INTENT_RE_3 =
  /\b(?:show|see|get|open)\s+(?:the\s+)?(?:last|latest)\s+api\s+report\b|\blast\s+api\s+report\b|\bapi\s+report\b|\bapi\s+results?\b/i
const _CONSOLE_INTENT_RE_4 =
  /\brun\s+(?:the\s+)?(?:agent\s+regression|a2a\s+regression|agent-to-agent\s+regression)\b|\ba2a\s+go[- ]?live\b|\bsync\s+a2a\b|\ba2a\s+status\b|\bagent-to-agent\s+(?:status|go[- ]?live)\b/i
const _CONSOLE_INTENT_RE_5 =
  /\bred\s?team\s+status\b|\bshow\s+bypasses\b|\bred\s?team\s+(?:results?|summary|attempts?)\b/i

function isConsoleIntentPrompt(prompt?: string): boolean {
  if (!prompt) return false
  return (
    _CONSOLE_INTENT_RE.test(prompt) ||
    _CONSOLE_INTENT_RE_2.test(prompt) ||
    _CONSOLE_INTENT_RE_3.test(prompt) ||
    _CONSOLE_INTENT_RE_4.test(prompt) ||
    _CONSOLE_INTENT_RE_5.test(prompt)
  )
}

let cachedUsername: string | null = null

async function resolveUsername(): Promise<string> {
  if (cachedUsername) return cachedUsername
  try {
    const h = await api.health()
    cachedUsername = (h.username || '').trim() || 'Unknown'
  } catch {
    cachedUsername = 'Unknown'
  }
  return cachedUsername
}

export default function MessageActions({
  content,
  title = 'Command Agent report',
  prompt,
  sessionId,
  events = [],
  onOpenFile,
  onPreviewExport,
}: Props) {
  const [copied, setCopied] = useState(false)
  const [busy, setBusy] = useState<string | null>(null)
  const [username, setUsername] = useState(cachedUsername || '')
  const mentioned = useMemo(() => extractMentionedFiles(content), [content])
  const stepCount = useMemo(
    () => (events || []).filter((e) => e.type === 'step').length,
    [events],
  )
  const showReportActions =
    stepCount > 0 || (promptRequestsReport(prompt) && !isConsoleIntentPrompt(prompt))

  useEffect(() => {
    if (username) return
    void resolveUsername().then(setUsername)
  }, [username])

  const reportMeta = (): ReportMeta => ({
    title,
    username: username || 'Unknown',
    prompt: (prompt || '').trim() || undefined,
    timestamp: new Date().toLocaleString(),
  })

  const buildMetaWithSteps = async (): Promise<ReportMeta> => {
    const user = username || (await resolveUsername())
    const meta: ReportMeta = { ...reportMeta(), username: user }
    if (!sessionId || !events?.length) return meta
    let steps = eventsToReportSteps(events)
    if (!steps.length) return meta
    steps = await embedStepScreenshots(sessionId, steps, api.screenshotUrl)
    return { ...meta, steps }
  }

  const run = async (key: string, fn: () => void | Promise<void>) => {
    setBusy(key)
    try {
      await fn()
    } finally {
      setBusy(null)
    }
  }

  const btn =
    'inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md border border-line bg-ink-900/80 hover:border-bu-500/50 text-[11px] font-medium text-slate-300 disabled:opacity-50'

  return (
    <div className="mt-3 pt-2.5 border-t border-line/60 space-y-2">
      <div className="flex flex-wrap items-center gap-1.5">
        <button
          type="button"
          className={btn}
          disabled={!!busy}
          onClick={() =>
            void run('copy', async () => {
              const ok = await copyText(content)
              if (ok) {
                setCopied(true)
                setTimeout(() => setCopied(false), 1600)
              }
            })
          }
          title="Copy message text"
        >
          <span aria-hidden>{copied ? '✓' : '⧉'}</span>
          {copied ? 'Copied' : 'Copy'}
        </button>
        {showReportActions && (
          <>
            <button
              type="button"
              className={btn}
              disabled={!!busy}
              onClick={() =>
                void run('html', async () => {
                  const meta = await buildMetaWithSteps()
                  onPreviewExport(buildExportPreview(content, meta, 'html'))
                })
              }
              title={
                stepCount > 0
                  ? `Preview HTML with ${stepCount} step screenshot(s)`
                  : 'Preview as HTML — download from the panel'
              }
            >
              <span aria-hidden>📄</span>
              {busy === 'html' ? 'Preparing…' : 'HTML'}
            </button>
            <button
              type="button"
              className={btn}
              disabled={!!busy}
              onClick={() =>
                void run('pdf', async () => {
                  const meta = await buildMetaWithSteps()
                  onPreviewExport(buildExportPreview(content, meta, 'pdf'))
                })
              }
              title={
                stepCount > 0
                  ? `Preview PDF with ${stepCount} step screenshot(s)`
                  : 'Preview report — download / Save as PDF from the panel'
              }
            >
              <span aria-hidden>⇩</span>
              {busy === 'pdf' ? 'Preparing…' : 'PDF'}
            </button>
            <button
              type="button"
              className={btn}
              disabled={!!busy}
              onClick={() =>
                void run('excel', async () => {
                  const meta = await buildMetaWithSteps()
                  downloadExcel(content, meta)
                })
              }
              title="Download test cases as Excel-compatible CSV (proper columns)"
            >
              <span aria-hidden>▦</span>
              {busy === 'excel' ? 'Preparing…' : 'Excel'}
            </button>
          </>
        )}
      </div>
      {showReportActions && stepCount > 0 && (
        <p className="text-[10px] text-slate-500">
          HTML / PDF include {stepCount} step{stepCount === 1 ? '' : 's'} with screenshots and
          details.
        </p>
      )}

      {sessionId && mentioned.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-[10px] uppercase tracking-wide text-slate-500 mr-0.5">
            Files
          </span>
          {mentioned.map((name) => (
            <span key={name} className="inline-flex items-center gap-1">
              <button
                type="button"
                className={btn}
                onClick={() => onOpenFile?.(name)}
                title={`Open ${name} in Artifacts`}
              >
                <span aria-hidden>📂</span>
                {name}
              </button>
              <a
                className={btn}
                href={api.fileRawUrl(sessionId, name)}
                download={name}
                target="_blank"
                rel="noreferrer"
                title={`Download ${name}`}
              >
                ↓
              </a>
            </span>
          ))}
        </div>
      )}
    </div>
  )
}
