import { type ReactNode } from 'react'
import type { AgentProject, AppSettings, Session } from '../api'
import { usePreferences } from '../preferences'
import BrowsersView from './BrowsersView'
import AnalyticsView from './AnalyticsView'
import ScheduledJobsPage from './ScheduledJobsPage'
import AgentBrowserConfiguration from './AgentBrowserConfiguration'

export type AgentBrowserTab = 'agents' | 'browsers' | 'scheduled' | 'analytics' | 'configuration'

export type AgentBrowserPageProps = {
  tab: AgentBrowserTab
  onTabChange: (tab: AgentBrowserTab) => void
  scheduledCount: number
  sessions: Session[]
  onNew: () => void
  llmReady?: boolean | null
  agentsWorkspace: ReactNode
  settings: AppSettings | null
  onSettingsSaved: (s: AppSettings) => void
  onOpenSession: (id: string) => void
  projects: AgentProject[]
  projectId: string
  project: AgentProject | null
  onProjectChange: (id: string) => void
  onCreateProject: () => void
  onDeleteProject: () => void
  onProjectUpdated: (p: AgentProject) => void
}

function IconAgents({ className = 'w-4 h-4' }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
      <rect x="5" y="8" width="14" height="11" rx="3" />
      <circle cx="9" cy="13" r="1.2" fill="currentColor" stroke="none" />
      <circle cx="15" cy="13" r="1.2" fill="currentColor" stroke="none" />
      <path d="M9 17h6M12 8V5" strokeLinecap="round" />
    </svg>
  )
}

function IconBrowsers({ className = 'w-4 h-4' }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
      <circle cx="12" cy="12" r="9" />
      <path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18" strokeLinecap="round" />
    </svg>
  )
}

function IconScheduled({ className = 'w-4 h-4' }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7v5l3 2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

function IconAnalytics({ className = 'w-4 h-4' }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
      <path d="M4 19V5M4 19h16" strokeLinecap="round" />
      <path d="M8 15v-4M12 15V8M16 15v-6" strokeLinecap="round" />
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

export default function AgentBrowserPage({
  tab,
  onTabChange,
  scheduledCount,
  sessions,
  onNew,
  llmReady = true,
  agentsWorkspace,
  settings,
  onSettingsSaved,
  onOpenSession,
  projects,
  projectId,
  project,
  onProjectChange,
  onCreateProject,
  onDeleteProject,
  onProjectUpdated,
}: AgentBrowserPageProps) {
  const { t } = usePreferences()
  const canStart = llmReady === true && Boolean(projectId)

  const nav: { id: AgentBrowserTab; label: string; icon: ReactNode; badge?: string | null }[] = [
    { id: 'agents', label: t('agentSessions'), icon: <IconAgents /> },
    { id: 'browsers', label: t('navBrowsers'), icon: <IconBrowsers /> },
    {
      id: 'scheduled',
      label: t('navScheduled'),
      icon: <IconScheduled />,
      badge: scheduledCount > 0 ? String(scheduledCount) : null,
    },
    { id: 'analytics', label: t('navAnalytics'), icon: <IconAnalytics /> },
    { id: 'configuration', label: t('navConfiguration'), icon: <IconConfig /> },
  ]

  return (
    <main className="flex-1 min-w-0 bg-ink-950 flex min-h-0">
      <aside className="w-52 flex-shrink-0 border-r border-line bg-ink-900 flex flex-col">
        <div className="px-4 py-4 border-b border-line">
          <div className="text-[15px] font-semibold text-slate-100 tracking-tight">
            {t('agentBrowserConsole')}
          </div>
          <div className="text-[11px] text-slate-500 mt-0.5">{t('agentBrowserBlurb')}</div>
          <button
            type="button"
            onClick={onNew}
            disabled={!canStart}
            title={!canStart ? (!projectId ? t('abSelectProjectFirst') : t('modelNotConnected')) : undefined}
            className="mt-3 w-full accent-fill accent-shadow text-[13px] font-semibold py-2 rounded-lg flex items-center justify-center gap-2 disabled:opacity-40 disabled:cursor-not-allowed"
          >
            <span className="text-base leading-none">+</span>
            <span>{t('newAgent')}</span>
          </button>
          {llmReady === false && (
            <p className="mt-2 text-[11px] text-amber-400/90 leading-snug">{t('modelNotConnected')}</p>
          )}
          {llmReady === null && (
            <p className="mt-2 text-[11px] text-slate-500 leading-snug">{t('modelChecking')}</p>
          )}
        </div>
        <nav className="p-2 space-y-0.5 text-[13px]">
          {nav.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => onTabChange(item.id)}
              className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-left transition-colors ${
                tab === item.id
                  ? 'bg-bu-500/15 text-bu-300 border border-bu-500/30'
                  : 'text-slate-300 hover:bg-ink-800 border border-transparent'
              }`}
            >
              <span className={tab === item.id ? 'text-bu-300' : 'text-slate-500'}>{item.icon}</span>
              <span className="flex-1 truncate">{item.label}</span>
              {item.badge != null && (
                <span className="text-[11px] text-slate-500 tabular-nums">{item.badge}</span>
              )}
            </button>
          ))}
        </nav>
        <div className="mt-auto p-3 border-t border-line space-y-2">
          <select
            className="w-full bg-ink-800 border border-line rounded-md px-2 py-1.5 text-[12px] text-slate-200 outline-none focus:border-bu-500"
            value={projectId}
            onChange={(e) => onProjectChange(e.target.value)}
          >
            <option value="">{t('abSelectProject')}</option>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={onCreateProject}
            className="w-full rounded-lg border border-line px-3 py-1.5 text-[12px] text-slate-300 hover:bg-ink-800"
          >
            {t('abNewProject')}
          </button>
          <button
            type="button"
            disabled={!projectId || projects.length <= 1}
            onClick={onDeleteProject}
            className="w-full rounded-lg border border-red-900/50 px-3 py-1.5 text-[12px] text-red-300 hover:bg-red-950/40 disabled:opacity-40"
          >
            {t('abDeleteProject')}
          </button>
        </div>
      </aside>

      <div className="flex-1 min-w-0 min-h-0 flex flex-col">
        {tab === 'agents' && (
          <div className="flex flex-1 min-h-0 min-w-0">{agentsWorkspace}</div>
        )}
        {tab === 'browsers' && <BrowsersView />}
        {tab === 'scheduled' && (
          <ScheduledJobsPage
            settings={settings}
            sessions={sessions}
            projectId={projectId}
            onOpenSession={onOpenSession}
          />
        )}
        {tab === 'analytics' && (
          <AnalyticsView sessions={sessions} onOpenSession={onOpenSession} />
        )}
        {tab === 'configuration' && (
          <AgentBrowserConfiguration
            settings={settings}
            project={project}
            onSaved={onSettingsSaved}
            onProjectUpdated={onProjectUpdated}
          />
        )}
      </div>
    </main>
  )
}
