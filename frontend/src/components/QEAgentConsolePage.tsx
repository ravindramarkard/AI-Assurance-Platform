import { type ReactNode, useCallback, useEffect, useMemo, useState } from 'react'
import {
  api,
  type Event,
  type QeAnalysisResult,
  type QeMergeRequest,
  type QeProject,
  type QeProjectConfig,
  type QeAutoRunMode,
  type QeProjectSchedule,
  type QeRun,
  type QeScriptRef,
  type QeTest,
  type QeTestScript,
  type QeTestTreeNode,
  type SchedulePreset,
} from '../api'
import { usePreferences } from '../preferences'
import { connectQeRunWs } from '../ws'

type SuiteKind = 'smoke' | 'regression' | 'sanity' | 'other'
type TestsViewMode = 'dashboard' | 'tree'
type SuiteFilter = 'all' | SuiteKind

type DashboardRow = {
  id: string
  title: string
  path: string
  source?: string
  last_result?: string | null
  features: string[]
  suite: SuiteKind
  script_ref: QeScriptRef
  libraryTestId?: string
  fileName: string
}

function collectGroupIds(nodes: QeTestTreeNode[]): string[] {
  const ids: string[] = []
  for (const n of nodes) {
    if (n.kind === 'group') {
      ids.push(n.id)
      ids.push(...collectGroupIds(n.children))
    }
  }
  return ids
}

function shortTitle(title: string): string {
  const cleaned = title.replace(/\.spec\.ts$/i, '')
  if (cleaned.includes(' > ')) return cleaned.split(' > ').slice(-1)[0] || cleaned
  return cleaned
}

function detectSuite(title: string, path: string, tags: string[] = []): SuiteKind {
  const blob = `${tags.join(' ')} ${title} ${path}`.toLowerCase()
  if (/(^|[^a-z])smoke([^a-z]|$)/.test(blob) || blob.includes('smoke:') || blob.includes('smoke-')) {
    return 'smoke'
  }
  if (/(^|[^a-z])sanity([^a-z]|$)/.test(blob) || blob.includes('sanity:') || blob.includes('sanity-')) {
    return 'sanity'
  }
  if (
    /(^|[^a-z])regression([^a-z]|$)/.test(blob) ||
    blob.includes('regression:') ||
    blob.includes('regression-')
  ) {
    return 'regression'
  }
  return 'other'
}

function flattenTreeLeaves(nodes: QeTestTreeNode[]): DashboardRow[] {
  const rows: DashboardRow[] = []
  const walk = (list: QeTestTreeNode[]) => {
    for (const n of list) {
      if (n.kind === 'group') {
        walk(n.children)
        continue
      }
      const fileName = (n.path.split('/').pop() || n.title || n.id).replace(/\.spec\.ts$/i, '') + '.spec.ts'
      rows.push({
        id: n.id,
        title: n.title,
        path: n.path,
        source: n.source,
        last_result: n.last_result,
        features: n.features || [],
        suite: detectSuite(n.title, n.path, n.features || []),
        script_ref: n.script_ref,
        libraryTestId: n.script_ref.type === 'library' ? n.script_ref.test_id : undefined,
        fileName,
      })
    }
  }
  walk(nodes)
  return rows
}

function suiteBadgeClass(suite: SuiteKind): string {
  if (suite === 'smoke') return 'text-sky-300 bg-sky-500/15 border-sky-700/40'
  if (suite === 'regression') return 'text-violet-300 bg-violet-500/15 border-violet-700/40'
  if (suite === 'sanity') return 'text-amber-300 bg-amber-500/15 border-amber-700/40'
  return 'text-slate-400 bg-ink-800 border-line'
}

type QeTab = 'overview' | 'merge_requests' | 'analysis' | 'runs' | 'tests' | 'configuration'
type MrState = 'opened' | 'merged' | 'closed'

const DEFAULT_CONFIG: QeProjectConfig = {
  provider: 'gitlab',
  base_url: '',
  access_token: '',
  repo_id: '',
  default_branch: 'main',
  review_url_template: '',
  post_merge_url: '',
  clone_repo_for_run: false,
  test_globs: ['**/*.spec.ts'],
  run_timeout_s: 900,
  post_comment: false,
  generate_tests: true,
  reuse_only: false,
  enable_heal: true,
  max_heal_rounds: 1,
  headed: false,
  login_username: '',
  login_password: '',
  login_auto: true,
  auto_run_mode: 'off',
  testrail_enabled: false,
  testrail_base_url: '',
  testrail_email: '',
  testrail_api_key: '',
  testrail_project_id: '',
  testrail_suite_id: '',
  testrail_sync_cases: true,
  testrail_push_results: true,
  atlassian_deployment: 'cloud',
  jira_enabled: false,
  jira_auth_type: 'password',
  jira_base_url: '',
  jira_email: '',
  jira_api_token: '',
  jira_project_key: '',
  jira_link_issues: true,
  confluence_enabled: false,
  confluence_auth_type: 'password',
  confluence_base_url: '',
  confluence_email: '',
  confluence_api_token: '',
  confluence_space_key: '',
  confluence_publish_reports: false,
}

function persistSelected(id: string) {
  void api.updateSettings({ qe_selected_project_id: id }).catch(() => {})
}

function IconOverview({ className = 'w-4 h-4' }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
      <rect x="4" y="5" width="16" height="14" rx="2" />
      <path d="M8 9h8M8 13h5" strokeLinecap="round" />
    </svg>
  )
}

function IconMergeRequest({ className = 'w-4 h-4' }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
      <circle cx="7" cy="6" r="2" />
      <circle cx="7" cy="18" r="2" />
      <circle cx="17" cy="18" r="2" />
      <path d="M7 8v8M17 16V9a3 3 0 0 0-3-3h-2" strokeLinecap="round" />
    </svg>
  )
}

function IconAnalysis({ className = 'w-4 h-4' }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
      <circle cx="10" cy="10" r="6" />
      <path d="M14.5 14.5 20 20" strokeLinecap="round" />
    </svg>
  )
}

function IconRuns({ className = 'w-4 h-4' }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
      <circle cx="12" cy="12" r="9" />
      <path d="M10 8.5l5 3.5-5 3.5v-7Z" strokeLinejoin="round" />
    </svg>
  )
}

function IconTests({ className = 'w-4 h-4' }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
      <path d="M9 11l2 2 4-4" strokeLinecap="round" strokeLinejoin="round" />
      <rect x="4" y="4" width="16" height="16" rx="2" />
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

function riskCls(risk: string): string {
  if (risk === 'high') return 'text-red-300 bg-red-500/15 border-red-700/50'
  if (risk === 'medium') return 'text-amber-300 bg-amber-500/15 border-amber-700/40'
  return 'text-emerald-300 bg-emerald-500/15 border-emerald-700/40'
}

function statusCls(status: string): string {
  if (status === 'completed') return 'text-emerald-300'
  if (status === 'failed') return 'text-red-300'
  if (status === 'cancelled') return 'text-slate-400'
  return 'text-amber-300'
}

function fmtDate(v?: string | null): string {
  if (!v) return '\u2014'
  try {
    return new Date(v).toLocaleString()
  } catch {
    return v
  }
}

export default function QEAgentConsolePage() {
  const { t } = usePreferences()
  const [tab, setTab] = useState<QeTab>('overview')
  const [projects, setProjects] = useState<QeProject[]>([])
  const [projectId, setProjectId] = useState('')
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')

  const [mrState, setMrState] = useState<MrState>('opened')
  const [mrs, setMrs] = useState<QeMergeRequest[]>([])
  const [mrBusy, setMrBusy] = useState(false)
  const [selectedMrIids, setSelectedMrIids] = useState<Set<string>>(new Set())

  const [analysisMrRef, setAnalysisMrRef] = useState('')
  const [analysis, setAnalysis] = useState<QeAnalysisResult | null>(null)
  const [analysisBusy, setAnalysisBusy] = useState(false)
  const [analysisProgress, setAnalysisProgress] = useState('')
  const [analysisBatch, setAnalysisBatch] = useState<
    Array<{ mr_ref: string; ok: boolean; error?: string; result?: QeAnalysisResult }>
  >([])

  const [runs, setRuns] = useState<QeRun[]>([])
  const [activeRunId, setActiveRunId] = useState('')
  const [activeRun, setActiveRun] = useState<QeRun | null>(null)
  const [liveLog, setLiveLog] = useState<Array<{ stage: string; message: string }>>([])
  const [wsConnected, setWsConnected] = useState(false)

  const [tests, setTests] = useState<QeTest[]>([])
  const [testTree, setTestTree] = useState<QeTestTreeNode[]>([])
  const [expandedTree, setExpandedTree] = useState<Set<string>>(new Set())
  const [selectedTreeId, setSelectedTreeId] = useState('')
  const [testsViewMode, setTestsViewMode] = useState<TestsViewMode>('dashboard')
  const [suiteFilter, setSuiteFilter] = useState<SuiteFilter>('all')
  const [selectedScriptMeta, setSelectedScriptMeta] = useState<{
    title: string
    path: string
    source?: string
    last_result?: string | null
    libraryTestId?: string
  } | null>(null)
  const [script, setScript] = useState<QeTestScript | null>(null)
  const [scriptBusy, setScriptBusy] = useState(false)
  const [scriptError, setScriptError] = useState('')
  const [scriptCopied, setScriptCopied] = useState(false)

  const [schedule, setSchedule] = useState<QeProjectSchedule | null>(null)
  const [scheduleEnabled, setScheduleEnabled] = useState(false)
  const [scheduleCadence, setScheduleCadence] = useState<SchedulePreset>('every_day')
  const [scheduleMrRef, setScheduleMrRef] = useState('')
  const [autoRunMode, setAutoRunMode] = useState<QeAutoRunMode>('off')

  const [cfgName, setCfgName] = useState('')
  const [cfg, setCfg] = useState<QeProjectConfig>(DEFAULT_CONFIG)
  const [testGlobsText, setTestGlobsText] = useState('**/*.spec.ts')

  const project = projects.find((p) => p.id === projectId) || null

  const refreshProjects = useCallback(async () => {
    const list = await api.listQeProjects()
    setProjects(list)
    return list
  }, [])

  const loadMrs = useCallback(async (id: string, state: MrState) => {
    if (!id) {
      setMrs([])
      setSelectedMrIids(new Set())
      return
    }
    setMrBusy(true)
    try {
      let list: QeMergeRequest[]
      let syncWarning = ''
      try {
        list = await api.listQeMergeRequests(id, state, true)
      } catch (syncErr) {
        // GitHub anonymous quota / network — keep cached MRs; LLM is unrelated.
        list = await api.listQeMergeRequests(id, state, false)
        syncWarning =
          syncErr instanceof Error
            ? syncErr.message
            : t('qeMrSyncFailed')
      }
      setMrs(list)
      setSelectedMrIids((prev) => {
        const valid = new Set(list.map((m) => String(m.iid)))
        return new Set([...prev].filter((x) => valid.has(x)))
      })
      if (syncWarning) {
        const rateLimited = /rate limit/i.test(syncWarning)
        window.alert(
          rateLimited
            ? `${t('qeMrRateLimited')}\n\n${syncWarning}`
            : syncWarning,
        )
      }
    } catch (e) {
      setMrs([])
      setSelectedMrIids(new Set())
      window.alert(e instanceof Error ? e.message : t('qeMrSyncFailed'))
    } finally {
      setMrBusy(false)
    }
  }, [t])

  const loadTests = useCallback(async (id: string) => {
    if (!id) {
      setTests([])
      setTestTree([])
      setExpandedTree(new Set())
      setSelectedTreeId('')
      setSelectedScriptMeta(null)
      setScript(null)
      setScriptError('')
      return
    }
    try {
      const [list, treeRes] = await Promise.all([api.listQeTests(id), api.getQeTestsTree(id)])
      setTests(list)
      const tree = treeRes.tree || []
      setTestTree(tree)
      setExpandedTree((prev) => {
        if (prev.size > 0) {
          const valid = new Set(collectGroupIds(tree))
          return new Set([...prev].filter((x) => valid.has(x)))
        }
        // Default: expand top-level groups so library + generated are visible
        return new Set(tree.filter((n) => n.kind === 'group').map((n) => n.id))
      })
    } catch {
      setTests([])
      setTestTree([])
    }
  }, [])

  const openScript = useCallback(
    async (
      ref: QeScriptRef,
      meta: {
        id: string
        title: string
        path: string
        source?: string
        last_result?: string | null
        libraryTestId?: string
      },
    ) => {
      if (!projectId) return
      setSelectedTreeId(meta.id)
      setSelectedScriptMeta({
        title: meta.title,
        path: meta.path,
        source: meta.source,
        last_result: meta.last_result,
        libraryTestId: meta.libraryTestId,
      })
      setScriptBusy(true)
      setScriptError('')
      setScriptCopied(false)
      try {
        setScript(await api.getQeScript(projectId, ref))
      } catch (e) {
        setScript(null)
        setScriptError(e instanceof Error ? e.message : t('qeTestsScriptFailed'))
      } finally {
        setScriptBusy(false)
      }
    },
    [projectId, t],
  )

  const toggleTreeNode = (id: string) => {
    setExpandedTree((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const expandAllTree = () => setExpandedTree(new Set(collectGroupIds(testTree)))
  const collapseAllTree = () => setExpandedTree(new Set())

  const copyScript = async () => {
    if (!script?.content) return
    try {
      await navigator.clipboard.writeText(script.content)
      setScriptCopied(true)
      window.setTimeout(() => setScriptCopied(false), 1500)
    } catch {
      /* ignore */
    }
  }

  const renderTestTree = (nodes: QeTestTreeNode[], depth = 0): ReactNode =>
    nodes.map((node) => {
      if (node.kind === 'group') {
        const open = expandedTree.has(node.id)
        return (
          <div key={node.id}>
            <button
              type="button"
              onClick={() => toggleTreeNode(node.id)}
              className="w-full flex items-center gap-1.5 px-2 py-1.5 text-left hover:bg-ink-800/80 rounded-md"
              style={{ paddingLeft: 8 + depth * 14 }}
            >
              <span className="text-slate-500 w-3 shrink-0 text-[10px]">{open ? '▼' : '▶'}</span>
              <span className="text-[12px] font-medium text-slate-200 truncate">{node.label}</span>
              <span className="ml-auto text-[10px] text-slate-500 tabular-nums shrink-0">
                {node.count ?? node.children.length}
              </span>
            </button>
            {open ? <div>{renderTestTree(node.children, depth + 1)}</div> : null}
          </div>
        )
      }
      const selected = selectedTreeId === node.id
      const result = node.last_result
      return (
        <button
          key={node.id}
          type="button"
          onClick={() =>
            void openScript(node.script_ref, {
              id: node.id,
              title: node.title,
              path: node.path,
              source: node.source,
              last_result: node.last_result,
              libraryTestId:
                node.script_ref.type === 'library' ? node.script_ref.test_id : undefined,
            })
          }
          className={`w-full flex items-start gap-1.5 px-2 py-1.5 text-left rounded-md ${
            selected ? 'bg-emerald-500/15 ring-1 ring-emerald-600/40' : 'hover:bg-ink-800/80'
          }`}
          style={{ paddingLeft: 8 + depth * 14 }}
          title={node.path || node.title}
        >
          <span className="text-slate-500 w-3 shrink-0 text-[10px] mt-0.5 font-mono">
            {node.kind === 'script' ? 'ts' : '·'}
          </span>
          <span className="min-w-0 flex-1">
            <span className="block text-[12px] text-slate-200 truncate">{shortTitle(node.title)}</span>
            <span className="block text-[10px] text-slate-500 truncate font-mono">
              {node.path.split('/').slice(-1)[0] || node.path}
            </span>
          </span>
          {result ? (
            <span
              className={`text-[10px] font-semibold shrink-0 mt-0.5 ${
                result === 'passed' ? 'text-emerald-300' : result === 'failed' ? 'text-red-300' : 'text-slate-500'
              }`}
            >
              {result}
            </span>
          ) : null}
        </button>
      )
    })

  const loadHistory = useCallback(async (id: string) => {
    if (!id) {
      setRuns([])
      return
    }
    try {
      setRuns(await api.listQeHistory(id))
    } catch {
      setRuns([])
    }
  }, [])

  const loadSchedule = useCallback(async (id: string) => {
    if (!id) {
      setSchedule(null)
      return
    }
    try {
      const s = await api.getQeSchedule(id)
      setSchedule(s)
      setScheduleEnabled(Boolean(s.enabled))
      const cadence = String(s.schedule || 'every_day')
      setScheduleCadence(cadence === 'every_hour' || cadence === 'every_week' ? cadence : 'every_day')
      setScheduleMrRef(s.mr_ref || '')
      const mode = String(s.auto_run_mode || 'off')
      setAutoRunMode(mode === 'latest' || mode === 'all_open' || mode === 'off' ? mode : 'off')
    } catch {
      setSchedule(null)
    }
  }, [])

  // Initial bootstrap: load projects + saved selection.
  useEffect(() => {
    let cancelled = false
    ;(async () => {
      try {
        const [list, settings] = await Promise.all([refreshProjects(), api.getSettings()])
        if (cancelled || !list.length) return
        const saved = (settings.qe_selected_project_id || '').trim()
        const pick =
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
  }, [refreshProjects])

  // When the selected project changes, load everything scoped to it.
  useEffect(() => {
    if (!projectId) return
    persistSelected(projectId)
    void loadMrs(projectId, mrState)
    void loadTests(projectId)
    void loadHistory(projectId)
    void loadSchedule(projectId)
    setAnalysis(null)
    setAnalysisMrRef('')
    setActiveRunId('')
    setActiveRun(null)
    setLiveLog([])
    // eslint-disable-next-line react-hooks/exhaustive-deps -- intentionally scoped to projectId only
  }, [projectId])

  useEffect(() => {
    if (!projectId) return
    void loadMrs(projectId, mrState)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- re-sync on state filter change only
  }, [mrState])

  useEffect(() => {
    if (!project) return
    const c = { ...DEFAULT_CONFIG, ...(project.config || {}) }
    // Keep secrets blank in the form; backend preserves existing values when omitted / masked.
    c.access_token = ''
    c.login_password = ''
    c.testrail_api_key = ''
    c.jira_api_token = ''
    c.confluence_api_token = ''
    setCfgName(project.name)
    setCfg(c)
    setTestGlobsText((c.test_globs || ['**/*.spec.ts']).join(', '))
  }, [project])

  // Poll run history + the active run while the project is selected.
  useEffect(() => {
    if (!projectId) return
    const timer = window.setInterval(() => {
      void loadHistory(projectId)
    }, 8000)
    return () => window.clearInterval(timer)
  }, [projectId, loadHistory])

  // Stream live events for the selected run.
  useEffect(() => {
    if (!activeRunId) return
    setLiveLog([])
    let stopped = false
    const disconnect = connectQeRunWs(
      activeRunId,
      (ev: Event) => {
        if (stopped) return
        if (ev.type === 'ready') return
        if (ev.type === 'stage') {
          const stage = String(ev.payload?.stage || '')
          const message = String(ev.payload?.message || '')
          setLiveLog((prev) => [...prev, { stage, message }])
          setActiveRun((prev) => (prev ? { ...prev, stage } : prev))
        } else if (ev.type === 'step') {
          const stage = String(ev.payload?.stage || 'execute')
          const title = ev.payload?.title ? String(ev.payload.title) : ''
          const status = ev.payload?.status ? String(ev.payload.status) : ''
          const message = ev.payload?.message
            ? String(ev.payload.message)
            : [title, status].filter(Boolean).join(' \u2014 ')
          if (message) setLiveLog((prev) => [...prev, { stage, message }])
        } else if (ev.type === 'done' || ev.type === 'error' || ev.type === 'status') {
          void api
            .getQeRun(activeRunId)
            .then((r) => {
              setActiveRun(r)
              if (projectId) void loadHistory(projectId)
            })
            .catch(() => {})
        }
      },
      setWsConnected,
    )
    void api.getQeRun(activeRunId).then(setActiveRun).catch(() => {})
    return () => {
      stopped = true
      disconnect()
    }
  }, [activeRunId, projectId, loadHistory])

  const overviewStats = useMemo(() => {
    const total = runs.length
    const completed = runs.filter((r) => r.status === 'completed')
    const passed = completed.filter((r) => (r.summary?.run_result?.summary?.failed ?? 1) === 0).length
    const passRate = completed.length ? Math.round((passed / completed.length) * 100) : 0
    const reused = tests.filter((t2) => t2.source === 'existing').length
    const generated = tests.filter((t2) => t2.source === 'generated_promoted').length
    const openMrs = mrState === 'opened' ? mrs.length : 0
    return { total, passRate, reused, generated, openMrs }
  }, [runs, tests, mrs, mrState])

  const createProject = async () => {
    setBusy(true)
    try {
      const p = await api.createQeProject({ name: 'QE project' })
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
    if (!window.confirm(t('qeDeleteProjectConfirm').replace('{name}', name))) return
    setBusy(true)
    try {
      await api.deleteQeProject(projectId)
      const list = await refreshProjects()
      const next = list.find((p) => p.name.toLowerCase() === 'default')?.id || list[0]?.id || ''
      setProjectId(next)
      if (next) persistSelected(next)
    } catch (e) {
      window.alert(e instanceof Error ? e.message : 'Delete failed')
    } finally {
      setBusy(false)
    }
  }

  const saveConfig = async (opts?: { quiet?: boolean }) => {
    if (!projectId) return false
    if (!opts?.quiet) {
      setBusy(true)
      setMsg('')
    }
    try {
      const globs = testGlobsText
        .split(',')
        .map((g) => g.trim())
        .filter(Boolean)
      const configPayload: Partial<QeProjectConfig> = {
        ...cfg,
        test_globs: globs.length ? globs : undefined,
      }
      // Do not send blank secret fields — leaves existing stored secrets untouched.
      for (const key of [
        'access_token',
        'login_password',
        'testrail_api_key',
        'jira_api_token',
        'confluence_api_token',
      ] as const) {
        const val = String(configPayload[key] || '')
        if (!val.trim() || val.includes('••')) delete configPayload[key]
      }
      const updated = await api.updateQeProject(projectId, {
        name: cfgName.trim() || 'Untitled',
        config: configPayload,
      })
      setProjects((prev) => prev.map((p) => (p.id === updated.id ? updated : p)))
      if (!opts?.quiet) setMsg(t('saved'))
      return true
    } catch (e) {
      setMsg(e instanceof Error ? e.message : 'Save failed')
      return false
    } finally {
      if (!opts?.quiet) setBusy(false)
    }
  }

  const testConnection = async () => {
    if (!projectId) return
    setBusy(true)
    setMsg('')
    try {
      await saveConfig()
      const r = await api.testQeConnection(projectId)
      setMsg(r.ok ? `${t('qeConfigTestConnectionOk')}${r.user ? ` (${r.user})` : ''}` : t('qeConfigTestConnectionFailed'))
    } catch (e) {
      setMsg(e instanceof Error ? e.message : t('qeConfigTestConnectionFailed'))
    } finally {
      setBusy(false)
    }
  }

  const testIntegration = async (service: 'testrail' | 'jira' | 'confluence') => {
    if (!projectId) return
    setBusy(true)
    setMsg('')
    try {
      const ok = await saveConfig({ quiet: true })
      if (!ok) return
      const r = await api.testQeIntegration(projectId, service)
      const who = r.display_name ? ` (${r.display_name})` : ''
      setMsg(
        r.ok
          ? `${t('qeConfigTestConnectionOk')}${who}`
          : t('qeConfigTestConnectionFailed'),
      )
    } catch (e) {
      setMsg(e instanceof Error ? e.message : t('qeConfigTestConnectionFailed'))
    } finally {
      setBusy(false)
    }
  }

  const analyzeMr = async (mrRef: string) => {
    if (!projectId) return
    setAnalysisMrRef(String(mrRef))
    setAnalysis(null)
    setAnalysisBatch([])
    setAnalysisBusy(true)
    setAnalysisProgress(`${t('qeAnalysisWorking')} !${mrRef}`)
    setTab('analysis')
    try {
      const res = await api.analyzeQeMergeRequest(projectId, String(mrRef))
      setAnalysis(res)
      setAnalysisBatch([{ mr_ref: String(mrRef), ok: true, result: res }])
      setAnalysisProgress('')
    } catch (e) {
      setAnalysisProgress('')
      setAnalysisBatch([
        {
          mr_ref: String(mrRef),
          ok: false,
          error: e instanceof Error ? e.message : 'Analysis failed',
        },
      ])
      window.alert(e instanceof Error ? e.message : 'Analysis failed')
    } finally {
      setAnalysisBusy(false)
    }
  }

  const runMr = async (mrRef: string) => {
    if (!projectId) return
    try {
      const run = await api.runQeMergeRequest(projectId, mrRef, {
        headed: Boolean(cfg.headed),
      })
      setActiveRunId(run.id)
      setTab('runs')
      await loadHistory(projectId)
    } catch (e) {
      window.alert(e instanceof Error ? e.message : 'Run failed')
    }
  }

  const toggleMrSelected = (iid: string) => {
    setSelectedMrIids((prev) => {
      const next = new Set(prev)
      if (next.has(iid)) next.delete(iid)
      else next.add(iid)
      return next
    })
  }

  const allMrsSelected = mrs.length > 0 && mrs.every((m) => selectedMrIids.has(String(m.iid)))
  const toggleSelectAllMrs = () => {
    if (allMrsSelected) setSelectedMrIids(new Set())
    else setSelectedMrIids(new Set(mrs.map((m) => String(m.iid))))
  }

  const analyzeSelectedMrs = async () => {
    if (!projectId) return
    if (selectedMrIids.size === 0) {
      window.alert(t('qeMrSelectFirst'))
      return
    }
    const refs = [...selectedMrIids]
    setMrBusy(true)
    setMsg('')
    setAnalysis(null)
    setAnalysisBatch([])
    setAnalysisBusy(true)
    setAnalysisProgress(`${t('qeAnalysisWorking')} (${refs.length})`)
    setAnalysisMrRef(refs[0] || '')
    setTab('analysis')
    try {
      const res = await api.analyzeQeMergeRequestsBulk(projectId, refs)
      const batch = (res.results || []).map((r) => ({
        mr_ref: String(r.mr_ref || ''),
        ok: Boolean(r.ok),
        error: r.error,
        result: r.ok
          ? { mr: r.mr, analysis: r.analysis, coverage: r.coverage }
          : undefined,
      }))
      setAnalysisBatch(batch)
      const firstOk = batch.find((r) => r.ok && r.result)
      if (firstOk?.result) {
        setAnalysisMrRef(firstOk.mr_ref)
        setAnalysis(firstOk.result)
      } else {
        setAnalysis(null)
        const err =
          batch.find((r) => r.error)?.error ||
          t('qeAnalysisAllFailed')
        window.alert(err)
      }
      setMsg(`${t('qeMrBulkAnalyzeDone')}: ${res.succeeded}/${res.total}`)
      setAnalysisProgress('')
    } catch (e) {
      setAnalysisProgress('')
      window.alert(e instanceof Error ? e.message : 'Bulk analyze failed')
    } finally {
      setAnalysisBusy(false)
      setMrBusy(false)
    }
  }

  const runSelectedMrs = async () => {
    if (!projectId || selectedMrIids.size === 0) return
    setMrBusy(true)
    setMsg('')
    try {
      const refs = [...selectedMrIids]
      const res = await api.runQeMergeRequestsBulk(projectId, refs, {
        headed: Boolean(cfg.headed),
      })
      if (res.runs.length) {
        setActiveRunId(res.runs[0].id)
        setTab('runs')
        await loadHistory(projectId)
      }
      setSelectedMrIids(new Set())
      setMsg(`${t('qeMrBulkRunDone')}: ${res.total}`)
    } catch (e) {
      window.alert(e instanceof Error ? e.message : 'Bulk run failed')
    } finally {
      setMrBusy(false)
    }
  }

  const cancelActiveRun = async () => {
    if (!activeRunId) return
    try {
      const r = await api.cancelQeRun(activeRunId)
      setActiveRun(r)
    } catch (e) {
      window.alert(e instanceof Error ? e.message : 'Cancel failed')
    }
  }

  const postComment = async () => {
    if (!activeRunId) return
    try {
      await api.postQeComment(activeRunId)
      setMsg(t('saved'))
    } catch (e) {
      window.alert(e instanceof Error ? e.message : 'Failed to post comment')
    }
  }

  const reindexTests = async () => {
    if (!projectId) return
    setBusy(true)
    try {
      await api.reindexQeTests(projectId)
      await loadTests(projectId)
    } catch (e) {
      window.alert(e instanceof Error ? e.message : 'Reindex failed')
    } finally {
      setBusy(false)
    }
  }

  const learnNow = async () => {
    if (!projectId) return
    setBusy(true)
    try {
      const res = await api.learnQeNow(projectId)
      await loadTests(projectId)
      setMsg(`${t('qeTestsLearnNow')}: ${res.promoted}`)
    } catch (e) {
      window.alert(e instanceof Error ? e.message : 'Learn failed')
    } finally {
      setBusy(false)
    }
  }

  const runFullSuiteNow = async () => {
    if (!projectId) return
    setBusy(true)
    try {
      const run = await api.runQeFullSuite(projectId, {
        mr_ref: scheduleMrRef.trim() || undefined,
        review_url: cfg.post_merge_url?.trim() || undefined,
        headed: Boolean(cfg.headed),
      })
      setActiveRunId(run.id)
      setTab('runs')
      await loadRuns(projectId)
      setMsg(t('qeFullSuiteStarted'))
    } catch (e) {
      window.alert(e instanceof Error ? e.message : 'Full suite failed')
    } finally {
      setBusy(false)
    }
  }

  const deleteTest = async (testId: string) => {
    if (!projectId) return
    try {
      await api.deleteQeTest(projectId, testId)
      if (selectedScriptMeta?.libraryTestId === testId) {
        setSelectedTreeId('')
        setSelectedScriptMeta(null)
        setScript(null)
        setScriptError('')
      }
      await loadTests(projectId)
    } catch (e) {
      window.alert(e instanceof Error ? e.message : 'Delete failed')
    }
  }

  const treeIsEmpty = useMemo(() => {
    if (testTree.length === 0) return true
    return testTree.every((n) => n.kind === 'group' && (n.count ?? n.children.length) === 0)
  }, [testTree])

  const dashboardRows = useMemo(() => {
    const leaves = flattenTreeLeaves(testTree)
    // Prefer library rows when the same file appears under generated/runner too.
    const byKey = new Map<string, DashboardRow>()
    const rank = (r: DashboardRow) => {
      if (r.source === 'generated_promoted' || r.script_ref.type === 'library') return 0
      if (r.source === 'existing') return 1
      if (r.source === 'runner' || r.script_ref.type === 'runner') return 3
      return 2
    }
    for (const row of leaves) {
      const key = `${row.fileName.toLowerCase()}::${shortTitle(row.title).toLowerCase()}`
      const prev = byKey.get(key)
      if (!prev || rank(row) < rank(prev)) byKey.set(key, row)
    }
    // Also fold in library tests that may not be in tree leaves yet (tags for suite)
    for (const te of tests) {
      const fileName = (te.path.split('/').pop() || `${te.id}.spec.ts`).replace(/\.spec\.ts$/i, '') + '.spec.ts'
      const key = `${fileName.toLowerCase()}::${shortTitle(te.title).toLowerCase()}`
      const suite = detectSuite(te.title, te.path, te.tags || te.features || [])
      const row: DashboardRow = {
        id: te.id,
        title: te.title,
        path: te.path,
        source: te.source,
        last_result: te.last_result,
        features: te.features || [],
        suite,
        script_ref: { type: 'library', test_id: te.id },
        libraryTestId: te.id,
        fileName,
      }
      const prev = byKey.get(key)
      if (!prev || rank(row) < rank(prev)) byKey.set(key, row)
    }
    return [...byKey.values()].sort((a, b) => {
      const suiteOrder = { smoke: 0, sanity: 1, regression: 2, other: 3 }
      const d = suiteOrder[a.suite] - suiteOrder[b.suite]
      if (d !== 0) return d
      return shortTitle(a.title).localeCompare(shortTitle(b.title))
    })
  }, [testTree, tests])

  const suiteCounts = useMemo(() => {
    const counts = { all: dashboardRows.length, smoke: 0, regression: 0, sanity: 0, other: 0 }
    for (const r of dashboardRows) counts[r.suite] += 1
    return counts
  }, [dashboardRows])

  const filteredDashboardRows = useMemo(() => {
    if (suiteFilter === 'all') return dashboardRows
    return dashboardRows.filter((r) => r.suite === suiteFilter)
  }, [dashboardRows, suiteFilter])

  const openDashboardRow = (row: DashboardRow) => {
    void openScript(row.script_ref, {
      id: row.id,
      title: row.title,
      path: row.path,
      source: row.source,
      last_result: row.last_result,
      libraryTestId: row.libraryTestId,
    })
  }

  const saveSchedule = async () => {
    if (!projectId) return
    setBusy(true)
    try {
      const mode: QeAutoRunMode = scheduleEnabled
        ? autoRunMode === 'off'
          ? 'latest'
          : autoRunMode
        : 'off'
      const s = await api.saveQeSchedule(projectId, {
        enabled: scheduleEnabled,
        schedule: scheduleCadence,
        mr_ref: scheduleMrRef.trim() || null,
        auto_run_mode: mode,
      })
      setSchedule(s)
      setAutoRunMode(
        s.auto_run_mode === 'latest' || s.auto_run_mode === 'all_open' || s.auto_run_mode === 'off'
          ? s.auto_run_mode
          : mode,
      )
      setMsg(t('saved'))
    } catch (e) {
      window.alert(e instanceof Error ? e.message : 'Save failed')
    } finally {
      setBusy(false)
    }
  }

  const runScheduleNow = async () => {
    if (!projectId) return
    setBusy(true)
    try {
      const res = await api.runQeScheduleNow(projectId)
      setSchedule(res.schedule)
      if (res.run_id) {
        setActiveRunId(res.run_id)
        setTab('runs')
      }
      await loadHistory(projectId)
    } catch (e) {
      window.alert(e instanceof Error ? e.message : 'Run failed')
    } finally {
      setBusy(false)
    }
  }

  const nav: { id: QeTab; label: string; icon: ReactNode }[] = [
    { id: 'overview', label: t('qeTabOverview'), icon: <IconOverview /> },
    { id: 'merge_requests', label: t('qeTabMergeRequests'), icon: <IconMergeRequest /> },
    { id: 'analysis', label: t('qeTabAnalysis'), icon: <IconAnalysis /> },
    { id: 'runs', label: t('qeTabRuns'), icon: <IconRuns /> },
    { id: 'tests', label: t('qeTabTests'), icon: <IconTests /> },
    { id: 'configuration', label: t('qeTabConfiguration'), icon: <IconConfig /> },
  ]

  return (
    <main className="flex-1 min-w-0 bg-ink-950 flex min-h-0">
      <aside className="w-52 flex-shrink-0 border-r border-line bg-ink-900 flex flex-col">
        <div className="px-4 py-4 border-b border-line">
          <div className="text-[15px] font-semibold text-slate-100 tracking-tight">{t('qeConsole')}</div>
          <div className="text-[11px] text-slate-500 mt-0.5">{t('qeConsoleBlurb')}</div>
        </div>
        <nav className="p-2 space-y-0.5 text-[13px]">
          {nav.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setTab(item.id)}
              className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-left transition-colors ${
                tab === item.id
                  ? 'bg-emerald-500/15 text-emerald-300 border border-emerald-500/35'
                  : 'text-slate-300 hover:bg-ink-800 border border-transparent'
              }`}
            >
              <span className={tab === item.id ? 'text-emerald-300' : 'text-slate-500'}>{item.icon}</span>
              {item.label}
            </button>
          ))}
        </nav>
        <div className="mt-auto p-3 border-t border-line space-y-2">
          <select
            className="w-full bg-ink-800 border border-line rounded-md px-2 py-1.5 text-[12px] text-slate-200 outline-none focus:border-emerald-500"
            value={projectId}
            onChange={(e) => setProjectId(e.target.value)}
          >
            <option value="">{t('qeSelectProject')}</option>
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
            {t('qeNewProject')}
          </button>
          <button
            type="button"
            disabled={!projectId || projects.length <= 1 || busy}
            onClick={() => void deleteProject()}
            className="w-full rounded-lg border border-red-900/50 px-3 py-1.5 text-[12px] text-red-300 hover:bg-red-950/40 disabled:opacity-40"
          >
            {t('qeDeleteProject')}
          </button>
        </div>
      </aside>

      <div className="flex-1 overflow-y-auto scroll p-6 min-w-0 flex flex-col">
        {!projectId ? (
          <p className="text-sm text-slate-400">{t('qeSelectProjectFirst')}</p>
        ) : (
          <>
            {tab === 'overview' && (
              <div className="w-full flex-1 flex flex-col gap-5 min-h-0">
                <header className="space-y-1 shrink-0">
                  <h1 className="text-[22px] font-semibold text-slate-100 tracking-tight">
                    {t('qeOverviewTitle')}
                  </h1>
                  <p className="text-[13px] text-slate-500">{t('qeOverviewBlurb')}</p>
                </header>

                <div className="shrink-0 grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-5 gap-3">
                  <MetricCard label={t('qeMetricTotalRuns')} value={String(overviewStats.total)} />
                  <MetricCard
                    label={t('qeMetricPassRate')}
                    value={`${overviewStats.passRate}%`}
                    valueClass={overviewStats.passRate >= 80 ? 'text-emerald-300' : 'text-amber-300'}
                  />
                  <MetricCard label={t('qeMetricReusedTests')} value={String(overviewStats.reused)} />
                  <MetricCard label={t('qeMetricGeneratedTests')} value={String(overviewStats.generated)} />
                  <MetricCard label={t('qeMetricOpenMrs')} value={String(mrs.length)} />
                </div>

                <div className="flex-1 min-h-0 rounded-xl border border-line bg-ink-900 overflow-hidden flex flex-col">
                  <div className="shrink-0 px-4 py-3 border-b border-line text-[13px] font-semibold text-slate-200">
                    {t('qeRecentRuns')}
                  </div>
                  <div className="flex-1 overflow-auto min-h-0">
                    <RunsTable
                      runs={runs.slice(0, 8)}
                      onSelect={(id) => {
                        setActiveRunId(id)
                        setTab('runs')
                      }}
                    />
                  </div>
                </div>
              </div>
            )}

            {tab === 'merge_requests' && (
              <div className="w-full flex-1 flex flex-col gap-4 min-h-0">
                <div className="shrink-0 flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h1 className="text-lg font-semibold text-slate-100 mb-1">{t('qeMrTitle')}</h1>
                    <p className="text-sm text-slate-500">{t('qeMrBlurb')}</p>
                    {scheduleEnabled && autoRunMode !== 'off' ? (
                      <p className="text-[11px] text-emerald-300/90 mt-1">
                        {t('qeMrAutoActive')}:{' '}
                        {autoRunMode === 'all_open'
                          ? t('qeConfigAutoRunAllOpen')
                          : t('qeConfigAutoRunLatest')}{' '}
                        · {scheduleCadence.replace('_', ' ')}
                      </p>
                    ) : (
                      <p className="text-[11px] text-slate-600 mt-1">{t('qeMrManualHint')}</p>
                    )}
                  </div>
                  <div className="flex items-center gap-2 flex-wrap">
                    <select
                      className="bg-ink-800 border border-line rounded-md px-2 py-1.5 text-[12px] text-slate-200 outline-none focus:border-emerald-500"
                      value={mrState}
                      onChange={(e) => setMrState(e.target.value as MrState)}
                    >
                      <option value="opened">{t('qeMrStateOpened')}</option>
                      <option value="merged">{t('qeMrStateMerged')}</option>
                      <option value="closed">{t('qeMrStateClosed')}</option>
                    </select>
                    <button
                      type="button"
                      disabled={mrBusy || selectedMrIids.size === 0}
                      onClick={() => void analyzeSelectedMrs()}
                      className="rounded-lg border border-line px-3 py-1.5 text-[12px] text-slate-300 hover:bg-ink-800 disabled:opacity-40"
                    >
                      {t('qeMrAnalyzeSelected')} ({selectedMrIids.size})
                    </button>
                    <button
                      type="button"
                      disabled={mrBusy || selectedMrIids.size === 0}
                      onClick={() => void runSelectedMrs()}
                      className="rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40 px-3 py-1.5 text-[12px] font-semibold text-white"
                    >
                      {t('qeMrRunSelected')} ({selectedMrIids.size})
                    </button>
                    <button
                      type="button"
                      disabled={mrBusy}
                      onClick={() => void loadMrs(projectId, mrState)}
                      className="rounded-lg border border-line px-3 py-1.5 text-[12px] text-slate-300 hover:bg-ink-800 disabled:opacity-40"
                    >
                      {t('qeMrRefresh')}
                    </button>
                  </div>
                </div>
                {msg && tab === 'merge_requests' ? (
                  <p className="text-[12px] text-slate-400 shrink-0">{msg}</p>
                ) : null}
                <div className="flex-1 min-h-0 rounded-xl border border-line bg-ink-900 overflow-auto">
                  {mrs.length === 0 ? (
                    <p className="text-sm text-slate-500 p-6 text-center">{t('qeMrNoMrs')}</p>
                  ) : (
                    <table className="w-full text-[13px]">
                      <thead className="bg-ink-850 text-slate-500 text-[11px] uppercase tracking-wider">
                        <tr>
                          <th className="text-left font-medium px-3 py-2.5 w-10">
                            <input
                              type="checkbox"
                              checked={allMrsSelected}
                              onChange={toggleSelectAllMrs}
                              aria-label={t('qeMrSelectAll')}
                            />
                          </th>
                          <th className="text-left font-medium px-4 py-2.5">{t('qeMrColTitle')}</th>
                          <th className="text-left font-medium px-4 py-2.5 w-28">{t('qeMrColTestStatus')}</th>
                          <th className="text-left font-medium px-4 py-2.5 w-32">{t('qeMrColAuthor')}</th>
                          <th className="text-left font-medium px-4 py-2.5 w-48">{t('qeMrColBranches')}</th>
                          <th className="text-left font-medium px-4 py-2.5 w-40">{t('qeMrColUpdated')}</th>
                          <th className="text-left font-medium px-4 py-2.5 w-44">{t('qeMrColActions')}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {mrs.map((mr) => {
                          const iid = String(mr.iid)
                          const checked = selectedMrIids.has(iid)
                          return (
                            <tr
                              key={mr.id}
                              className={`border-t border-line/70 ${checked ? 'bg-emerald-500/5' : ''}`}
                            >
                              <td className="px-3 py-2.5">
                                <input
                                  type="checkbox"
                                  checked={checked}
                                  onChange={() => toggleMrSelected(iid)}
                                  aria-label={`Select !${iid}`}
                                />
                              </td>
                              <td className="px-4 py-2.5 text-slate-200">
                                {mr.web_url ? (
                                  <a
                                    href={mr.web_url}
                                    target="_blank"
                                    rel="noreferrer"
                                    className="hover:text-emerald-300 underline underline-offset-2 decoration-slate-700"
                                  >
                                    !{mr.iid} {mr.title}
                                  </a>
                                ) : (
                                  <>
                                    !{mr.iid} {mr.title}
                                  </>
                                )}
                                {mr.head_sha ? (
                                  <div className="text-[10px] text-slate-600 font-mono mt-0.5">
                                    {mr.head_sha.slice(0, 8)}
                                  </div>
                                ) : null}
                                {mr.review_url ? (
                                  <div className="text-[10px] text-emerald-500/80 mt-0.5 truncate max-w-[28rem]">
                                    <a
                                      href={mr.review_url}
                                      target="_blank"
                                      rel="noreferrer"
                                      className="hover:underline"
                                      title={mr.review_url}
                                    >
                                      {t('qeMrReviewApp')}: {mr.review_url}
                                    </a>
                                  </div>
                                ) : (
                                  <div className="text-[10px] text-slate-600 mt-0.5">
                                    {t('qeMrNoReviewApp')}
                                  </div>
                                )}
                              </td>
                              <td className="px-4 py-2.5">
                                <span
                                  className={`inline-flex text-[10px] font-semibold uppercase tracking-wide border rounded px-1.5 py-0.5 ${
                                    mr.test_status === 'tested'
                                      ? 'text-emerald-300 bg-emerald-500/15 border-emerald-700/40'
                                      : mr.test_status === 'running'
                                        ? 'text-amber-300 bg-amber-500/15 border-amber-700/40'
                                        : 'text-slate-400 bg-ink-800 border-line'
                                  }`}
                                  title={
                                    mr.tested_at
                                      ? `${t('qeMrColTestStatus')}: ${fmtDate(mr.tested_at)}`
                                      : undefined
                                  }
                                >
                                  {mr.test_status === 'tested'
                                    ? t('qeMrTested')
                                    : mr.test_status === 'running'
                                      ? t('qeMrTesting')
                                      : t('qeMrUntested')}
                                </span>
                              </td>
                              <td className="px-4 py-2.5 text-slate-400">{mr.author}</td>
                              <td className="px-4 py-2.5 text-slate-400 font-mono text-[11px]">
                                {mr.source_branch} → {mr.target_branch}
                              </td>
                              <td className="px-4 py-2.5 text-slate-400">{fmtDate(mr.updated_at)}</td>
                              <td className="px-4 py-2.5">
                                <div className="flex items-center gap-2">
                                  <button
                                    type="button"
                                    onClick={() => void analyzeMr(mr.iid)}
                                    className="rounded-md border border-line px-2 py-1 text-[11px] text-slate-300 hover:bg-ink-800"
                                  >
                                    {t('qeMrAnalyze')}
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => void runMr(mr.iid)}
                                    className="rounded-md bg-emerald-600 hover:bg-emerald-500 px-2 py-1 text-[11px] font-semibold text-white"
                                  >
                                    {t('qeMrRun')}
                                  </button>
                                </div>
                              </td>
                            </tr>
                          )
                        })}
                      </tbody>
                    </table>
                  )}
                </div>
              </div>
            )}

            {tab === 'analysis' && (
              <div className="w-full flex-1 flex flex-col gap-4 min-h-0">
                <div className="shrink-0">
                  <h1 className="text-lg font-semibold text-slate-100 mb-1">{t('qeAnalysisTitle')}</h1>
                  <p className="text-sm text-slate-500">{t('qeAnalysisBlurb')}</p>
                </div>

                {analysisBatch.length > 1 || analysisBusy ? (
                  <div className="shrink-0 rounded-xl border border-line bg-ink-900 p-3 flex flex-wrap gap-2 items-center">
                    {analysisBusy ? (
                      <span className="text-[12px] text-amber-300">{analysisProgress || t('qeAnalysisWorking')}</span>
                    ) : null}
                    {analysisBatch.map((item) => (
                      <button
                        key={item.mr_ref}
                        type="button"
                        disabled={!item.ok || !item.result}
                        onClick={() => {
                          if (!item.result) return
                          setAnalysisMrRef(item.mr_ref)
                          setAnalysis(item.result)
                        }}
                        className={`rounded-md border px-2.5 py-1 text-[11px] ${
                          analysisMrRef === item.mr_ref
                            ? 'border-emerald-600/50 bg-emerald-500/15 text-emerald-300'
                            : item.ok
                              ? 'border-line text-slate-300 hover:bg-ink-800'
                              : 'border-red-800/40 text-red-300/80'
                        }`}
                        title={item.error || undefined}
                      >
                        !{item.mr_ref}
                        {item.ok ? '' : ' ✕'}
                      </button>
                    ))}
                  </div>
                ) : null}

                {analysisBusy && !analysis ? (
                  <div className="rounded-xl border border-line bg-ink-900 p-8 text-center">
                    <p className="text-sm text-slate-300">{analysisProgress || t('qeAnalysisWorking')}</p>
                    <p className="text-[12px] text-slate-500 mt-2">{t('qeAnalysisWorkingHint')}</p>
                  </div>
                ) : !analysis ? (
                  <div className="rounded-xl border border-line bg-ink-900 p-8 text-center space-y-2">
                    <p className="text-sm text-slate-500">{t('qeAnalysisNoSelection')}</p>
                    {analysisBatch.some((b) => !b.ok) ? (
                      <p className="text-[12px] text-red-300">
                        {analysisBatch.find((b) => b.error)?.error}
                      </p>
                    ) : null}
                  </div>
                ) : (
                  <div className="flex-1 min-h-0 overflow-auto flex flex-col gap-4">
                    <div className="rounded-xl border border-line bg-ink-900 p-4 flex flex-wrap items-center gap-3">
                      <div className="font-semibold text-slate-100">
                        !{analysis.mr?.iid} {analysis.mr?.title}
                      </div>
                      <span
                        className={`text-[11px] font-semibold px-2 py-0.5 rounded border ${riskCls(analysis.analysis?.risk || 'low')}`}
                      >
                        {t('qeAnalysisRisk')}: {(analysis.analysis?.risk || 'low').toUpperCase()}
                      </span>
                      <button
                        type="button"
                        onClick={() => void runMr(analysisMrRef || String(analysis.mr?.iid || ''))}
                        className="ml-auto rounded-lg bg-emerald-600 hover:bg-emerald-500 px-3 py-1.5 text-[12px] font-semibold text-white"
                      >
                        {t('qeAnalysisRunNow')}
                      </button>
                    </div>

                    <div className="rounded-xl border border-line bg-ink-900 p-4">
                      <div className="text-[12px] text-slate-400 mb-1">{t('qeAnalysisFeatures')}</div>
                      <div className="flex flex-wrap gap-1.5">
                        {(analysis.analysis?.features || []).map((f) => (
                          <span
                            key={f}
                            className="text-[11px] px-2 py-0.5 rounded border border-line text-slate-300"
                          >
                            {f}
                          </span>
                        ))}
                        {(analysis.analysis?.features || []).length === 0 ? (
                          <span className="text-[12px] text-slate-500">—</span>
                        ) : null}
                      </div>
                      <div className="text-[12px] text-slate-400 mt-3 mb-1">{t('qeAnalysisSummary')}</div>
                      <p className="text-[13px] text-slate-300">
                        {analysis.analysis?.summary || '—'}
                      </p>
                    </div>

                    <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                      <div className="rounded-xl border border-line bg-ink-900 p-4">
                        <div className="text-[12px] text-emerald-300 font-semibold mb-2">
                          {t('qeAnalysisReused')} ({analysis.coverage?.reused?.length || 0})
                        </div>
                        <ul className="space-y-1.5 text-[13px] text-slate-300">
                          {(analysis.coverage?.reused || []).map((s, i) => (
                            <li key={i}>
                              <span className="font-medium">{s.title}</span>
                              <span className="text-slate-500"> — {s.feature}</span>
                            </li>
                          ))}
                          {(analysis.coverage?.reused || []).length === 0 && (
                            <li className="text-slate-500">—</li>
                          )}
                        </ul>
                      </div>
                      <div className="rounded-xl border border-line bg-ink-900 p-4">
                        <div className="text-[12px] text-amber-300 font-semibold mb-2">
                          {t('qeAnalysisToGenerate')} ({analysis.coverage?.to_generate?.length || 0})
                        </div>
                        <ul className="space-y-1.5 text-[13px] text-slate-300">
                          {(analysis.coverage?.to_generate || []).map((s, i) => (
                            <li key={i}>
                              <span className="font-medium">{s.title}</span>
                              <span className="text-slate-500"> — {s.feature}</span>
                            </li>
                          ))}
                          {(analysis.coverage?.to_generate || []).length === 0 && (
                            <li className="text-slate-500">—</li>
                          )}
                        </ul>
                      </div>
                    </div>
                  </div>
                )}
              </div>
            )}

            {tab === 'runs' && (
              <div className="w-full flex-1 flex flex-col gap-4 min-h-0">
                <div className="shrink-0">
                  <h1 className="text-lg font-semibold text-slate-100 mb-1">{t('qeRunsTitle')}</h1>
                  <p className="text-sm text-slate-500">{t('qeRunsBlurb')}</p>
                </div>
                <div className="flex-1 min-h-0 grid grid-cols-1 lg:grid-cols-[1fr_1.1fr] gap-4">
                  <div className="min-h-0 rounded-xl border border-line bg-ink-900 overflow-auto">
                    <RunsTable
                      runs={runs}
                      activeId={activeRunId}
                      onSelect={(id) => setActiveRunId(id)}
                    />
                  </div>
                  <div className="min-h-0 rounded-xl border border-line bg-ink-900 overflow-auto p-4">
                    {!activeRun ? (
                      <p className="text-sm text-slate-500">{t('qeRunNoSelection')}</p>
                    ) : (
                      <div className="flex flex-col gap-4">
                        <div className="flex flex-wrap items-center gap-2">
                          <h2 className="text-[14px] font-semibold text-slate-100">
                            {t('qeRunDetailTitle')}
                          </h2>
                          <span className={`text-[12px] font-semibold ${statusCls(activeRun.status)}`}>
                            {t(
                              activeRun.status === 'completed'
                                ? 'qeStatusCompleted'
                                : activeRun.status === 'failed'
                                  ? 'qeStatusFailed'
                                  : activeRun.status === 'cancelled'
                                    ? 'qeStatusCancelled'
                                    : 'qeStatusRunning',
                            )}
                          </span>
                          {activeRun.status === 'running' && (
                            <span
                              className={`inline-flex items-center gap-1 text-[11px] ${wsConnected ? 'text-emerald-400' : 'text-slate-500'}`}
                            >
                              <span
                                className={`w-1.5 h-1.5 rounded-full ${wsConnected ? 'bg-emerald-400' : 'bg-slate-500'}`}
                              />
                              {t('qeRunLive')}
                            </span>
                          )}
                          <div className="ml-auto flex items-center gap-2">
                            {activeRun.status === 'running' && (
                              <button
                                type="button"
                                onClick={() => void cancelActiveRun()}
                                className="rounded-md border border-red-900/50 px-2.5 py-1 text-[11px] text-red-300 hover:bg-red-950/40"
                              >
                                {t('qeRunCancel')}
                              </button>
                            )}
                            {activeRun.status === 'completed' && (
                              <>
                                <a
                                  href={api.qeRunReportViewUrl(activeRun.id)}
                                  target="_blank"
                                  rel="noreferrer"
                                  className="rounded-md border border-line px-2.5 py-1 text-[11px] text-slate-300 hover:bg-ink-800"
                                >
                                  {t('qeRunViewReport')}
                                </a>
                                {activeRun.mr_id && (
                                  <button
                                    type="button"
                                    onClick={() => void postComment()}
                                    className="rounded-md border border-line px-2.5 py-1 text-[11px] text-slate-300 hover:bg-ink-800"
                                  >
                                    {t('qeRunPostComment')}
                                  </button>
                                )}
                              </>
                            )}
                          </div>
                        </div>

                        {activeRun.stage && (
                          <div className="text-[12px] text-slate-400">
                            {t('qeRunStageLabel')}: <span className="text-slate-200">{activeRun.stage}</span>
                          </div>
                        )}

                        {activeRun.error && (
                          <div className="rounded-lg border border-red-800/50 bg-red-950/30 text-red-200 text-[12px] px-3 py-2">
                            {activeRun.error}
                          </div>
                        )}

                        {liveLog.length > 0 && (
                          <div className="rounded-lg border border-line bg-ink-950 p-3 max-h-40 overflow-auto font-mono text-[11px] text-slate-400 space-y-1">
                            {liveLog.map((l, i) => (
                              <div key={i}>
                                <span className="text-emerald-400">[{l.stage}]</span> {l.message}
                              </div>
                            ))}
                          </div>
                        )}

                        <div>
                          <div className="text-[12px] text-slate-400 mb-1.5">{t('qeRunTestResults')}</div>
                          {!activeRun.summary?.run_result?.results?.length ? (
                            <p className="text-[12px] text-slate-500">{t('qeRunNoTests')}</p>
                          ) : (
                            <table className="w-full text-[12px]">
                              <thead className="text-slate-500 text-[10px] uppercase tracking-wider">
                                <tr>
                                  <th className="text-left font-medium py-1">{t('qeRunColTests')}</th>
                                  <th className="text-left font-medium py-1 w-20">{t('qeMrColActions')}</th>
                                  <th className="text-left font-medium py-1 w-20">{t('qeRunColStatus')}</th>
                                </tr>
                              </thead>
                              <tbody>
                                {activeRun.summary.run_result.results.map((r, i) => (
                                  <tr key={i} className="border-t border-line/60">
                                    <td className="py-1.5 text-slate-300">
                                      {r.title}
                                      {r.self_healed ? (
                                        <span className="ml-1.5 text-[10px] text-amber-300/90 uppercase tracking-wide">
                                          healed
                                        </span>
                                      ) : null}
                                    </td>
                                    <td className="py-1.5 text-slate-500">{r.origin || '—'}</td>
                                    <td
                                      className={`py-1.5 font-semibold ${
                                        r.status === 'passed'
                                          ? 'text-emerald-300'
                                          : r.status === 'skipped'
                                            ? 'text-slate-400'
                                            : 'text-red-300'
                                      }`}
                                    >
                                      {r.status}
                                    </td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          )}
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              </div>
            )}

            {tab === 'tests' && (
              <div className="w-full flex-1 flex flex-col gap-4 min-h-0">
                <div className="shrink-0 flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h1 className="text-lg font-semibold text-slate-100 mb-1">{t('qeTestsTitle')}</h1>
                    <p className="text-sm text-slate-500">{t('qeTestsBlurb')}</p>
                  </div>
                  <div className="flex items-center gap-2 flex-wrap">
                    <div className="inline-flex rounded-lg border border-line overflow-hidden">
                      <button
                        type="button"
                        onClick={() => setTestsViewMode('dashboard')}
                        className={`px-3 py-1.5 text-[12px] ${
                          testsViewMode === 'dashboard'
                            ? 'bg-emerald-500/15 text-emerald-300'
                            : 'text-slate-400 hover:bg-ink-800'
                        }`}
                      >
                        {t('qeTestsViewDashboard')}
                      </button>
                      <button
                        type="button"
                        onClick={() => setTestsViewMode('tree')}
                        className={`px-3 py-1.5 text-[12px] border-l border-line ${
                          testsViewMode === 'tree'
                            ? 'bg-emerald-500/15 text-emerald-300'
                            : 'text-slate-400 hover:bg-ink-800'
                        }`}
                      >
                        {t('qeTestsViewTree')}
                      </button>
                    </div>
                    {testsViewMode === 'tree' ? (
                      <>
                        <button
                          type="button"
                          disabled={treeIsEmpty}
                          onClick={expandAllTree}
                          className="rounded-lg border border-line px-3 py-1.5 text-[12px] text-slate-300 hover:bg-ink-800 disabled:opacity-40"
                        >
                          {t('qeTestsExpandAll')}
                        </button>
                        <button
                          type="button"
                          disabled={treeIsEmpty}
                          onClick={collapseAllTree}
                          className="rounded-lg border border-line px-3 py-1.5 text-[12px] text-slate-300 hover:bg-ink-800 disabled:opacity-40"
                        >
                          {t('qeTestsCollapseAll')}
                        </button>
                      </>
                    ) : null}
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void reindexTests()}
                      className="rounded-lg border border-line px-3 py-1.5 text-[12px] text-slate-300 hover:bg-ink-800 disabled:opacity-40"
                    >
                      {t('qeTestsReindex')}
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void learnNow()}
                      className="rounded-lg border border-line px-3 py-1.5 text-[12px] text-slate-300 hover:bg-ink-800 disabled:opacity-40"
                    >
                      {t('qeTestsLearnNow')}
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void runFullSuiteNow()}
                      className="rounded-lg bg-violet-600 hover:bg-violet-500 disabled:opacity-40 text-white font-semibold px-3 py-1.5 text-[12px]"
                      title={t('qeFullSuiteHint')}
                    >
                      {t('qeFullSuiteRun')}
                    </button>
                  </div>
                </div>

                {testsViewMode === 'dashboard' ? (
                  <>
                    <div className="shrink-0 grid grid-cols-2 sm:grid-cols-4 gap-3">
                      {(
                        [
                          { key: 'all' as SuiteFilter, label: t('qeTestsFilterAll'), value: suiteCounts.all, valueClass: 'text-slate-100' },
                          { key: 'smoke' as SuiteFilter, label: t('qeTestsFilterSmoke'), value: suiteCounts.smoke, valueClass: 'text-sky-300' },
                          { key: 'regression' as SuiteFilter, label: t('qeTestsFilterRegression'), value: suiteCounts.regression, valueClass: 'text-violet-300' },
                          { key: 'sanity' as SuiteFilter, label: t('qeTestsFilterSanity'), value: suiteCounts.sanity, valueClass: 'text-amber-300' },
                        ] as const
                      ).map((card) => (
                        <button
                          key={card.key}
                          type="button"
                          onClick={() => setSuiteFilter(card.key)}
                          className={`rounded-xl border p-3 text-left transition ${
                            suiteFilter === card.key
                              ? 'border-emerald-600/50 bg-emerald-500/10'
                              : 'border-line bg-ink-900 hover:bg-ink-850'
                          }`}
                        >
                          <div className="text-[11px] text-slate-400 truncate">{card.label}</div>
                          <div className={`mt-1 text-2xl font-semibold tabular-nums ${card.valueClass}`}>
                            {card.value}
                          </div>
                        </button>
                      ))}
                    </div>

                    <div className="shrink-0 flex flex-wrap items-center gap-2">
                      <span className="text-[11px] text-slate-500 uppercase tracking-wider mr-1">
                        {t('qeTestsFilterLabel')}
                      </span>
                      {(
                        [
                          ['all', t('qeTestsFilterAll')],
                          ['smoke', t('qeTestsFilterSmoke')],
                          ['regression', t('qeTestsFilterRegression')],
                          ['sanity', t('qeTestsFilterSanity')],
                        ] as const
                      ).map(([key, label]) => (
                        <button
                          key={key}
                          type="button"
                          onClick={() => setSuiteFilter(key)}
                          className={`rounded-full border px-3 py-1 text-[12px] ${
                            suiteFilter === key
                              ? 'border-emerald-600/50 bg-emerald-500/15 text-emerald-300'
                              : 'border-line text-slate-400 hover:bg-ink-800'
                          }`}
                        >
                          {label}
                          <span className="ml-1.5 tabular-nums text-slate-500">
                            {key === 'all' ? suiteCounts.all : suiteCounts[key]}
                          </span>
                        </button>
                      ))}
                    </div>

                    <div className="flex-1 min-h-0 grid grid-cols-1 xl:grid-cols-[minmax(0,1.2fr)_minmax(320px,0.9fr)] gap-3">
                      <div className="min-h-0 rounded-xl border border-line bg-ink-900 overflow-auto">
                        {filteredDashboardRows.length === 0 ? (
                          <p className="text-sm text-slate-500 p-6 text-center">
                            {dashboardRows.length === 0 ? t('qeTestsTreeEmpty') : t('qeTestsFilterEmpty')}
                          </p>
                        ) : (
                          <table className="w-full text-[13px]">
                            <thead className="sticky top-0 bg-ink-850 text-slate-500 text-[11px] uppercase tracking-wider">
                              <tr>
                                <th className="text-left font-medium px-4 py-2.5 w-28">{t('qeTestColSuite')}</th>
                                <th className="text-left font-medium px-4 py-2.5">{t('qeTestColTitle')}</th>
                                <th className="text-left font-medium px-4 py-2.5 hidden lg:table-cell">
                                  {t('qeTestColFeatures')}
                                </th>
                                <th className="text-left font-medium px-4 py-2.5 w-36 hidden md:table-cell">
                                  {t('qeTestColSource')}
                                </th>
                                <th className="text-left font-medium px-4 py-2.5 w-24">{t('qeTestColResult')}</th>
                                <th className="text-left font-medium px-4 py-2.5 w-20" />
                              </tr>
                            </thead>
                            <tbody>
                              {filteredDashboardRows.map((row) => {
                                const selected = selectedTreeId === row.id
                                return (
                                  <tr
                                    key={row.id}
                                    className={`border-t border-line/70 cursor-pointer ${
                                      selected ? 'bg-emerald-500/10' : 'hover:bg-ink-850/80'
                                    }`}
                                    onClick={() => openDashboardRow(row)}
                                  >
                                    <td className="px-4 py-2.5">
                                      <span
                                        className={`inline-flex text-[10px] font-semibold uppercase tracking-wide border rounded px-1.5 py-0.5 ${suiteBadgeClass(row.suite)}`}
                                      >
                                        {row.suite}
                                      </span>
                                    </td>
                                    <td className="px-4 py-2.5 min-w-0">
                                      <div className="text-slate-200 truncate">{shortTitle(row.title)}</div>
                                      <div className="text-[10px] text-slate-500 font-mono truncate">
                                        {row.fileName}
                                      </div>
                                    </td>
                                    <td className="px-4 py-2.5 text-slate-400 hidden lg:table-cell">
                                      {row.features.length ? row.features.join(', ') : '—'}
                                    </td>
                                    <td className="px-4 py-2.5 text-slate-400 hidden md:table-cell">
                                      {row.source || '—'}
                                    </td>
                                    <td
                                      className={`px-4 py-2.5 font-semibold ${
                                        row.last_result === 'passed'
                                          ? 'text-emerald-300'
                                          : row.last_result === 'failed'
                                            ? 'text-red-300'
                                            : 'text-slate-500'
                                      }`}
                                    >
                                      {row.last_result || '—'}
                                    </td>
                                    <td className="px-4 py-2.5">
                                      <button
                                        type="button"
                                        className="text-[11px] text-emerald-300 hover:underline"
                                        onClick={(e) => {
                                          e.stopPropagation()
                                          openDashboardRow(row)
                                        }}
                                      >
                                        {t('qeTestsViewScript')}
                                      </button>
                                    </td>
                                  </tr>
                                )
                              })}
                            </tbody>
                          </table>
                        )}
                      </div>

                      <div className="min-h-0 rounded-xl border border-line bg-ink-900 flex flex-col overflow-hidden">
                        <div className="shrink-0 px-3 py-2 border-b border-line/70 flex items-start justify-between gap-3">
                          <div className="min-w-0">
                            <div className="text-[11px] uppercase tracking-wider text-slate-500">
                              {t('qeTestsScriptTitle')}
                            </div>
                            {selectedScriptMeta ? (
                              <>
                                <div className="text-[13px] text-slate-100 truncate mt-0.5">
                                  {shortTitle(selectedScriptMeta.title)}
                                </div>
                                <div className="text-[10px] text-slate-500 font-mono truncate">
                                  {selectedScriptMeta.path}
                                </div>
                              </>
                            ) : (
                              <p className="text-sm text-slate-500 mt-1">{t('qeTestsScriptHint')}</p>
                            )}
                          </div>
                          <div className="flex items-center gap-2 shrink-0">
                            {script?.content ? (
                              <button
                                type="button"
                                onClick={() => void copyScript()}
                                className="rounded-md border border-line px-2.5 py-1 text-[11px] text-slate-300 hover:bg-ink-800"
                              >
                                {scriptCopied ? t('qeTestsScriptCopied') : t('qeTestsScriptCopy')}
                              </button>
                            ) : null}
                            {selectedScriptMeta?.libraryTestId ? (
                              <button
                                type="button"
                                onClick={() => void deleteTest(selectedScriptMeta.libraryTestId!)}
                                className="rounded-md border border-red-800/50 px-2.5 py-1 text-[11px] text-red-300 hover:bg-red-950/40"
                              >
                                {t('qeTestsDelete')}
                              </button>
                            ) : null}
                          </div>
                        </div>
                        <div className="flex-1 min-h-0 overflow-auto">
                          {scriptBusy ? (
                            <p className="text-sm text-slate-500 p-6 text-center">{t('qeTestsScriptLoading')}</p>
                          ) : scriptError ? (
                            <p className="text-sm text-red-300 p-6 text-center">{scriptError}</p>
                          ) : script?.content ? (
                            <pre className="m-0 p-4 text-[12px] leading-5 font-mono text-slate-200 whitespace-pre overflow-auto min-h-full">
                              {script.content}
                            </pre>
                          ) : (
                            <p className="text-sm text-slate-500 p-6 text-center">{t('qeTestsScriptHint')}</p>
                          )}
                        </div>
                      </div>
                    </div>
                  </>
                ) : (
                  <div className="flex-1 min-h-0 grid grid-cols-1 lg:grid-cols-[minmax(280px,380px)_minmax(0,1fr)] gap-3">
                    <div className="min-h-0 rounded-xl border border-line bg-ink-900 flex flex-col overflow-hidden">
                      <div className="shrink-0 px-3 py-2 border-b border-line/70 text-[11px] uppercase tracking-wider text-slate-500">
                        {t('qeTestsTitle')}
                        <span className="normal-case tracking-normal text-slate-600 ml-2">
                          ({tests.length})
                        </span>
                      </div>
                      <div className="flex-1 min-h-0 overflow-auto p-1.5">
                        {treeIsEmpty ? (
                          <p className="text-sm text-slate-500 p-4 text-center">{t('qeTestsTreeEmpty')}</p>
                        ) : (
                          renderTestTree(testTree)
                        )}
                      </div>
                    </div>

                    <div className="min-h-0 rounded-xl border border-line bg-ink-900 flex flex-col overflow-hidden">
                      <div className="shrink-0 px-3 py-2 border-b border-line/70 flex items-start justify-between gap-3">
                        <div className="min-w-0">
                          <div className="text-[11px] uppercase tracking-wider text-slate-500">
                            {t('qeTestsScriptTitle')}
                          </div>
                          {selectedScriptMeta ? (
                            <>
                              <div className="text-[13px] text-slate-100 truncate mt-0.5">
                                {shortTitle(selectedScriptMeta.title)}
                              </div>
                              <div className="text-[10px] text-slate-500 font-mono truncate">
                                {selectedScriptMeta.path}
                              </div>
                              <div className="flex items-center gap-2 mt-1 flex-wrap">
                                {selectedScriptMeta.source ? (
                                  <span className="text-[10px] text-slate-400 border border-line rounded px-1.5 py-0.5">
                                    {selectedScriptMeta.source}
                                  </span>
                                ) : null}
                                {selectedScriptMeta.last_result ? (
                                  <span
                                    className={`text-[10px] font-semibold ${
                                      selectedScriptMeta.last_result === 'passed'
                                        ? 'text-emerald-300'
                                        : selectedScriptMeta.last_result === 'failed'
                                          ? 'text-red-300'
                                          : 'text-slate-500'
                                    }`}
                                  >
                                    {selectedScriptMeta.last_result}
                                  </span>
                                ) : null}
                              </div>
                            </>
                          ) : (
                            <p className="text-sm text-slate-500 mt-1">{t('qeTestsScriptHint')}</p>
                          )}
                        </div>
                        <div className="flex items-center gap-2 shrink-0">
                          {script?.content ? (
                            <button
                              type="button"
                              onClick={() => void copyScript()}
                              className="rounded-md border border-line px-2.5 py-1 text-[11px] text-slate-300 hover:bg-ink-800"
                            >
                              {scriptCopied ? t('qeTestsScriptCopied') : t('qeTestsScriptCopy')}
                            </button>
                          ) : null}
                          {selectedScriptMeta?.libraryTestId ? (
                            <button
                              type="button"
                              onClick={() => void deleteTest(selectedScriptMeta.libraryTestId!)}
                              className="rounded-md border border-red-800/50 px-2.5 py-1 text-[11px] text-red-300 hover:bg-red-950/40"
                            >
                              {t('qeTestsDelete')}
                            </button>
                          ) : null}
                        </div>
                      </div>
                      <div className="flex-1 min-h-0 overflow-auto">
                        {scriptBusy ? (
                          <p className="text-sm text-slate-500 p-6 text-center">{t('qeTestsScriptLoading')}</p>
                        ) : scriptError ? (
                          <p className="text-sm text-red-300 p-6 text-center">{scriptError}</p>
                        ) : script?.content ? (
                          <pre className="m-0 p-4 text-[12px] leading-5 font-mono text-slate-200 whitespace-pre overflow-auto min-h-full">
                            {script.content}
                          </pre>
                        ) : (
                          <p className="text-sm text-slate-500 p-6 text-center">{t('qeTestsScriptHint')}</p>
                        )}
                      </div>
                    </div>
                  </div>
                )}
              </div>
            )}

            {tab === 'configuration' && (
              <div className="w-full flex-1 flex flex-col gap-5 min-h-0 max-w-2xl overflow-auto pb-6">
                <div className="shrink-0">
                  <h1 className="text-lg font-semibold text-slate-100 mb-1">{t('qeConfigTitle')}</h1>
                  <p className="text-sm text-slate-500">{t('qeConfigBlurb')}</p>
                </div>

                <label className="block">
                  <span className="text-xs text-slate-400 block mb-1">{t('qeProjectName')}</span>
                  <input
                    value={cfgName}
                    onChange={(e) => setCfgName(e.target.value)}
                    className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-emerald-500"
                  />
                </label>

                <label className="block">
                  <span className="text-xs text-slate-400 block mb-1">{t('qeConfigProvider')}</span>
                  <select
                    value={cfg.provider}
                    onChange={(e) => setCfg({ ...cfg, provider: e.target.value })}
                    className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-emerald-500"
                  >
                    <option value="gitlab">GitLab</option>
                    <option value="github">GitHub</option>
                  </select>
                </label>

                <label className="block">
                  <span className="text-xs text-slate-400 block mb-1">{t('qeConfigBaseUrl')}</span>
                  <input
                    value={cfg.base_url}
                    placeholder={cfg.provider === 'github' ? 'https://api.github.com' : 'https://gitlab.com'}
                    onChange={(e) => setCfg({ ...cfg, base_url: e.target.value })}
                    className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-emerald-500"
                  />
                </label>

                <label className="block">
                  <span className="text-xs text-slate-400 block mb-1">{t('qeConfigAccessToken')}</span>
                  <input
                    type="password"
                    value={cfg.access_token || ''}
                    placeholder={cfg.has_access_token ? '•••• saved' : ''}
                    onChange={(e) => setCfg({ ...cfg, access_token: e.target.value })}
                    className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-emerald-500"
                  />
                </label>

                <label className="block">
                  <span className="text-xs text-slate-400 block mb-1">{t('qeConfigRepoId')}</span>
                  <input
                    value={cfg.repo_id}
                    placeholder={cfg.provider === 'github' ? 'owner/repo' : 'group/project or numeric id'}
                    onChange={(e) => setCfg({ ...cfg, repo_id: e.target.value })}
                    className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-emerald-500"
                  />
                </label>

                <label className="block">
                  <span className="text-xs text-slate-400 block mb-1">{t('qeConfigDefaultBranch')}</span>
                  <input
                    value={cfg.default_branch}
                    onChange={(e) => setCfg({ ...cfg, default_branch: e.target.value })}
                    className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-emerald-500"
                  />
                </label>

                <label className="block">
                  <span className="text-xs text-slate-400 block mb-1">{t('qeConfigReviewUrlTemplate')}</span>
                  <input
                    value={cfg.review_url_template || ''}
                    placeholder="https://review-{mr_iid}.example.com"
                    onChange={(e) => setCfg({ ...cfg, review_url_template: e.target.value })}
                    className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-emerald-500"
                  />
                  <p className="text-[11px] text-slate-500 mt-1">{t('qeConfigReviewUrlHint')}</p>
                </label>

                <label className="block">
                  <span className="text-xs text-slate-400 block mb-1">{t('qeConfigPostMergeUrl')}</span>
                  <input
                    value={cfg.post_merge_url || ''}
                    placeholder="https://staging.example.com"
                    onChange={(e) => setCfg({ ...cfg, post_merge_url: e.target.value })}
                    className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-emerald-500"
                  />
                  <p className="text-[11px] text-slate-500 mt-1">{t('qeConfigPostMergeUrlHint')}</p>
                </label>

                <label className="flex items-start gap-2 cursor-pointer">
                  <input
                    type="checkbox"
                    className="mt-1"
                    checked={Boolean(cfg.clone_repo_for_run)}
                    onChange={(e) => setCfg({ ...cfg, clone_repo_for_run: e.target.checked })}
                  />
                  <span>
                    <span className="text-sm text-slate-200 block">{t('qeConfigCloneRepo')}</span>
                    <span className="text-[11px] text-slate-500">{t('qeConfigCloneRepoHint')}</span>
                  </span>
                </label>

                <label className="block">
                  <span className="text-xs text-slate-400 block mb-1">{t('qeConfigTestGlobs')}</span>
                  <input
                    value={testGlobsText}
                    onChange={(e) => setTestGlobsText(e.target.value)}
                    className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-emerald-500"
                  />
                </label>

                <label className="block">
                  <span className="text-xs text-slate-400 block mb-1">{t('qeConfigRunTimeout')}</span>
                  <input
                    type="number"
                    min={60}
                    value={cfg.run_timeout_s ?? 900}
                    onChange={(e) => setCfg({ ...cfg, run_timeout_s: Number(e.target.value) || 900 })}
                    className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-emerald-500"
                  />
                </label>

                <div className="rounded-xl border border-line bg-ink-900/60 p-4 space-y-3">
                  <div>
                    <h2 className="text-[14px] font-semibold text-slate-100">{t('qeConfigLoginTitle')}</h2>
                    <p className="text-[12px] text-slate-500 mt-0.5">{t('qeConfigLoginBlurb')}</p>
                  </div>
                  <label className="flex items-center gap-2 text-sm text-slate-300">
                    <input
                      type="checkbox"
                      checked={cfg.login_auto !== false}
                      onChange={(e) => setCfg({ ...cfg, login_auto: e.target.checked })}
                    />
                    {t('qeConfigLoginAuto')}
                  </label>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <label className="block">
                      <span className="text-xs text-slate-400 block mb-1">{t('qeConfigLoginUsername')}</span>
                      <input
                        value={cfg.login_username || ''}
                        placeholder="standard_user"
                        autoComplete="username"
                        onChange={(e) => setCfg({ ...cfg, login_username: e.target.value })}
                        className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-emerald-500"
                      />
                    </label>
                    <label className="block">
                      <span className="text-xs text-slate-400 block mb-1">{t('qeConfigLoginPassword')}</span>
                      <input
                        type="password"
                        value={cfg.login_password || ''}
                        placeholder={cfg.has_login_password ? '•••• saved' : ''}
                        autoComplete="current-password"
                        onChange={(e) => setCfg({ ...cfg, login_password: e.target.value })}
                        className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-emerald-500"
                      />
                    </label>
                  </div>
                </div>

                <label className="flex items-center gap-2 text-sm text-slate-300">
                  <input
                    type="checkbox"
                    checked={!!cfg.generate_tests}
                    onChange={(e) => setCfg({ ...cfg, generate_tests: e.target.checked })}
                  />
                  {t('qeConfigGenerateTests')}
                </label>
                <label className="flex items-center gap-2 text-sm text-slate-300">
                  <input
                    type="checkbox"
                    checked={!!cfg.reuse_only}
                    onChange={(e) => setCfg({ ...cfg, reuse_only: e.target.checked })}
                  />
                  {t('qeConfigReuseOnly')}
                </label>
                <label className="flex items-start gap-2 text-sm text-slate-300">
                  <input
                    type="checkbox"
                    className="mt-1"
                    checked={cfg.enable_heal !== false}
                    onChange={(e) => setCfg({ ...cfg, enable_heal: e.target.checked })}
                  />
                  <span>
                    <span className="block">{t('qeConfigEnableHeal')}</span>
                    <span className="text-[11px] text-slate-500">{t('qeConfigEnableHealHint')}</span>
                  </span>
                </label>
                <label className="block">
                  <span className="text-xs text-slate-400 block mb-1">{t('qeConfigBrowserMode')}</span>
                  <select
                    value={cfg.headed ? 'headed' : 'headless'}
                    onChange={(e) => setCfg({ ...cfg, headed: e.target.value === 'headed' })}
                    className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-emerald-500"
                  >
                    <option value="headless">{t('qeConfigHeadless')}</option>
                    <option value="headed">{t('qeConfigHeaded')}</option>
                  </select>
                  <p className="text-[11px] text-slate-500 mt-1">{t('qeConfigBrowserModeHint')}</p>
                </label>
                <label className="flex items-center gap-2 text-sm text-slate-300">
                  <input
                    type="checkbox"
                    checked={!!cfg.post_comment}
                    onChange={(e) => setCfg({ ...cfg, post_comment: e.target.checked })}
                  />
                  {t('qeConfigPostComment')}
                </label>

                <div className="flex items-center gap-3 flex-wrap">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void saveConfig()}
                    className="bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40 text-white font-semibold px-4 py-2 rounded-md text-sm"
                  >
                    {busy ? t('saving') : t('saveSettings')}
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void testConnection()}
                    className="rounded-md border border-line px-4 py-2 text-sm text-slate-300 hover:bg-ink-800 disabled:opacity-40"
                  >
                    {t('qeConfigTestConnection')}
                  </button>
                  {msg && <span className="text-xs text-slate-400">{msg}</span>}
                </div>

                {/* TestRail */}
                <div className="border-t border-line pt-5 space-y-3">
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <h2 className="text-[14px] font-semibold text-slate-100">{t('qeConfigTestRailTitle')}</h2>
                      <p className="text-[12px] text-slate-500 mt-0.5">{t('qeConfigTestRailBlurb')}</p>
                    </div>
                    <label className="flex items-center gap-2 text-[12px] text-slate-300 shrink-0">
                      <input
                        type="checkbox"
                        checked={!!cfg.testrail_enabled}
                        onChange={(e) => setCfg({ ...cfg, testrail_enabled: e.target.checked })}
                      />
                      {t('qeConfigEnabled')}
                    </label>
                  </div>
                  <label className="block">
                    <span className="text-xs text-slate-400 block mb-1">{t('qeConfigTestRailBaseUrl')}</span>
                    <input
                      value={cfg.testrail_base_url || ''}
                      placeholder="https://your-org.testrail.io"
                      disabled={!cfg.testrail_enabled}
                      onChange={(e) => setCfg({ ...cfg, testrail_base_url: e.target.value })}
                      className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-emerald-500 disabled:opacity-40"
                    />
                  </label>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <label className="block">
                      <span className="text-xs text-slate-400 block mb-1">{t('qeConfigTestRailEmail')}</span>
                      <input
                        value={cfg.testrail_email || ''}
                        disabled={!cfg.testrail_enabled}
                        onChange={(e) => setCfg({ ...cfg, testrail_email: e.target.value })}
                        className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-emerald-500 disabled:opacity-40"
                      />
                    </label>
                    <label className="block">
                      <span className="text-xs text-slate-400 block mb-1">{t('qeConfigTestRailApiKey')}</span>
                      <input
                        type="password"
                        value={cfg.testrail_api_key || ''}
                        placeholder={cfg.has_testrail_api_key ? '•••• saved' : ''}
                        disabled={!cfg.testrail_enabled}
                        onChange={(e) => setCfg({ ...cfg, testrail_api_key: e.target.value })}
                        className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-emerald-500 disabled:opacity-40"
                      />
                    </label>
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <label className="block">
                      <span className="text-xs text-slate-400 block mb-1">{t('qeConfigTestRailProjectId')}</span>
                      <input
                        value={cfg.testrail_project_id || ''}
                        disabled={!cfg.testrail_enabled}
                        onChange={(e) => setCfg({ ...cfg, testrail_project_id: e.target.value })}
                        className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-emerald-500 disabled:opacity-40"
                      />
                    </label>
                    <label className="block">
                      <span className="text-xs text-slate-400 block mb-1">{t('qeConfigTestRailSuiteId')}</span>
                      <input
                        value={cfg.testrail_suite_id || ''}
                        disabled={!cfg.testrail_enabled}
                        onChange={(e) => setCfg({ ...cfg, testrail_suite_id: e.target.value })}
                        className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-emerald-500 disabled:opacity-40"
                      />
                    </label>
                  </div>
                  <label className="flex items-center gap-2 text-sm text-slate-300">
                    <input
                      type="checkbox"
                      checked={!!cfg.testrail_sync_cases}
                      disabled={!cfg.testrail_enabled}
                      onChange={(e) => setCfg({ ...cfg, testrail_sync_cases: e.target.checked })}
                    />
                    {t('qeConfigTestRailSyncCases')}
                  </label>
                  <label className="flex items-center gap-2 text-sm text-slate-300">
                    <input
                      type="checkbox"
                      checked={!!cfg.testrail_push_results}
                      disabled={!cfg.testrail_enabled}
                      onChange={(e) => setCfg({ ...cfg, testrail_push_results: e.target.checked })}
                    />
                    {t('qeConfigTestRailPushResults')}
                  </label>
                  <button
                    type="button"
                    disabled={busy || !cfg.testrail_enabled}
                    onClick={() => void testIntegration('testrail')}
                    className="rounded-md border border-line px-3 py-1.5 text-[12px] text-slate-300 hover:bg-ink-800 disabled:opacity-40"
                  >
                    {t('qeConfigTestRailTest')}
                  </button>
                </div>

                {/* Jira */}
                <div className="border-t border-line pt-5 space-y-3">
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <h2 className="text-[14px] font-semibold text-slate-100">{t('qeConfigJiraTitle')}</h2>
                      <p className="text-[12px] text-slate-500 mt-0.5">{t('qeConfigJiraBlurb')}</p>
                    </div>
                    <label className="flex items-center gap-2 text-[12px] text-slate-300 shrink-0">
                      <input
                        type="checkbox"
                        checked={!!cfg.jira_enabled}
                        onChange={(e) => setCfg({ ...cfg, jira_enabled: e.target.checked })}
                      />
                      {t('qeConfigEnabled')}
                    </label>
                  </div>
                  <label className="block">
                    <span className="text-xs text-slate-400 block mb-1">{t('qeConfigAtlassianDeployment')}</span>
                    <select
                      value={cfg.atlassian_deployment || 'cloud'}
                      disabled={!cfg.jira_enabled && !cfg.confluence_enabled}
                      onChange={(e) => setCfg({ ...cfg, atlassian_deployment: e.target.value })}
                      className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-emerald-500 disabled:opacity-40"
                    >
                      <option value="cloud">Cloud</option>
                      <option value="server">Server / Data Center</option>
                    </select>
                  </label>
                  <label className="block">
                    <span className="text-xs text-slate-400 block mb-1">{t('qeConfigJiraBaseUrl')}</span>
                    <input
                      value={cfg.jira_base_url || ''}
                      placeholder="https://your-org.atlassian.net"
                      disabled={!cfg.jira_enabled}
                      onChange={(e) => setCfg({ ...cfg, jira_base_url: e.target.value })}
                      className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-emerald-500 disabled:opacity-40"
                    />
                  </label>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <label className="block">
                      <span className="text-xs text-slate-400 block mb-1">{t('qeConfigJiraEmail')}</span>
                      <input
                        value={cfg.jira_email || ''}
                        disabled={!cfg.jira_enabled}
                        onChange={(e) => setCfg({ ...cfg, jira_email: e.target.value })}
                        className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-emerald-500 disabled:opacity-40"
                      />
                    </label>
                    <label className="block">
                      <span className="text-xs text-slate-400 block mb-1">{t('qeConfigJiraApiToken')}</span>
                      <input
                        type="password"
                        value={cfg.jira_api_token || ''}
                        placeholder={cfg.has_jira_api_token ? '•••• saved' : ''}
                        disabled={!cfg.jira_enabled}
                        onChange={(e) => setCfg({ ...cfg, jira_api_token: e.target.value })}
                        className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-emerald-500 disabled:opacity-40"
                      />
                    </label>
                  </div>
                  <label className="block">
                    <span className="text-xs text-slate-400 block mb-1">{t('qeConfigJiraProjectKey')}</span>
                    <input
                      value={cfg.jira_project_key || ''}
                      placeholder="PROJ"
                      disabled={!cfg.jira_enabled}
                      onChange={(e) => setCfg({ ...cfg, jira_project_key: e.target.value })}
                      className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-emerald-500 disabled:opacity-40"
                    />
                  </label>
                  <label className="flex items-center gap-2 text-sm text-slate-300">
                    <input
                      type="checkbox"
                      checked={!!cfg.jira_link_issues}
                      disabled={!cfg.jira_enabled}
                      onChange={(e) => setCfg({ ...cfg, jira_link_issues: e.target.checked })}
                    />
                    {t('qeConfigJiraLinkIssues')}
                  </label>
                  <button
                    type="button"
                    disabled={busy || !cfg.jira_enabled}
                    onClick={() => void testIntegration('jira')}
                    className="rounded-md border border-line px-3 py-1.5 text-[12px] text-slate-300 hover:bg-ink-800 disabled:opacity-40"
                  >
                    {t('qeConfigJiraTest')}
                  </button>
                </div>

                {/* Confluence */}
                <div className="border-t border-line pt-5 space-y-3">
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <h2 className="text-[14px] font-semibold text-slate-100">{t('qeConfigConfluenceTitle')}</h2>
                      <p className="text-[12px] text-slate-500 mt-0.5">{t('qeConfigConfluenceBlurb')}</p>
                    </div>
                    <label className="flex items-center gap-2 text-[12px] text-slate-300 shrink-0">
                      <input
                        type="checkbox"
                        checked={!!cfg.confluence_enabled}
                        onChange={(e) => setCfg({ ...cfg, confluence_enabled: e.target.checked })}
                      />
                      {t('qeConfigEnabled')}
                    </label>
                  </div>
                  <label className="block">
                    <span className="text-xs text-slate-400 block mb-1">{t('qeConfigConfluenceBaseUrl')}</span>
                    <input
                      value={cfg.confluence_base_url || ''}
                      placeholder={cfg.jira_base_url || 'https://your-org.atlassian.net/wiki'}
                      disabled={!cfg.confluence_enabled}
                      onChange={(e) => setCfg({ ...cfg, confluence_base_url: e.target.value })}
                      className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-emerald-500 disabled:opacity-40"
                    />
                  </label>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <label className="block">
                      <span className="text-xs text-slate-400 block mb-1">{t('qeConfigConfluenceEmail')}</span>
                      <input
                        value={cfg.confluence_email || ''}
                        placeholder={cfg.jira_email || ''}
                        disabled={!cfg.confluence_enabled}
                        onChange={(e) => setCfg({ ...cfg, confluence_email: e.target.value })}
                        className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-emerald-500 disabled:opacity-40"
                      />
                    </label>
                    <label className="block">
                      <span className="text-xs text-slate-400 block mb-1">{t('qeConfigConfluenceApiToken')}</span>
                      <input
                        type="password"
                        value={cfg.confluence_api_token || ''}
                        placeholder={cfg.has_confluence_api_token ? '•••• saved' : ''}
                        disabled={!cfg.confluence_enabled}
                        onChange={(e) => setCfg({ ...cfg, confluence_api_token: e.target.value })}
                        className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-emerald-500 disabled:opacity-40"
                      />
                    </label>
                  </div>
                  <label className="block">
                    <span className="text-xs text-slate-400 block mb-1">{t('qeConfigConfluenceSpaceKey')}</span>
                    <input
                      value={cfg.confluence_space_key || ''}
                      placeholder="QA"
                      disabled={!cfg.confluence_enabled}
                      onChange={(e) => setCfg({ ...cfg, confluence_space_key: e.target.value })}
                      className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-emerald-500 disabled:opacity-40"
                    />
                  </label>
                  <label className="flex items-center gap-2 text-sm text-slate-300">
                    <input
                      type="checkbox"
                      checked={!!cfg.confluence_publish_reports}
                      disabled={!cfg.confluence_enabled}
                      onChange={(e) => setCfg({ ...cfg, confluence_publish_reports: e.target.checked })}
                    />
                    {t('qeConfigConfluencePublishReports')}
                  </label>
                  <button
                    type="button"
                    disabled={busy || !cfg.confluence_enabled}
                    onClick={() => void testIntegration('confluence')}
                    className="rounded-md border border-line px-3 py-1.5 text-[12px] text-slate-300 hover:bg-ink-800 disabled:opacity-40"
                  >
                    {t('qeConfigConfluenceTest')}
                  </button>
                </div>

                <div className="border-t border-line pt-5 space-y-3">
                  <div>
                    <h2 className="text-[14px] font-semibold text-slate-100 mb-1">
                      {t('qeConfigScheduleTitle')}
                    </h2>
                    <p className="text-[12px] text-slate-500">{t('qeConfigScheduleBlurb')}</p>
                  </div>
                  <label className="flex items-center gap-2 text-sm text-slate-300">
                    <input
                      type="checkbox"
                      checked={scheduleEnabled}
                      onChange={(e) => {
                        const on = e.target.checked
                        setScheduleEnabled(on)
                        if (on && autoRunMode === 'off') setAutoRunMode('latest')
                        if (!on) setAutoRunMode('off')
                      }}
                    />
                    {t('qeConfigScheduleEnabled')}
                  </label>
                  <label className="block">
                    <span className="text-xs text-slate-400 block mb-1">{t('qeConfigAutoRunMode')}</span>
                    <select
                      value={scheduleEnabled ? (autoRunMode === 'off' ? 'latest' : autoRunMode) : 'off'}
                      disabled={!scheduleEnabled}
                      onChange={(e) => setAutoRunMode(e.target.value as QeAutoRunMode)}
                      className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-emerald-500 disabled:opacity-40"
                    >
                      <option value="off">{t('qeConfigAutoRunOff')}</option>
                      <option value="latest">{t('qeConfigAutoRunLatest')}</option>
                      <option value="all_open">{t('qeConfigAutoRunAllOpen')}</option>
                      <option value="after_merge">{t('qeConfigAutoRunAfterMerge')}</option>
                    </select>
                  </label>
                  <label className="block">
                    <span className="text-xs text-slate-400 block mb-1">{t('qeConfigScheduleCadence')}</span>
                    <select
                      value={scheduleCadence}
                      disabled={!scheduleEnabled}
                      onChange={(e) => setScheduleCadence(e.target.value as SchedulePreset)}
                      className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-emerald-500 disabled:opacity-40"
                    >
                      <option value="every_hour">Every hour</option>
                      <option value="every_day">Every day</option>
                      <option value="every_week">Every week</option>
                    </select>
                  </label>
                  <label className="block">
                    <span className="text-xs text-slate-400 block mb-1">{t('qeConfigScheduleMrRef')}</span>
                    <input
                      value={scheduleMrRef}
                      disabled={!scheduleEnabled || autoRunMode === 'all_open'}
                      placeholder={t('qeConfigScheduleMrRefHint')}
                      onChange={(e) => setScheduleMrRef(e.target.value)}
                      className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-emerald-500 disabled:opacity-40"
                    />
                  </label>
                  <div className="flex items-center gap-3">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void saveSchedule()}
                      className="rounded-md border border-line px-4 py-2 text-sm text-slate-300 hover:bg-ink-800 disabled:opacity-40"
                    >
                      {t('saveSettings')}
                    </button>
                    <button
                      type="button"
                      disabled={busy || !scheduleEnabled}
                      onClick={() => void runScheduleNow()}
                      className="rounded-md bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40 text-white font-semibold px-4 py-2 text-sm"
                    >
                      {t('qeConfigScheduleRunNow')}
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void runFullSuiteNow()}
                      className="rounded-md bg-violet-600 hover:bg-violet-500 disabled:opacity-40 text-white font-semibold px-4 py-2 text-sm"
                      title={t('qeFullSuiteHint')}
                    >
                      {t('qeFullSuiteRun')}
                    </button>
                  </div>
                  {schedule && (
                    <div className="text-[12px] text-slate-500 space-y-0.5">
                      <div>
                        {t('qeConfigAutoRunMode')}:{' '}
                        <span className="text-slate-300">
                          {schedule.auto_run_mode === 'all_open'
                            ? t('qeConfigAutoRunAllOpen')
                            : schedule.auto_run_mode === 'after_merge'
                              ? t('qeConfigAutoRunAfterMerge')
                              : schedule.auto_run_mode === 'latest'
                                ? t('qeConfigAutoRunLatest')
                                : t('qeConfigAutoRunOff')}
                        </span>
                      </div>
                      <div>
                        {t('qeConfigScheduleLastRun')}: {fmtDate(schedule.last_run_at)}
                      </div>
                      <div>
                        {t('qeConfigScheduleNextRun')}: {fmtDate(schedule.next_run_at)}
                      </div>
                    </div>
                  )}
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </main>
  )
}

function RunsTable({
  runs,
  activeId,
  onSelect,
}: {
  runs: QeRun[]
  activeId?: string
  onSelect: (id: string) => void
}) {
  const { t } = usePreferences()
  if (!runs.length) {
    return <p className="text-sm text-slate-500 p-6 text-center">{t('qeNoRuns')}</p>
  }
  return (
    <table className="w-full text-[13px]">
      <thead className="bg-ink-850 text-slate-500 text-[11px] uppercase tracking-wider sticky top-0">
        <tr>
          <th className="text-left font-medium px-4 py-2.5">{t('qeRunColMr')}</th>
          <th className="text-left font-medium px-4 py-2.5 w-28">{t('qeRunColStatus')}</th>
          <th className="text-left font-medium px-4 py-2.5 w-28">{t('qeRunColTests')}</th>
          <th className="text-left font-medium px-4 py-2.5 w-36">{t('qeRunColStarted')}</th>
        </tr>
      </thead>
      <tbody>
        {runs.map((r) => {
          const summary = r.summary?.run_result?.summary
          return (
            <tr
              key={r.id}
              onClick={() => onSelect(r.id)}
              className={`border-t border-line/70 cursor-pointer hover:bg-ink-800/50 ${
                activeId === r.id ? 'bg-emerald-500/10' : ''
              }`}
            >
              <td className="px-4 py-2.5 text-slate-200">
                {r.summary?.mr ? `!${r.summary.mr.iid} ${r.summary.mr.title}` : r.mr_id || r.id.slice(0, 8)}
              </td>
              <td className={`px-4 py-2.5 font-semibold ${statusCls(r.status)}`}>{r.status}</td>
              <td className="px-4 py-2.5 text-slate-400">
                {summary ? `${summary.passed}/${summary.total}` : '\u2014'}
              </td>
              <td className="px-4 py-2.5 text-slate-400">{fmtDate(r.started_at || r.created_at)}</td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}
