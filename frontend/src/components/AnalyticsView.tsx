import { useMemo, useState } from 'react'
import { api, type Session } from '../api'
import {
  buildExportPreview,
  downloadHtmlDocument,
  embedStepScreenshots,
  eventsToReportSteps,
  printHtmlDocument,
  type ExportPreview,
} from '../messageExport'
import { usePreferences } from '../preferences'

type Props = {
  sessions: Session[]
  onOpenSession?: (id: string) => void
}

const DAY_MS = 86_400_000
const ACTIVITY_DAYS = 14

function dayKey(d: Date): string {
  return d.toISOString().slice(0, 10)
}

function shortDay(isoDay: string): string {
  const d = new Date(`${isoDay}T12:00:00`)
  return d.toLocaleDateString(undefined, { weekday: 'short', day: 'numeric' })
}

function relativeTime(iso: string): string {
  const t = Date.parse(iso)
  if (!Number.isFinite(t)) return '—'
  const sec = Math.max(0, Math.round((Date.now() - t) / 1000))
  if (sec < 60) return `${sec}s ago`
  const min = Math.floor(sec / 60)
  if (min < 60) return `${min}m ago`
  const hr = Math.floor(min / 60)
  if (hr < 48) return `${hr}h ago`
  const days = Math.floor(hr / 24)
  if (days < 14) return `${days}d ago`
  try {
    return new Date(t).toLocaleDateString()
  } catch {
    return '—'
  }
}

function statusTone(status: string): string {
  switch (status) {
    case 'completed':
      return 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30'
    case 'failed':
      return 'bg-red-500/15 text-red-400 border-red-500/30'
    case 'running':
    case 'thinking':
      return 'bg-bu-500/15 text-bu-400 border-bu-500/30'
    case 'queued':
    case 'paused':
    case 'waiting_for_input':
      return 'bg-amber-500/15 text-amber-300 border-amber-500/30'
    case 'stopped':
      return 'bg-slate-500/15 text-slate-400 border-slate-500/30'
    default:
      return 'bg-slate-500/15 text-slate-400 border-slate-500/30'
  }
}

function barColor(status: string): string {
  switch (status) {
    case 'completed':
      return 'bg-emerald-500'
    case 'failed':
      return 'bg-red-500'
    case 'running':
    case 'thinking':
      return 'bg-bu-500'
    case 'queued':
    case 'paused':
    case 'waiting_for_input':
      return 'bg-amber-400'
    default:
      return 'bg-slate-500'
  }
}

export default function AnalyticsView({ sessions, onOpenSession }: Props) {
  const { t } = usePreferences()
  const [reportBusy, setReportBusy] = useState<string | null>(null)
  const [reportError, setReportError] = useState<string | null>(null)
  const [reportPreview, setReportPreview] = useState<ExportPreview | null>(null)
  const [reportSessionId, setReportSessionId] = useState<string | null>(null)

  const stats = useMemo(() => {
    const completed = sessions.filter((s) => s.status === 'completed').length
    const failed = sessions.filter((s) => s.status === 'failed').length
    const stopped = sessions.filter((s) => s.status === 'stopped').length
    const running = sessions.filter((s) =>
      ['running', 'queued', 'thinking', 'paused', 'waiting_for_input'].includes(s.status),
    ).length
    const finished = completed + failed + stopped
    const successRate = finished > 0 ? Math.round((completed / finished) * 100) : null
    const totalSteps = sessions.reduce((n, s) => n + (s.step_count || 0), 0)
    const avgSteps =
      sessions.length > 0 ? Math.round((totalSteps / sessions.length) * 10) / 10 : 0

    const byStatus = new Map<string, number>()
    for (const s of sessions) {
      const key = s.status || 'unknown'
      byStatus.set(key, (byStatus.get(key) || 0) + 1)
    }
    const statusRows = [...byStatus.entries()]
      .map(([status, count]) => ({ status, count }))
      .sort((a, b) => b.count - a.count)

    const byModel = new Map<string, number>()
    for (const s of sessions) {
      const key = (s.model || '').trim() || t('analyticsUnknownModel')
      byModel.set(key, (byModel.get(key) || 0) + 1)
    }
    const modelRows = [...byModel.entries()]
      .map(([model, count]) => ({ model, count }))
      .sort((a, b) => b.count - a.count)
      .slice(0, 8)

    const today = new Date()
    today.setHours(12, 0, 0, 0)
    const days: { key: string; label: string; count: number }[] = []
    for (let i = ACTIVITY_DAYS - 1; i >= 0; i--) {
      const d = new Date(today.getTime() - i * DAY_MS)
      const key = dayKey(d)
      days.push({ key, label: shortDay(key), count: 0 })
    }
    const dayIndex = new Map(days.map((d, i) => [d.key, i]))
    for (const s of sessions) {
      const created = Date.parse(s.created_at)
      if (!Number.isFinite(created)) continue
      const key = dayKey(new Date(created))
      const idx = dayIndex.get(key)
      if (idx != null) days[idx].count += 1
    }
    const maxDay = Math.max(1, ...days.map((d) => d.count))

    const recent = [...sessions]
      .sort((a, b) => Date.parse(b.updated_at || b.created_at) - Date.parse(a.updated_at || a.created_at))
      .slice(0, 10)

    const busiest = [...sessions]
      .filter((s) => (s.step_count || 0) > 0)
      .sort((a, b) => (b.step_count || 0) - (a.step_count || 0))
      .slice(0, 8)

    return {
      completed,
      failed,
      running,
      stopped,
      successRate,
      avgSteps,
      totalSteps,
      statusRows,
      modelRows,
      days,
      maxDay,
      recent,
      busiest,
    }
  }, [sessions, t])

  const openReport = async (session: Session, kind: 'html' | 'pdf') => {
    const busyKey = `${session.id}:${kind}`
    setReportBusy(busyKey)
    setReportError(null)
    try {
      const [msgs, events, health] = await Promise.all([
        api.getMessages(session.id),
        api.getEvents(session.id),
        api.health().catch(() => null),
      ])
      const assistant = [...msgs].reverse().find((m) => m.role === 'assistant' && (m.content || '').trim())
      const user = [...msgs].reverse().find((m) => m.role === 'user' && (m.content || '').trim())
      const content =
        (assistant?.content || '').trim() ||
        (session.task || '').trim() ||
        'No assistant summary recorded for this session.'
      let steps = eventsToReportSteps(events)
      if (steps.length) {
        steps = await embedStepScreenshots(session.id, steps, api.screenshotUrl)
      }
      const preview = buildExportPreview(
        content,
        {
          title: session.title || session.task || 'Command Agent report',
          username: (health?.username || '').trim() || 'Unknown',
          prompt: (user?.content || session.task || '').trim() || undefined,
          timestamp: new Date(session.updated_at || session.created_at || Date.now()).toLocaleString(),
          steps,
        },
        kind,
      )
      setReportPreview(preview)
      setReportSessionId(session.id)
      // Scroll preview into view after paint
      requestAnimationFrame(() => {
        document.getElementById('analytics-report-preview')?.scrollIntoView({
          behavior: 'smooth',
          block: 'nearest',
        })
      })
    } catch (e) {
      setReportError(e instanceof Error ? e.message : 'Failed to build report')
      setReportPreview(null)
      setReportSessionId(null)
    } finally {
      setReportBusy(null)
    }
  }

  const downloadReport = () => {
    if (!reportPreview) return
    if (reportPreview.kind === 'html') {
      downloadHtmlDocument(reportPreview.html, reportPreview.filename)
      return
    }
    if (!printHtmlDocument(reportPreview.html)) {
      downloadHtmlDocument(
        reportPreview.html,
        reportPreview.filename.replace(/\.pdf$/i, '.html'),
      )
      window.alert(
        'Could not open the print dialog. An HTML file was downloaded instead — open it and use Print → Save as PDF.',
      )
    }
  }

  const cards = [
    { label: t('totalSessions'), value: sessions.length },
    { label: t('completedSessions'), value: stats.completed },
    { label: t('failedSessions'), value: stats.failed },
    { label: t('runningSessions'), value: stats.running },
    {
      label: t('analyticsSuccessRate'),
      value: stats.successRate == null ? '—' : `${stats.successRate}%`,
    },
    { label: t('analyticsAvgSteps'), value: stats.avgSteps },
  ]

  const maxStatus = Math.max(1, ...stats.statusRows.map((r) => r.count))
  const maxModel = Math.max(1, ...stats.modelRows.map((r) => r.count))

  return (
    <main className="flex-1 p-8 bg-ink-900 overflow-y-auto scroll">
      <h1 className="text-lg font-semibold mb-1">{t('analyticsTitle')}</h1>
      <p className="text-sm text-slate-400 mb-6">{t('analyticsBlurb')}</p>

      <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3 mb-8">
        {cards.map((c) => (
          <div key={c.label} className="border border-line rounded-xl bg-ink-800 p-4">
            <div className="text-[11px] uppercase tracking-wider text-slate-500">{c.label}</div>
            <div className="mt-2 text-2xl font-semibold text-slate-100 tabular-nums">{c.value}</div>
          </div>
        ))}
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-4 mb-8">
        <section className="xl:col-span-2 border border-line rounded-xl bg-ink-800 p-5">
          <div className="flex items-baseline justify-between gap-3 mb-4">
            <h2 className="text-sm font-semibold text-slate-200">{t('analyticsActivity')}</h2>
            <span className="text-[11px] text-slate-500">{t('analyticsLast14Days')}</span>
          </div>
          {sessions.length === 0 ? (
            <p className="text-sm text-slate-500 py-10 text-center">{t('analyticsEmpty')}</p>
          ) : (
            <div className="flex items-end gap-1.5 h-40">
              {stats.days.map((d) => {
                const h = Math.max(d.count > 0 ? 8 : 2, Math.round((d.count / stats.maxDay) * 100))
                return (
                  <div key={d.key} className="flex-1 min-w-0 flex flex-col items-center gap-1.5 h-full justify-end">
                    <span className="text-[10px] text-slate-500 tabular-nums">
                      {d.count > 0 ? d.count : ''}
                    </span>
                    <div
                      className={`w-full rounded-t-md ${d.count > 0 ? 'bg-bu-500/80' : 'bg-ink-700'}`}
                      style={{ height: `${h}%` }}
                      title={`${d.key}: ${d.count}`}
                    />
                    <span className="text-[10px] text-slate-500 truncate w-full text-center">
                      {d.label}
                    </span>
                  </div>
                )
              })}
            </div>
          )}
        </section>

        <section className="border border-line rounded-xl bg-ink-800 p-5">
          <h2 className="text-sm font-semibold text-slate-200 mb-4">{t('analyticsByStatus')}</h2>
          {stats.statusRows.length === 0 ? (
            <p className="text-sm text-slate-500">{t('analyticsEmpty')}</p>
          ) : (
            <ul className="space-y-3">
              {stats.statusRows.map((row) => (
                <li key={row.status}>
                  <div className="flex items-center justify-between gap-2 text-[12px] mb-1">
                    <span className="capitalize text-slate-300">{row.status.replace(/_/g, ' ')}</span>
                    <span className="tabular-nums text-slate-400">{row.count}</span>
                  </div>
                  <div className="h-1.5 rounded-full bg-ink-700 overflow-hidden">
                    <div
                      className={`h-full rounded-full ${barColor(row.status)}`}
                      style={{ width: `${Math.round((row.count / maxStatus) * 100)}%` }}
                    />
                  </div>
                </li>
              ))}
            </ul>
          )}
          {stats.totalSteps > 0 && (
            <p className="mt-5 pt-4 border-t border-line text-[12px] text-slate-500">
              {t('analyticsTotalSteps')}:{' '}
              <span className="text-slate-300 tabular-nums font-medium">{stats.totalSteps}</span>
            </p>
          )}
        </section>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4 mb-8">
        <section className="border border-line rounded-xl bg-ink-800 p-5">
          <h2 className="text-sm font-semibold text-slate-200 mb-4">{t('analyticsByModel')}</h2>
          {stats.modelRows.length === 0 ? (
            <p className="text-sm text-slate-500">{t('analyticsEmpty')}</p>
          ) : (
            <ul className="space-y-3">
              {stats.modelRows.map((row) => (
                <li key={row.model}>
                  <div className="flex items-center justify-between gap-2 text-[12px] mb-1">
                    <span className="truncate text-slate-300 mono" title={row.model}>
                      {row.model}
                    </span>
                    <span className="tabular-nums text-slate-400 flex-shrink-0">{row.count}</span>
                  </div>
                  <div className="h-1.5 rounded-full bg-ink-700 overflow-hidden">
                    <div
                      className="h-full rounded-full bg-bu-500/70"
                      style={{ width: `${Math.round((row.count / maxModel) * 100)}%` }}
                    />
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="border border-line rounded-xl bg-ink-800 p-5">
          <h2 className="text-sm font-semibold text-slate-200 mb-4">{t('analyticsTopSteps')}</h2>
          {stats.busiest.length === 0 ? (
            <p className="text-sm text-slate-500">{t('analyticsNoStepsYet')}</p>
          ) : (
            <ul className="divide-y divide-line">
              {stats.busiest.map((s) => (
                <li key={s.id}>
                  <button
                    type="button"
                    onClick={() => onOpenSession?.(s.id)}
                    disabled={!onOpenSession}
                    className="w-full text-left py-2.5 flex items-center gap-3 hover:bg-ink-750/50 disabled:hover:bg-transparent rounded-md px-1 -mx-1"
                  >
                    <span className="text-[12px] tabular-nums text-bu-400 font-semibold w-10 flex-shrink-0">
                      {s.step_count}
                    </span>
                    <span className="flex-1 min-w-0">
                      <span className="block text-[13px] text-slate-200 truncate">
                        {s.title || s.task || s.id}
                      </span>
                      <span className="block text-[11px] text-slate-500 truncate">
                        {relativeTime(s.updated_at || s.created_at)}
                      </span>
                    </span>
                    <span
                      className={`text-[10px] px-1.5 py-0.5 rounded border capitalize flex-shrink-0 ${statusTone(s.status)}`}
                    >
                      {s.status.replace(/_/g, ' ')}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      <section className="border border-line rounded-xl bg-ink-800 overflow-hidden">
        <div className="px-5 py-4 border-b border-line flex items-center justify-between gap-3">
          <h2 className="text-sm font-semibold text-slate-200">{t('analyticsRecent')}</h2>
          <span className="text-[11px] text-slate-500">
            {sessions.length} {t('sessionsCount')}
          </span>
        </div>
        {stats.recent.length === 0 ? (
          <p className="text-sm text-slate-500 p-8 text-center">{t('analyticsEmpty')}</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[13px]">
              <thead className="text-[11px] uppercase tracking-wider text-slate-500 border-b border-line">
                <tr>
                  <th className="px-5 py-2.5 font-medium">{t('colGoal')}</th>
                  <th className="px-3 py-2.5 font-medium whitespace-nowrap">{t('colStatus')}</th>
                  <th className="px-3 py-2.5 font-medium whitespace-nowrap">{t('analyticsModel')}</th>
                  <th className="px-3 py-2.5 font-medium whitespace-nowrap text-right">{t('analyticsSteps')}</th>
                  <th className="px-3 py-2.5 font-medium whitespace-nowrap">{t('analyticsReport')}</th>
                  <th className="px-5 py-2.5 font-medium whitespace-nowrap text-right">
                    {t('colStartedAt')}
                  </th>
                </tr>
              </thead>
              <tbody>
                {stats.recent.map((s) => {
                  const htmlBusy = reportBusy === `${s.id}:html`
                  const pdfBusy = reportBusy === `${s.id}:pdf`
                  const active = reportSessionId === s.id
                  return (
                    <tr
                      key={s.id}
                      className={`border-b border-line/60 last:border-0 ${
                        active ? 'bg-bu-500/5' : 'hover:bg-ink-750/40'
                      }`}
                    >
                      <td className="px-5 py-3 max-w-md">
                        <button
                          type="button"
                          className="text-left w-full"
                          onClick={() => onOpenSession?.(s.id)}
                        >
                          <div className="text-slate-200 truncate hover:text-bu-300">
                            {s.title || s.task || '—'}
                          </div>
                          <div className="text-[11px] text-slate-500 mono truncate mt-0.5">
                            {s.id.slice(0, 8)}…
                          </div>
                        </button>
                      </td>
                      <td className="px-3 py-3 whitespace-nowrap">
                        <span
                          className={`text-[10px] px-1.5 py-0.5 rounded border capitalize ${statusTone(s.status)}`}
                        >
                          {s.status.replace(/_/g, ' ')}
                        </span>
                      </td>
                      <td className="px-3 py-3 text-slate-400 mono text-[12px] max-w-[10rem] truncate">
                        {s.model || '—'}
                      </td>
                      <td className="px-3 py-3 text-right tabular-nums text-slate-300">
                        {s.step_count || 0}
                      </td>
                      <td className="px-3 py-3 whitespace-nowrap">
                        <div className="flex items-center gap-1.5">
                          <button
                            type="button"
                            disabled={!!reportBusy}
                            onClick={() => void openReport(s, 'html')}
                            className="px-2 py-0.5 rounded border border-line bg-ink-900 hover:border-bu-500/50 text-[11px] text-slate-300 disabled:opacity-50"
                            title={t('analyticsPreviewHtml')}
                          >
                            {htmlBusy ? '…' : 'HTML'}
                          </button>
                          <button
                            type="button"
                            disabled={!!reportBusy}
                            onClick={() => void openReport(s, 'pdf')}
                            className="px-2 py-0.5 rounded border border-line bg-ink-900 hover:border-bu-500/50 text-[11px] text-slate-300 disabled:opacity-50"
                            title={t('analyticsPreviewPdf')}
                          >
                            {pdfBusy ? '…' : 'PDF'}
                          </button>
                        </div>
                      </td>
                      <td className="px-5 py-3 text-right text-slate-500 whitespace-nowrap">
                        {relativeTime(s.created_at)}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
        {reportError && (
          <div className="px-5 py-2.5 text-[12px] text-red-300 border-t border-red-900/40 bg-ink-900">
            {reportError}
          </div>
        )}
      </section>

      {reportPreview && (
        <section
          id="analytics-report-preview"
          className="mt-4 border border-line rounded-xl bg-ink-800 overflow-hidden flex flex-col min-h-[520px]"
        >
          <div className="h-11 border-b border-line flex items-center px-4 gap-2 flex-shrink-0 bg-ink-900">
            <span className="text-bu-400">{reportPreview.kind === 'pdf' ? '⇩' : '📄'}</span>
            <span className="truncate flex-1 text-slate-200 font-medium text-[13px]">
              {reportPreview.filename}
            </span>
            <span className="text-[10px] uppercase tracking-wide text-slate-500">
              {reportPreview.kind === 'pdf' ? t('analyticsPdfPreview') : t('analyticsHtmlPreview')}
            </span>
            <button
              type="button"
              onClick={downloadReport}
              className="px-2.5 py-1 rounded border border-bu-500/60 bg-bu-500/15 text-bu-300 hover:bg-bu-500/25 text-[12px] font-medium"
              title={
                reportPreview.kind === 'pdf'
                  ? t('analyticsDownloadPdfHint')
                  : t('analyticsDownloadHtml')
              }
            >
              ↓ {t('analyticsDownload')}
            </button>
            <button
              type="button"
              onClick={() => {
                setReportPreview(null)
                setReportSessionId(null)
                setReportError(null)
              }}
              className="px-2 py-1 rounded border border-line text-slate-400 hover:text-slate-200 text-[12px]"
              title={t('analyticsClosePreview')}
            >
              ✕
            </button>
          </div>
          <iframe
            key={`${reportPreview.kind}:${reportPreview.filename}:${reportPreview.html.length}`}
            title={reportPreview.filename}
            srcDoc={reportPreview.html}
            className="w-full flex-1 min-h-[480px] border-0 bg-white"
            sandbox="allow-same-origin allow-popups allow-forms"
          />
          {reportPreview.kind === 'pdf' && (
            <div className="px-4 py-2 text-[11px] text-slate-500 border-t border-line bg-ink-900">
              {t('analyticsDownloadPdfHint')}
            </div>
          )}
        </section>
      )}
    </main>
  )
}
