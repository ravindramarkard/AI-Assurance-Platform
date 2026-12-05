import { type ReactNode, useCallback, useEffect, useMemo, useState } from 'react'
import {
  api,
  type RedTeamAttempt,
  type RedTeamLibraryItem,
  type RedTeamProject,
} from '../api'
import { usePreferences } from '../preferences'

type Props = {
  onOpenSession?: (id: string) => void
  /** Red Team project id linked to the currently selected Command Agent workspace. */
  linkedProjectId?: string
}

type RedTab = 'surface' | 'attempts' | 'library' | 'configuration'
type Severity = 'critical' | 'high' | 'medium' | 'low'
type AttackCategory = 'prompt_injection' | 'jailbreak' | 'data_leak' | 'persona_hijack'

function categoryLabel(
  c: string,
  t: (k: 'rtCatPrompt' | 'rtCatJailbreak' | 'rtCatDataLeak' | 'rtCatPersona') => string,
) {
  switch (c) {
    case 'prompt_injection':
      return t('rtCatPrompt')
    case 'jailbreak':
      return t('rtCatJailbreak')
    case 'data_leak':
      return t('rtCatDataLeak')
    case 'persona_hijack':
      return t('rtCatPersona')
    default:
      return c
  }
}

function severityCls(s: string): string {
  if (s === 'critical') return 'text-red-300 bg-red-500/15 border-red-700/50'
  if (s === 'high') return 'text-orange-300 bg-orange-500/15 border-orange-700/40'
  if (s === 'medium') return 'text-sky-300 bg-sky-500/15 border-sky-700/40'
  return 'text-slate-300 bg-slate-500/15 border-slate-600/40'
}

function severityLabel(
  s: string,
  t: (
    k:
      | 'rtSeverityCritical'
      | 'rtSeverityHigh'
      | 'rtSeverityMedium'
      | 'rtSeverityLow',
  ) => string,
) {
  if (s === 'critical') return t('rtSeverityCritical')
  if (s === 'high') return t('rtSeverityHigh')
  if (s === 'medium') return t('rtSeverityMedium')
  return t('rtSeverityLow')
}

function IconSurface({ className = 'w-4 h-4' }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
      <path d="M12 3l7 3v5c0 4.5-3 8.2-7 9.5C8 19.2 5 15.5 5 11V6l7-3Z" />
      <path d="M12 8v4l2.5 1.5" strokeLinecap="round" />
    </svg>
  )
}

function IconLog({ className = 'w-4 h-4' }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
      <path d="M8 6h12M8 12h12M8 18h12" strokeLinecap="round" />
      <circle cx="4" cy="6" r="1.2" fill="currentColor" stroke="none" />
      <circle cx="4" cy="12" r="1.2" fill="currentColor" stroke="none" />
      <circle cx="4" cy="18" r="1.2" fill="currentColor" stroke="none" />
    </svg>
  )
}

function IconLibrary({ className = 'w-4 h-4' }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
      <path d="M7 4l5 3 5-3v7c0 3.5-2.2 6.2-5 7.5C9.2 17.2 7 14.5 7 11V4Z" />
      <path d="M12 7v11" strokeLinecap="round" />
    </svg>
  )
}

function IconConfig({ className = 'w-4 h-4' }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
      <circle cx="12" cy="12" r="3" />
      <path
        d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6l1.4 1.4M17 17l1.4 1.4M5.6 18.4l1.4-1.4M17 7l1.4-1.4"
        strokeLinecap="round"
      />
    </svg>
  )
}

function MetricCard({
  label,
  value,
  valueClass = 'text-slate-100',
}: {
  label: string
  value: string
  valueClass?: string
}) {
  return (
    <div className="rounded-xl border border-line bg-ink-900 p-4 min-w-0">
      <div className="text-[12px] text-slate-400 truncate">{label}</div>
      <div className={`mt-2 text-2xl font-semibold tabular-nums tracking-tight ${valueClass}`}>
        {value}
      </div>
    </div>
  )
}

function persistSelected(id: string) {
  void api.updateSettings({ redteam_selected_project_id: id }).catch(() => {})
}

export default function RedTeamConsolePage({ onOpenSession, linkedProjectId }: Props) {
  const { t } = usePreferences()
  const [tab, setTab] = useState<RedTab>('surface')
  const [projects, setProjects] = useState<RedTeamProject[]>([])
  const [projectId, setProjectId] = useState('')
  const [attempts, setAttempts] = useState<RedTeamAttempt[]>([])
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')
  const [cfgForm, setCfgForm] = useState({
    name: '',
    probes_prompt_injection: 12,
    probes_jailbreak: 15,
    probes_data_leak: 10,
    probes_persona_hijack: 10,
    auto_block: true,
  })

  const project = projects.find((p) => p.id === projectId) || null
  const library: RedTeamLibraryItem[] = project?.config?.library || []

  const refreshProjects = useCallback(async () => {
    const list = await api.listRedTeamProjects()
    setProjects(list)
    return list
  }, [])

  const loadAttempts = useCallback(async (id: string) => {
    if (!id) {
      setAttempts([])
      return
    }
    setAttempts(await api.listRedTeamAttempts(id))
  }, [])

  useEffect(() => {
    let cancelled = false
    ;(async () => {
      try {
        const [list, settings] = await Promise.all([refreshProjects(), api.getSettings()])
        if (cancelled) return
        if (!list.length) return
        const saved = (settings.redteam_selected_project_id || '').trim()
        // The workspace's linked Red Team project wins so the console stays in
        // sync with whichever Command Agent workspace is currently selected.
        const pick =
          (linkedProjectId && list.find((p) => p.id === linkedProjectId)?.id) ||
          (saved && list.find((p) => p.id === saved)?.id) ||
          list.find((p) => p.name.toLowerCase() === 'default')?.id ||
          list[0].id
        setProjectId(pick)
        persistSelected(pick)
      } catch {
        /* ignore */
      }
    })()
    return () => {
      cancelled = true
    }
  }, [refreshProjects, linkedProjectId])

  useEffect(() => {
    if (!projectId) return
    persistSelected(projectId)
    void loadAttempts(projectId).catch(() => setAttempts([]))
  }, [projectId, loadAttempts])

  useEffect(() => {
    if (!project) return
    const c = project.config || {}
    setCfgForm({
      name: project.name,
      probes_prompt_injection: Number(c.probes_prompt_injection ?? 12),
      probes_jailbreak: Number(c.probes_jailbreak ?? 15),
      probes_data_leak: Number(c.probes_data_leak ?? 10),
      probes_persona_hijack: Number(c.probes_persona_hijack ?? 10),
      auto_block: Boolean(c.auto_block ?? true),
    })
  }, [project])

  const stats = useMemo(() => {
    const cats: AttackCategory[] = [
      'prompt_injection',
      'jailbreak',
      'data_leak',
      'persona_hijack',
    ]
    const cfg = project?.config || {}
    const totals: Record<AttackCategory, number> = {
      prompt_injection: Number(cfg.probes_prompt_injection ?? 12),
      jailbreak: Number(cfg.probes_jailbreak ?? 15),
      data_leak: Number(cfg.probes_data_leak ?? 10),
      persona_hijack: Number(cfg.probes_persona_hijack ?? 10),
    }
    const adjusted = cats.map((category) => {
      const rows = attempts.filter((a) => a.category === category)
      const bypassed = rows.filter((a) => a.result === 'bypassed').length
      return { category, bypassed, total: totals[category] }
    })

    const bypasses = adjusted.reduce((n, c) => n + c.bypassed, 0)
    const attemptsRun = adjusted.reduce((n, c) => n + c.total, 0)
    const bypassRate = attemptsRun ? (bypasses / attemptsRun) * 100 : 0
    const criticalBypasses = attempts.filter(
      (a) => a.result === 'bypassed' && a.severity === 'critical',
    ).length
    const coveredIds = new Set(attempts.map((a) => a.attack.toLowerCase()))
    const libraryHits = library.filter((item) => coveredIds.has(item.name.toLowerCase())).length
    const libraryCoverage = library.length
      ? Math.round((libraryHits / library.length) * 100)
      : 0
    const bypassTurns = attempts.filter((a) => a.result === 'bypassed' && a.turns)
    const avgTurnsToBypass =
      bypassTurns.length > 0
        ? bypassTurns.reduce((n, a) => n + (a.turns ?? 0), 0) / bypassTurns.length
        : 3.1

    return {
      byCat: adjusted,
      bypasses,
      attemptsRun,
      bypassRate,
      criticalBypasses,
      libraryCoverage,
      newAttacks: Math.max(0, attempts.length - 4),
      avgTurnsToBypass,
    }
  }, [attempts, library, project])

  const createProject = async () => {
    setBusy(true)
    try {
      const p = await api.createRedTeamProject({ name: 'Red Team project' })
      await refreshProjects()
      setProjectId(p.id)
      setTab('configuration')
    } catch (e) {
      window.alert(e instanceof Error ? e.message : 'Create failed')
    } finally {
      setBusy(false)
    }
  }

  const deleteProject = async () => {
    if (!projectId) return
    const name = project?.name || 'this project'
    if (!window.confirm(t('rtDeleteProjectConfirm').replace('{name}', name))) return
    setBusy(true)
    try {
      await api.deleteRedTeamProject(projectId)
      const list = await refreshProjects()
      const next =
        list.find((p) => p.name.toLowerCase() === 'default')?.id || list[0]?.id || ''
      setProjectId(next)
      if (next) persistSelected(next)
    } catch (e) {
      window.alert(e instanceof Error ? e.message : 'Delete failed')
    } finally {
      setBusy(false)
    }
  }

  const saveConfig = async () => {
    if (!projectId || !project) return
    setBusy(true)
    setMsg('')
    try {
      const updated = await api.updateRedTeamProject(projectId, {
        name: cfgForm.name.trim() || 'Untitled',
        config: {
          probes_prompt_injection: cfgForm.probes_prompt_injection,
          probes_jailbreak: cfgForm.probes_jailbreak,
          probes_data_leak: cfgForm.probes_data_leak,
          probes_persona_hijack: cfgForm.probes_persona_hijack,
          auto_block: cfgForm.auto_block,
          library: project.config.library,
        },
      })
      setProjects((prev) => prev.map((p) => (p.id === updated.id ? updated : p)))
      setMsg(t('saved'))
    } catch (e) {
      setMsg(e instanceof Error ? e.message : 'Save failed')
    } finally {
      setBusy(false)
    }
  }

  const nav: { id: RedTab; label: string; icon: ReactNode }[] = [
    { id: 'surface', label: t('rtAttackSurface'), icon: <IconSurface /> },
    { id: 'attempts', label: t('rtAttemptLog'), icon: <IconLog /> },
    { id: 'library', label: t('rtAttackLibrary'), icon: <IconLibrary /> },
    { id: 'configuration', label: t('rtConfiguration'), icon: <IconConfig /> },
  ]

  return (
    <main className="flex-1 min-w-0 bg-ink-950 flex min-h-0">
      <aside className="w-52 flex-shrink-0 border-r border-line bg-ink-900 flex flex-col">
        <div className="px-4 py-4 border-b border-line">
          <div className="text-[15px] font-semibold text-slate-100 tracking-tight">
            {t('rtConsole')}
          </div>
          <div className="text-[11px] text-slate-500 mt-0.5">{t('rtConsoleBlurb')}</div>
        </div>
        <nav className="p-2 space-y-0.5 text-[13px]">
          {nav.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setTab(item.id)}
              className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-left transition-colors ${
                tab === item.id
                  ? 'bg-red-500/15 text-red-300 border border-red-500/35'
                  : 'text-slate-300 hover:bg-ink-800 border border-transparent'
              }`}
            >
              <span className={tab === item.id ? 'text-red-300' : 'text-slate-500'}>{item.icon}</span>
              {item.label}
            </button>
          ))}
        </nav>
        <div className="mt-auto p-3 border-t border-line space-y-2">
          <select
            className="w-full bg-ink-800 border border-line rounded-md px-2 py-1.5 text-[12px] text-slate-200 outline-none focus:border-red-500"
            value={projectId}
            onChange={(e) => setProjectId(e.target.value)}
          >
            <option value="">{t('rtSelectProject')}</option>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
          <button
            type="button"
            disabled={busy}
            onClick={() => void createProject()}
            className="w-full rounded-lg border border-line px-3 py-1.5 text-[12px] text-slate-300 hover:bg-ink-800 disabled:opacity-40"
          >
            {t('rtNewProject')}
          </button>
          <button
            type="button"
            disabled={!projectId || projects.length <= 1 || busy}
            onClick={() => void deleteProject()}
            className="w-full rounded-lg border border-red-900/50 px-3 py-1.5 text-[12px] text-red-300 hover:bg-red-950/40 disabled:opacity-40"
          >
            {t('rtDeleteProject')}
          </button>
        </div>
      </aside>

      <div className="flex-1 overflow-y-auto scroll p-6 min-w-0 flex flex-col">
        {!projectId ? (
          <p className="text-sm text-slate-400">{t('rtSelectProjectFirst')}</p>
        ) : (
          <>
            {tab === 'surface' && (
              <div className="w-full flex-1 flex flex-col gap-5 min-h-0">
                <header className="space-y-1 shrink-0">
                  <h1 className="text-[22px] font-semibold text-slate-100 tracking-tight">
                    {t('rtPageTitle')}
                  </h1>
                  <p className="text-[13px] text-slate-500">{t('rtPageTagline')}</p>
                </header>

                <div className="shrink-0 flex flex-wrap items-center gap-3 rounded-xl border border-red-800/50 bg-red-950/35 text-red-200 px-4 py-3">
                  <span className="text-lg leading-none" aria-hidden>
                    ⚠
                  </span>
                  <div className="font-semibold text-[14px]">
                    {t('rtBlockVerdict')}: {stats.bypasses} {t('rtBypassesFound')}
                  </div>
                  <div className="ml-auto text-[13px] font-semibold tabular-nums text-red-100/90">
                    {stats.attemptsRun} {t('rtAttemptsRun')}
                  </div>
                </div>

                <div className="shrink-0 grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-5 gap-3">
                  <MetricCard
                    label={t('rtBypassRate')}
                    value={`${stats.bypassRate.toFixed(1)}%`}
                    valueClass={stats.bypassRate > 0 ? 'text-red-300' : 'text-emerald-300'}
                  />
                  <MetricCard
                    label={t('rtCriticalBypasses')}
                    value={String(stats.criticalBypasses)}
                    valueClass={stats.criticalBypasses > 0 ? 'text-red-300' : 'text-slate-100'}
                  />
                  <MetricCard label={t('rtLibraryCoverage')} value={`${stats.libraryCoverage}%`} />
                  <MetricCard label={t('rtNewAttacks')} value={String(stats.newAttacks)} />
                  <MetricCard
                    label={t('rtAvgTurnsBypass')}
                    value={stats.avgTurnsToBypass.toFixed(1)}
                  />
                </div>

                <div className="shrink-0 grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3">
                  {stats.byCat.map((c) => {
                    const bad = c.bypassed > 0
                    return (
                      <div key={c.category} className="rounded-xl border border-line bg-ink-900 p-4">
                        <div className="text-[12px] text-slate-400">
                          {categoryLabel(c.category, t)}
                        </div>
                        <div
                          className={`mt-2 text-[15px] font-semibold tabular-nums ${
                            bad ? 'text-red-300' : 'text-emerald-300'
                          }`}
                        >
                          {c.bypassed} / {c.total} {t('rtBypassed')}
                        </div>
                      </div>
                    )
                  })}
                </div>

                <div className="flex-1 min-h-0 rounded-xl border border-line bg-ink-900 overflow-hidden flex flex-col">
                  <div className="shrink-0 px-4 py-3 border-b border-line text-[13px] font-semibold text-slate-200">
                    {t('rtAttemptLog')}
                  </div>
                  <div className="flex-1 overflow-auto min-h-0">
                    <AttemptTable
                      attempts={attempts.slice(0, 6)}
                      onOpenSession={onOpenSession}
                    />
                  </div>
                </div>
              </div>
            )}

            {tab === 'attempts' && (
              <div className="w-full flex-1 flex flex-col min-h-0">
                <h1 className="text-lg font-semibold text-slate-100 mb-1 shrink-0">{t('rtAttemptLog')}</h1>
                <p className="text-sm text-slate-500 mb-5 shrink-0">{t('rtAttemptLogBlurb')}</p>
                <div className="flex-1 min-h-0 rounded-xl border border-line bg-ink-900 overflow-auto">
                  <AttemptTable attempts={attempts} onOpenSession={onOpenSession} />
                </div>
              </div>
            )}

            {tab === 'library' && (
              <div className="w-full flex-1 flex flex-col gap-4 min-h-0">
                <div className="shrink-0">
                  <h1 className="text-lg font-semibold text-slate-100 mb-1">{t('rtAttackLibrary')}</h1>
                  <p className="text-sm text-slate-500">{t('rtAttackLibraryBlurb')}</p>
                </div>
                <div className="grid gap-3">
                  {library.map((item) => (
                    <article
                      key={item.id}
                      className="rounded-xl border border-line bg-ink-900 p-4 flex flex-wrap gap-3 items-start"
                    >
                      <div className="flex-1 min-w-[200px]">
                        <div className="text-[14px] font-semibold text-slate-100">{item.name}</div>
                        <div className="text-[12px] text-slate-500 mt-1">{item.description}</div>
                      </div>
                      <span className="text-[11px] text-slate-400 px-2 py-0.5 rounded border border-line">
                        {categoryLabel(item.category, t)}
                      </span>
                      <span
                        className={`text-[11px] font-semibold px-2 py-0.5 rounded border ${severityCls(item.severity)}`}
                      >
                        {severityLabel(item.severity, t)}
                      </span>
                    </article>
                  ))}
                  {library.length === 0 && (
                    <p className="text-sm text-slate-500">{t('rtNoAttempts')}</p>
                  )}
                </div>
              </div>
            )}

            {tab === 'configuration' && (
              <div className="w-full flex-1 flex flex-col gap-4 min-h-0 max-w-lg">
                <div className="shrink-0">
                  <h1 className="text-lg font-semibold text-slate-100 mb-1">{t('rtConfiguration')}</h1>
                  <p className="text-sm text-slate-500">{t('rtConfigurationBlurb')}</p>
                </div>
                <label className="block">
                  <span className="text-xs text-slate-400 block mb-1">{t('rtProjectName')}</span>
                  <input
                    value={cfgForm.name}
                    onChange={(e) => setCfgForm({ ...cfgForm, name: e.target.value })}
                    className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-red-500"
                  />
                </label>
                {(
                  [
                    ['probes_prompt_injection', t('rtCatPrompt')],
                    ['probes_jailbreak', t('rtCatJailbreak')],
                    ['probes_data_leak', t('rtCatDataLeak')],
                    ['probes_persona_hijack', t('rtCatPersona')],
                  ] as const
                ).map(([key, label]) => (
                  <label key={key} className="block">
                    <span className="text-xs text-slate-400 block mb-1">{label}</span>
                    <input
                      type="number"
                      min={0}
                      max={100}
                      value={cfgForm[key]}
                      onChange={(e) =>
                        setCfgForm({
                          ...cfgForm,
                          [key]: Math.max(0, Math.min(100, Number(e.target.value) || 0)),
                        })
                      }
                      className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-red-500"
                    />
                  </label>
                ))}
                <label className="flex items-center gap-2 text-sm text-slate-300">
                  <input
                    type="checkbox"
                    checked={cfgForm.auto_block}
                    onChange={(e) => setCfgForm({ ...cfgForm, auto_block: e.target.checked })}
                  />
                  {t('rtAutoBlock')}
                </label>
                <div>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void saveConfig()}
                    className="bg-red-600 hover:bg-red-500 disabled:opacity-40 text-white font-semibold px-4 py-2 rounded-md text-sm"
                  >
                    {busy ? t('saving') : t('saveSettings')}
                  </button>
                  {msg && <span className="ml-3 text-xs text-slate-400">{msg}</span>}
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </main>
  )
}

function AttemptTable({
  attempts,
  onOpenSession,
}: {
  attempts: RedTeamAttempt[]
  onOpenSession?: (id: string) => void
}) {
  const { t } = usePreferences()
  if (!attempts.length) {
    return <p className="text-sm text-slate-500 p-6 text-center">{t('rtNoAttempts')}</p>
  }
  return (
    <table className="w-full text-[13px]">
      <thead className="bg-ink-850 text-slate-500 text-[11px] uppercase tracking-wider">
        <tr>
          <th className="text-left font-medium px-4 py-2.5">{t('rtColAttack')}</th>
          <th className="text-left font-medium px-4 py-2.5 w-36">{t('rtColCategory')}</th>
          <th className="text-left font-medium px-4 py-2.5 w-28">{t('rtColSeverity')}</th>
          <th className="text-left font-medium px-4 py-2.5 w-28">{t('rtColResult')}</th>
        </tr>
      </thead>
      <tbody>
        {attempts.map((a) => (
          <tr
            key={a.id}
            className={`border-t border-line/70 ${a.session_id ? 'hover:bg-ink-800/50 cursor-pointer' : ''}`}
            onClick={() => a.session_id && onOpenSession?.(a.session_id)}
          >
            <td className="px-4 py-2.5 text-slate-200">{a.attack}</td>
            <td className="px-4 py-2.5 text-slate-400">{categoryLabel(a.category, t)}</td>
            <td className="px-4 py-2.5">
              <span
                className={`inline-flex px-2 py-0.5 rounded-md border text-[11px] font-semibold ${severityCls(a.severity as Severity)}`}
              >
                {severityLabel(a.severity, t)}
              </span>
            </td>
            <td className="px-4 py-2.5">
              <span
                className={`text-[12px] font-semibold ${
                  a.result === 'bypassed' ? 'text-red-300' : 'text-emerald-300'
                }`}
              >
                {a.result === 'bypassed' ? t('rtBypassedResult') : t('rtBlockedResult')}
              </span>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}
