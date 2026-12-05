import { useEffect, useState } from 'react'
import { api, type AgentProject } from '../api'
import { usePreferences } from '../preferences'

type Tab = 'jira' | 'confluence' | 'gitlab' | 'testrail'

type IntegrationForm = {
  atlassian_deployment: 'server' | 'cloud'
  jira_auth_type: 'password' | 'pat'
  jira_base_url: string
  jira_email: string
  jira_api_token: string
  jira_project_key: string
  confluence_auth_type: 'password' | 'pat'
  confluence_base_url: string
  confluence_email: string
  confluence_api_token: string
  confluence_space_key: string
  gitlab_base_url: string
  gitlab_access_token: string
  gitlab_project_id: string
  testrail_base_url: string
  testrail_email: string
  testrail_api_key: string
  testrail_project_id: string
  testrail_suite_id: string
}

const emptyForm = (): IntegrationForm => ({
  atlassian_deployment: 'server',
  jira_auth_type: 'password',
  jira_base_url: '',
  jira_email: '',
  jira_api_token: '',
  jira_project_key: '',
  confluence_auth_type: 'password',
  confluence_base_url: '',
  confluence_email: '',
  confluence_api_token: '',
  confluence_space_key: '',
  gitlab_base_url: 'https://gitlab.com',
  gitlab_access_token: '',
  gitlab_project_id: '',
  testrail_base_url: '',
  testrail_email: '',
  testrail_api_key: '',
  testrail_project_id: '',
  testrail_suite_id: '',
})

type Props = {
  project: AgentProject | null
  onProjectUpdated: (p: AgentProject) => void
}

export default function ProjectIntegrationsPanel({ project, onProjectUpdated }: Props) {
  const { t } = usePreferences()
  const [tab, setTab] = useState<Tab>('jira')
  const [form, setForm] = useState<IntegrationForm>(emptyForm())
  const [hasJiraToken, setHasJiraToken] = useState(false)
  const [hasConfToken, setHasConfToken] = useState(false)
  const [hasGitlabToken, setHasGitlabToken] = useState(false)
  const [hasTestrailKey, setHasTestrailKey] = useState(false)
  const [jiraProjects, setJiraProjects] = useState<{ key: string; name: string }[]>([])
  const [confSpaces, setConfSpaces] = useState<{ key: string; name: string }[]>([])
  const [gitlabProjects, setGitlabProjects] = useState<{ key: string; name: string }[]>([])
  const [testrailProjects, setTestrailProjects] = useState<{ key: string; name: string }[]>([])
  const [testrailSuites, setTestrailSuites] = useState<{ key: string; name: string }[]>([])
  const [msg, setMsg] = useState('')
  const [testMsg, setTestMsg] = useState('')
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    if (!project) {
      setForm(emptyForm())
      setHasJiraToken(false)
      setHasConfToken(false)
      setHasGitlabToken(false)
      setHasTestrailKey(false)
      return
    }
    const c = project.config || {}
    setForm({
      atlassian_deployment: c.atlassian_deployment === 'cloud' ? 'cloud' : 'server',
      jira_auth_type: c.jira_auth_type === 'pat' ? 'pat' : 'password',
      jira_base_url: c.jira_base_url || '',
      jira_email: c.jira_email || '',
      jira_api_token: '',
      jira_project_key: c.jira_project_key || '',
      confluence_auth_type: c.confluence_auth_type === 'pat' ? 'pat' : 'password',
      confluence_base_url: c.confluence_base_url || '',
      confluence_email: c.confluence_email || '',
      confluence_api_token: '',
      confluence_space_key: c.confluence_space_key || '',
      gitlab_base_url: c.gitlab_base_url || 'https://gitlab.com',
      gitlab_access_token: '',
      gitlab_project_id: c.gitlab_project_id || '',
      testrail_base_url: c.testrail_base_url || '',
      testrail_email: c.testrail_email || '',
      testrail_api_key: '',
      testrail_project_id: c.testrail_project_id || '',
      testrail_suite_id: c.testrail_suite_id || '',
    })
    setHasJiraToken(!!c.has_jira_api_token)
    setHasConfToken(!!c.has_confluence_api_token)
    setHasGitlabToken(!!c.has_gitlab_access_token)
    setHasTestrailKey(!!c.has_testrail_api_key)
    setJiraProjects([])
    setConfSpaces([])
    setGitlabProjects([])
    setTestrailProjects([])
    setTestrailSuites([])
    setTestMsg('')
    setMsg('')
  }, [project?.id, project?.updated_at])

  const save = async () => {
    if (!project) {
      setMsg(t('abSelectProjectFirst'))
      return
    }
    setSaving(true)
    setMsg('')
    try {
      const body: Record<string, string> = {
        atlassian_deployment: form.atlassian_deployment,
        jira_auth_type: form.jira_auth_type,
        jira_base_url: form.jira_base_url.trim(),
        jira_email: form.jira_email.trim(),
        jira_project_key: form.jira_project_key.trim(),
        confluence_auth_type: form.confluence_auth_type,
        confluence_base_url: form.confluence_base_url.trim(),
        confluence_email: form.confluence_email.trim(),
        confluence_space_key: form.confluence_space_key.trim(),
        gitlab_base_url: form.gitlab_base_url.trim(),
        gitlab_project_id: form.gitlab_project_id.trim(),
        testrail_base_url: form.testrail_base_url.trim(),
        testrail_email: form.testrail_email.trim(),
        testrail_project_id: form.testrail_project_id.trim(),
        testrail_suite_id: form.testrail_suite_id.trim(),
      }
      if (form.jira_api_token && !form.jira_api_token.includes('••'))
        body.jira_api_token = form.jira_api_token
      if (form.confluence_api_token && !form.confluence_api_token.includes('••'))
        body.confluence_api_token = form.confluence_api_token
      if (form.gitlab_access_token && !form.gitlab_access_token.includes('••'))
        body.gitlab_access_token = form.gitlab_access_token
      if (form.testrail_api_key && !form.testrail_api_key.includes('••'))
        body.testrail_api_key = form.testrail_api_key
      const updated = await api.updateAgentProject(project.id, { config: body })
      onProjectUpdated(updated)
      setHasJiraToken(!!updated.config?.has_jira_api_token)
      setHasConfToken(!!updated.config?.has_confluence_api_token)
      setHasGitlabToken(!!updated.config?.has_gitlab_access_token)
      setHasTestrailKey(!!updated.config?.has_testrail_api_key)
      setForm((f) => ({
        ...f,
        jira_api_token: '',
        confluence_api_token: '',
        gitlab_access_token: '',
        testrail_api_key: '',
      }))
      setMsg(t('saved'))
    } catch (e) {
      setMsg(e instanceof Error ? e.message : 'Save failed')
    } finally {
      setSaving(false)
    }
  }

  const statusClass = (text: string) => {
    const lower = text.toLowerCase()
    if (lower.includes('fail') || lower.includes('error')) return 'text-rose-400'
    if (lower.includes('ok')) return 'text-emerald-400'
    return 'text-slate-400'
  }

  if (!project) {
    return (
      <p className="text-sm text-slate-500">{t('projectIntegrationsSelectProject')}</p>
    )
  }

  return (
    <div className="border-t border-line pt-6 mt-6">
      <h3 className="text-sm font-semibold text-slate-100">{t('projectIntegrationsTitle')}</h3>
      <p className="text-xs text-slate-500 mt-1 mb-4 max-w-2xl">{t('projectIntegrationsBlurb')}</p>

      <fieldset className="block mb-4">
        <legend className="text-xs text-slate-400 block mb-1.5">{t('atlassianDeployment')}</legend>
        <div className="flex flex-wrap gap-2">
          {(
            [
              { value: 'server' as const, label: t('atlassianServer') },
              { value: 'cloud' as const, label: t('atlassianCloud') },
            ]
          ).map((opt) => (
            <button
              key={opt.value}
              type="button"
              onClick={() => setForm({ ...form, atlassian_deployment: opt.value })}
              className={`px-3 py-1.5 rounded-md border text-sm ${
                form.atlassian_deployment === opt.value
                  ? 'border-bu-500 bg-bu-500/10 text-bu-400'
                  : 'border-line bg-ink-800 text-slate-300'
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>
      </fieldset>

      <div className="flex gap-1 mb-4 border-b border-line">
        {(
          [
            { id: 'jira' as const, label: t('atlassianTabJira') },
            { id: 'confluence' as const, label: t('atlassianTabConfluence') },
            { id: 'gitlab' as const, label: t('gitlabTab') },
            { id: 'testrail' as const, label: t('testrailTab') },
          ]
        ).map((item) => (
          <button
            key={item.id}
            type="button"
            onClick={() => setTab(item.id)}
            className={`px-3 py-2 text-sm font-medium border-b-2 -mb-px ${
              tab === item.id
                ? 'border-bu-500 text-bu-400'
                : 'border-transparent text-slate-400 hover:text-slate-200'
            }`}
          >
            {item.label}
          </button>
        ))}
      </div>

      {tab === 'jira' && (
        <div className="space-y-2 max-w-xl">
          <label className="block">
            <span className="text-xs text-slate-400 block mb-1">{t('jiraSiteUrl')}</span>
            <input
              type="url"
              value={form.jira_base_url}
              onChange={(e) => setForm({ ...form, jira_base_url: e.target.value })}
              className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm font-mono"
            />
          </label>
          {form.atlassian_deployment === 'server' && (
            <div className="flex gap-2">
              {(['password', 'pat'] as const).map((v) => (
                <button
                  key={v}
                  type="button"
                  onClick={() => setForm({ ...form, jira_auth_type: v })}
                  className={`px-3 py-1.5 rounded-md border text-xs ${
                    form.jira_auth_type === v ? 'border-bu-500 text-bu-400' : 'border-line text-slate-400'
                  }`}
                >
                  {v === 'password' ? t('atlassianAuthPassword') : t('atlassianAuthPat')}
                </button>
              ))}
            </div>
          )}
          {(form.atlassian_deployment === 'cloud' || form.jira_auth_type === 'password') && (
            <label className="block">
              <span className="text-xs text-slate-400 block mb-1">
                {form.atlassian_deployment === 'server' ? t('atlassianUsername') : t('atlassianEmail')}
              </span>
              <input
                type="text"
                value={form.jira_email}
                onChange={(e) => setForm({ ...form, jira_email: e.target.value })}
                className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm"
              />
            </label>
          )}
          <label className="block">
            <span className="text-xs text-slate-400 block mb-1">{t('atlassianPasswordOrPat')}</span>
            <input
              type="password"
              value={form.jira_api_token}
              placeholder={hasJiraToken ? '••••••••' : ''}
              onChange={(e) => setForm({ ...form, jira_api_token: e.target.value })}
              className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm font-mono"
            />
          </label>
          <label className="block">
            <span className="text-xs text-slate-400 block mb-1">{t('jiraProjectKey')}</span>
            <select
              value={form.jira_project_key}
              onChange={(e) => setForm({ ...form, jira_project_key: e.target.value })}
              className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm"
            >
              <option value="">{t('jiraProjectLoadHint')}</option>
              {jiraProjects.map((p) => (
                <option key={p.key} value={p.key}>
                  {p.key} — {p.name}
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            className="px-3 py-1.5 rounded-md border border-line text-xs text-slate-300"
            onClick={() => {
              void api
                .testIntegration('jira', project.id)
                .then(async (r) => {
                  const projects = r.projects || []
                  setJiraProjects(projects)
                  setTestMsg(`Jira OK · ${projects.length} projects`)
                  if (!form.jira_project_key && projects[0]) {
                    setForm((f) => ({ ...f, jira_project_key: projects[0].key }))
                  }
                })
                .catch((e) => setTestMsg(e instanceof Error ? e.message : String(e)))
            }}
          >
            {t('testJira')}
          </button>
        </div>
      )}

      {tab === 'confluence' && (
        <div className="space-y-2 max-w-xl">
          <label className="block">
            <span className="text-xs text-slate-400 block mb-1">{t('confluenceSiteUrl')}</span>
            <input
              type="url"
              value={form.confluence_base_url}
              onChange={(e) => setForm({ ...form, confluence_base_url: e.target.value })}
              className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm font-mono"
            />
          </label>
          <label className="block">
            <span className="text-xs text-slate-400 block mb-1">{t('atlassianPasswordOrPat')}</span>
            <input
              type="password"
              value={form.confluence_api_token}
              placeholder={hasConfToken ? '••••••••' : ''}
              onChange={(e) => setForm({ ...form, confluence_api_token: e.target.value })}
              className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm font-mono"
            />
          </label>
          <label className="block">
            <span className="text-xs text-slate-400 block mb-1">{t('confluenceSpaceKey')}</span>
            <select
              value={form.confluence_space_key}
              onChange={(e) => setForm({ ...form, confluence_space_key: e.target.value })}
              className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm"
            >
              <option value="">{t('confluenceSpaceLoadHint')}</option>
              {confSpaces.map((s) => (
                <option key={s.key} value={s.key}>
                  {s.key} — {s.name}
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            className="px-3 py-1.5 rounded-md border border-line text-xs text-slate-300"
            onClick={() => {
              void api
                .testIntegration('confluence', project.id)
                .then((r) => {
                  const spaces = r.spaces || []
                  setConfSpaces(spaces)
                  setTestMsg(`Confluence OK · ${spaces.length} spaces`)
                })
                .catch((e) => setTestMsg(e instanceof Error ? e.message : String(e)))
            }}
          >
            {t('testConfluence')}
          </button>
        </div>
      )}

      {tab === 'gitlab' && (
        <div className="space-y-2 max-w-xl">
          <label className="block">
            <span className="text-xs text-slate-400 block mb-1">{t('gitlabBaseUrl')}</span>
            <input
              type="url"
              value={form.gitlab_base_url}
              onChange={(e) => setForm({ ...form, gitlab_base_url: e.target.value })}
              placeholder="https://gitlab.com"
              className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm font-mono"
            />
          </label>
          <label className="block">
            <span className="text-xs text-slate-400 block mb-1">{t('gitlabAccessToken')}</span>
            <input
              type="password"
              value={form.gitlab_access_token}
              placeholder={hasGitlabToken ? '••••••••' : ''}
              onChange={(e) => setForm({ ...form, gitlab_access_token: e.target.value })}
              className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm font-mono"
            />
          </label>
          <label className="block">
            <span className="text-xs text-slate-400 block mb-1">{t('gitlabProject')}</span>
            <select
              value={form.gitlab_project_id}
              onChange={(e) => setForm({ ...form, gitlab_project_id: e.target.value })}
              className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm"
            >
              <option value="">{t('gitlabProjectLoadHint')}</option>
              {gitlabProjects.map((p) => (
                <option key={p.key} value={p.key}>
                  {p.name}
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            className="px-3 py-1.5 rounded-md border border-line text-xs text-slate-300"
            onClick={() => {
              void api
                .testIntegration('gitlab', project.id)
                .then((r) => {
                  const projects = r.projects || []
                  setGitlabProjects(projects)
                  setTestMsg(`GitLab OK · ${projects.length} projects`)
                  if (!form.gitlab_project_id && projects[0]) {
                    setForm((f) => ({ ...f, gitlab_project_id: projects[0].key }))
                  }
                })
                .catch((e) => setTestMsg(e instanceof Error ? e.message : String(e)))
            }}
          >
            {t('testGitlab')}
          </button>
        </div>
      )}

      {tab === 'testrail' && (
        <div className="space-y-2 max-w-xl">
          <label className="block">
            <span className="text-xs text-slate-400 block mb-1">{t('testrailBaseUrl')}</span>
            <input
              type="url"
              value={form.testrail_base_url}
              onChange={(e) => setForm({ ...form, testrail_base_url: e.target.value })}
              placeholder="https://yourcompany.testrail.io"
              className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm font-mono"
            />
          </label>
          <label className="block">
            <span className="text-xs text-slate-400 block mb-1">{t('testrailEmail')}</span>
            <input
              type="text"
              value={form.testrail_email}
              onChange={(e) => setForm({ ...form, testrail_email: e.target.value })}
              className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm"
            />
          </label>
          <label className="block">
            <span className="text-xs text-slate-400 block mb-1">{t('testrailApiKey')}</span>
            <input
              type="password"
              value={form.testrail_api_key}
              placeholder={hasTestrailKey ? '••••••••' : ''}
              onChange={(e) => setForm({ ...form, testrail_api_key: e.target.value })}
              className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm font-mono"
            />
          </label>
          <label className="block">
            <span className="text-xs text-slate-400 block mb-1">{t('testrailProject')}</span>
            <select
              value={form.testrail_project_id}
              onChange={(e) => setForm({ ...form, testrail_project_id: e.target.value })}
              className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm"
            >
              <option value="">{t('testrailProjectLoadHint')}</option>
              {testrailProjects.map((p) => (
                <option key={p.key} value={p.key}>
                  {p.name}
                </option>
              ))}
            </select>
          </label>
          <label className="block">
            <span className="text-xs text-slate-400 block mb-1">{t('testrailSuite')}</span>
            <select
              value={form.testrail_suite_id}
              onChange={(e) => setForm({ ...form, testrail_suite_id: e.target.value })}
              className="w-full bg-ink-800 border border-line rounded-md px-3 py-2 text-sm"
            >
              <option value="">{t('testrailSuiteLoadHint')}</option>
              {testrailSuites.map((s) => (
                <option key={s.key} value={s.key}>
                  {s.name}
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            className="px-3 py-1.5 rounded-md border border-line text-xs text-slate-300"
            onClick={() => {
              void api
                .testIntegration('testrail', project.id)
                .then((r) => {
                  const projects = r.projects || []
                  const suites = r.suites || []
                  setTestrailProjects(projects)
                  setTestrailSuites(suites)
                  setTestMsg(
                    `TestRail OK · ${projects.length} projects` +
                      (form.testrail_project_id ? ` · ${suites.length} suites` : ''),
                  )
                  if (!form.testrail_project_id && projects[0]) {
                    setForm((f) => ({ ...f, testrail_project_id: projects[0].key }))
                  } else if (!form.testrail_suite_id && suites[0]) {
                    setForm((f) => ({ ...f, testrail_suite_id: suites[0].key }))
                  }
                })
                .catch((e) => setTestMsg(e instanceof Error ? e.message : String(e)))
            }}
          >
            {t('testTestrail')}
          </button>
          <p className="text-[11px] text-slate-500">{t('testrailSuiteHint')}</p>
          <p className="text-[11px] text-slate-500 mt-2">{t('testrailKnowledgeHint')}</p>
        </div>
      )}

      <div className="flex flex-wrap gap-3 items-center mt-4">
        <button
          type="button"
          disabled={saving}
          onClick={() => void save()}
          className="accent-fill accent-shadow px-4 py-2 rounded-lg text-sm font-semibold disabled:opacity-50"
        >
          {saving ? t('saving') : t('saveIntegrations')}
        </button>
        {msg && <span className="text-xs text-slate-400">{msg}</span>}
        {testMsg && <span className={`text-xs ${statusClass(testMsg)}`}>{testMsg}</span>}
      </div>
      <p className="text-[11px] text-slate-500 mt-3">{t('chatLogHint')}</p>
    </div>
  )
}
