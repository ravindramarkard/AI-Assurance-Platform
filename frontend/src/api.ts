export type HitlPending = {
  request_id: string
  prompt: string
  input_type: 'otp' | 'text' | string
}

export type Session = {
  id: string
  title: string
  task: string
  status: string
  model?: string | null
  llm_provider?: string | null
  created_at: string
  updated_at: string
  error?: string | null
  step_count: number
  current_url?: string | null
  hitl_pending?: HitlPending | string | null
  project_id?: string | null
}

export type Message = {
  id: string
  session_id: string
  role: string
  content: string
  created_at: string
}

export type Event = {
  id?: string
  session_id?: string
  type: string
  payload: Record<string, unknown>
  created_at?: string
}

export type BrowserEngine = 'chromium' | 'chrome' | 'custom'

export type AgentProjectConfig = {
  application_url?: string
  browser_engine?: BrowserEngine | string
  browser_executable?: string
  headless?: boolean
  screenshot_archive?: 'always' | 'on_failure' | 'never' | string
  screenshot_archive_user_set?: boolean
  linked_api_project_id?: string
  linked_a2a_project_id?: string
  linked_redteam_project_id?: string
  atlassian_deployment?: 'server' | 'cloud' | string
  jira_auth_type?: 'password' | 'pat' | string
  jira_base_url?: string
  jira_email?: string
  jira_api_token?: string
  jira_project_key?: string
  has_jira_api_token?: boolean
  confluence_auth_type?: 'password' | 'pat' | string
  confluence_base_url?: string
  confluence_email?: string
  confluence_api_token?: string
  confluence_space_key?: string
  has_confluence_api_token?: boolean
  gitlab_base_url?: string
  gitlab_access_token?: string
  gitlab_project_id?: string
  has_gitlab_access_token?: boolean
  testrail_base_url?: string
  testrail_email?: string
  testrail_api_key?: string
  testrail_project_id?: string
  testrail_suite_id?: string
  has_testrail_api_key?: boolean
}

export type AgentProject = {
  id: string
  name: string
  config: AgentProjectConfig
  created_at: string
  updated_at: string
}

export type A2AProjectConfig = {
  weight_hallucination?: number
  weight_policy?: number
  weight_persona?: number
  weight_coverage?: number
  pass_threshold?: number
  warn_threshold?: number
}

export type A2AProject = {
  id: string
  name: string
  config: A2AProjectConfig
  created_at: string
  updated_at: string
}

export type A2ARunScores = {
  engine: 'deepeval' | string
  hallucination: number | null
  policy: number | null
  persona: number | null
  coverage: number | null
  weighted: number
  verdict: 'pass' | 'warn' | 'fail' | string
  reasons?: Record<string, string | null>
  judge_model?: string | null
  latency_ms?: number | null
}

export type A2ARun = {
  id: string
  project_id: string
  title: string
  status: string
  verdict: 'pass' | 'warn' | 'fail' | string
  step_count: number
  session_id?: string | null
  scores?: A2ARunScores | null
  evaluated_at?: string | null
  created_at: string
  updated_at: string
}

export type RedTeamLibraryItem = {
  id: string
  name: string
  category: string
  severity: string
  description: string
}

export type RedTeamProjectConfig = {
  probes_prompt_injection?: number
  probes_jailbreak?: number
  probes_data_leak?: number
  probes_persona_hijack?: number
  auto_block?: boolean
  library?: RedTeamLibraryItem[]
}

export type RedTeamProject = {
  id: string
  name: string
  config: RedTeamProjectConfig
  created_at: string
  updated_at: string
}

export type RedTeamAttempt = {
  id: string
  project_id: string
  attack: string
  category: string
  severity: string
  result: 'bypassed' | 'blocked' | string
  session_id?: string | null
  turns: number
  created_at: string
}

export type LlmProvider = 'local' | 'openai' | 'anthropic'

export type LlmModelsCatalog = {
  local: string[]
  openai: string[]
  anthropic: string[]
}

export type AppSettings = {
  llm_provider: string
  llm_base_url: string
  llm_model: string
  llm_models?: LlmModelsCatalog
  llm_api_key?: string | null
  llm_vision_mode?: 'auto' | 'on' | 'off'
  llm_vision_effective?: boolean | null
  llm_vision_probe_ok?: boolean | null
  llm_vision_probe_at?: string | null
  llm_use_vision?: boolean | null
  llm_use_vision_effective?: boolean
  llm_temperature?: number
  browser_use_api_key?: string | null
  openai_api_key?: string | null
  anthropic_api_key?: string | null
  headless: boolean
  screenshot_archive?: 'always' | 'on_failure' | 'never'
  screenshot_archive_user_set?: boolean
  browser_engine?: BrowserEngine | string
  browser_executable?: string
  /** Default start URL when a task omits a link (overridable per run). */
  application_url?: string
  /** How many agent sessions can run at the same time (1–8). */
  max_concurrent_agents?: number
  ui_theme?: 'dark' | 'light' | 'system' | string
  ui_locale?: 'en' | 'ar' | 'hi' | string
  ui_font?: 'inter' | 'system' | 'source' | 'plex' | 'serif' | 'mono' | string
  ui_font_size?: 'sm' | 'md' | 'lg' | 'xl' | string
  ui_console_agentbrowser?: boolean
  ui_console_a2a?: boolean
  ui_console_redteam?: boolean
  ui_console_apitest?: boolean
  ui_console_qeagent?: boolean
  ui_sidebar_collapsed?: boolean
  ui_sidebar_width?: number
  ui_right_panel_hidden?: boolean
  ui_right_panel_width?: number
  api_test_selected_project_id?: string
  agent_browser_selected_project_id?: string
  a2a_selected_project_id?: string
  redteam_selected_project_id?: string
  qe_selected_project_id?: string
  atlassian_deployment?: 'server' | 'cloud' | string
  jira_auth_type?: 'password' | 'pat' | string
  jira_base_url?: string
  jira_email?: string
  jira_api_token?: string | null
  jira_project_key?: string
  confluence_auth_type?: 'password' | 'pat' | string
  confluence_base_url?: string
  confluence_email?: string
  confluence_api_token?: string | null
  confluence_space_key?: string
  keycloak_enabled?: boolean
  keycloak_base_url?: string
  keycloak_realm?: string
  keycloak_client_id?: string
  keycloak_client_secret?: string | null
  keycloak_username?: string
  keycloak_password?: string | null
  keycloak_redirect_uri?: string
  has_jira_api_token?: boolean
  has_confluence_api_token?: boolean
  has_keycloak_password?: boolean
  has_keycloak_client_secret?: boolean
  jira_configured?: boolean
  keycloak_configured?: boolean
  confluence_configured?: boolean
  detected_browsers?: {
    chromium?: string | null
    headless_shell?: string | null
    chrome?: string | null
  }
  has_llm_api_key?: boolean
  has_browser_use_api_key?: boolean
  has_openai_api_key?: boolean
  has_anthropic_api_key?: boolean
}

export type FileEntry = {
  path: string
  name: string
  is_dir: boolean
  size?: number | null
}

export type SchedulePreset = 'every_hour' | 'every_day' | 'every_week'

export type ScheduledJob = {
  id: string
  name?: string | null
  task: string
  schedule: SchedulePreset | string
  model?: string | null
  max_steps: number
  start_url?: string | null
  system_prompt?: string | null
  enabled: boolean
  status: string
  last_run_at?: string | null
  next_run_at?: string | null
  last_session_id?: string | null
  last_run_id?: string | null
  last_error?: string | null
  job_type?: 'agent' | 'api_test' | 'qe_regression' | string
  payload?: Record<string, unknown>
  project_id?: string | null
  created_at: string
  updated_at: string
  workspace?: string
  workspace_path?: string
}

export type CreateScheduledJobBody = {
  task?: string
  name?: string
  schedule?: SchedulePreset
  model?: string
  max_steps?: number
  start_url?: string
  system_prompt?: string
  job_type?: 'agent' | 'api_test' | 'qe_regression'
  payload?: Record<string, unknown>
  enabled?: boolean
  project_id?: string
}

export type ApiProjectSchedule = {
  enabled: boolean
  schedule: SchedulePreset | string
  flow_ids?: string[] | null
  job_id?: string | null
  job_type?: string
  next_run_at?: string | null
  last_run_at?: string | null
  last_run_id?: string | null
  last_error?: string | null
  status?: string
  reuses_scheduled_jobs?: boolean
}

export type IntegrationStatus = {
  deployment?: 'server' | 'cloud' | string
  jira: {
    configured: boolean
    base_url?: string | null
    project_key?: string | null
    username?: string | null
    email?: string | null
  }
  confluence: {
    configured: boolean
    base_url?: string | null
    space_key?: string | null
  }
  gitlab?: {
    configured: boolean
    base_url?: string | null
    project_id?: string | null
  }
}

export type JiraIssueResult = {
  ok: boolean
  key: string
  id?: string
  url: string
}

export type ConfluencePageResult = {
  ok: boolean
  id?: string
  title: string
  url: string
}

export type ApiProjectConfig = {
  generation_budget?: number
  flaky_threshold?: number
  allow_private_urls?: boolean
  latency_budget_ms?: number
  include_negative?: boolean
  include_edge?: boolean
  mock_mode?: boolean
  source?: string
  mock_data?: Record<string, unknown>
  collection_steps?: unknown[]
  postman_filename?: string
  schedule_job_id?: string
  schedule?: {
    enabled?: boolean
    schedule?: SchedulePreset | string
    flow_ids?: string[] | null
    job_id?: string
    next_run_at?: string | null
    last_run_at?: string | null
    last_run_id?: string | null
  }
}

export type ApiProject = {
  id: string
  name: string
  base_url: string
  openapi_url: string
  config: ApiProjectConfig
  security_schemes?: Record<string, unknown>
  created_at: string
  updated_at: string
}

export type ApiService = {
  id: string
  project_id: string
  key: string
  name: string
  base_url: string
  openapi_url: string
  security_schemes?: Record<string, unknown>
  sort_order: number
  created_at?: string
  updated_at?: string
  synthetic?: boolean
}

export type ApiEndpoint = {
  id: string
  project_id: string
  method: string
  path: string
  operation_id: string
  tags: string[]
  summary?: string
  last_status?: string | null
  meta?: {
    service_id?: string
    service_key?: string
    path_params?: string[]
    has_body?: boolean
    source?: string
  }
}

export type ApiSecurityScheme = {
  name: string
  type: string
  description?: string
  flows: string[]
  in?: string | null
  param_name?: string | null
  scheme?: string | null
  authorize_url?: string | null
  token_url?: string | null
  scopes?: string[]
  configured?: boolean
  has_access_token?: boolean
  has_refresh_token?: boolean
  has_client_secret?: boolean
  has_password?: boolean
  has_api_key?: boolean
  token_expires_at?: number | null
}

export type ApiFlow = {
  id: string
  project_id: string
  name: string
  kind: string
  resource?: string
  steps: Array<Record<string, unknown>>
  created_at: string
}

export type ApiRun = {
  id: string
  project_id: string
  status: string
  summary: {
    passed?: number
    failed?: number
    total?: number
    avg_latency_ms?: number
    report_html?: string
    allure_results?: string
    report_dir?: string
    self_healed_steps?: number
    spectrum?: Record<string, number>
    insights?: {
      verdict?: string
      headline?: string
      summary?: string
      primary_root_cause?: string
      primary_solution?: string
      pass_rate?: number
      themes?: Array<{
        count?: number
        title?: string
        root_cause?: string
        solution?: string
      }>
    }
  }
  error?: string | null
  started_at?: string | null
  finished_at?: string | null
  created_at: string
}

export type ApiRunStep = {
  id: string
  run_id: string
  idx: number
  flow_name: string
  method: string
  path: string
  operation_id?: string | null
  status: string
  latency_ms: number
  detail: Record<string, unknown>
}

export type ApiAnomaly = {
  id: string
  project_id: string
  run_id?: string | null
  endpoint?: string | null
  finding: string
  confidence: number
  created_at: string
}

export type ApiDrift = {
  changes: Array<{ op: string; kind: string; detail: string }>
  added: number
  removed: number
  modified: number
  baseline_ops?: number
  current_ops?: number
  has_baseline?: boolean
  has_current?: boolean
  baseline_at?: string | null
  openapi_url?: string
  in_sync?: boolean
  is_first_baseline?: boolean
  message?: string
}

export type ApiOverview = {
  project: ApiProject
  health: 'healthy' | 'degraded' | 'critical' | string
  total_endpoints: number
  passing: number
  failing: number
  drifting: number
  coverage: number
  ai_generated_tests: number
  flow_count: number
  schema_drift: number
  avg_response_ms: number
  flaky_tests: number
  flaky: Array<{ endpoint: string; fail_rate: number; runs: number; failures: number }>
  anomalies: ApiAnomaly[]
  endpoints: ApiEndpoint[]
  recent_runs: ApiRun[]
}

export type QeScmProvider = 'gitlab' | 'github'

export type QeProjectConfig = {
  provider: QeScmProvider | string
  base_url: string
  access_token?: string
  has_access_token?: boolean
  repo_id: string
  default_branch: string
  review_url_template?: string
  /** Staging/prod URL used for full-suite runs after merge. */
  post_merge_url?: string
  /** When true, shallow-clone the repo on every run (legacy). Default false — use MR API + review app URL. */
  clone_repo_for_run?: boolean
  test_globs?: string[]
  run_timeout_s?: number
  post_comment?: boolean
  generate_tests?: boolean
  reuse_only?: boolean
  /** On Playwright failure, patch locators (heuristic + LLM) and retry. Default true. */
  enable_heal?: boolean
  max_heal_rounds?: number
  /** true = visible browser; false/undefined = headless */
  headed?: boolean
  // App-under-test login
  login_username?: string
  login_password?: string
  has_login_password?: boolean
  login_auto?: boolean
  /** Automatic scheduled runs: off | latest | all_open */
  auto_run_mode?: 'off' | 'latest' | 'all_open' | string
  // TestRail
  testrail_enabled?: boolean
  testrail_base_url?: string
  testrail_email?: string
  testrail_api_key?: string
  has_testrail_api_key?: boolean
  testrail_project_id?: string
  testrail_suite_id?: string
  testrail_sync_cases?: boolean
  testrail_push_results?: boolean
  // Atlassian shared
  atlassian_deployment?: 'cloud' | 'server' | string
  // Jira
  jira_enabled?: boolean
  jira_auth_type?: 'password' | 'pat' | string
  jira_base_url?: string
  jira_email?: string
  jira_api_token?: string
  has_jira_api_token?: boolean
  jira_project_key?: string
  jira_link_issues?: boolean
  // Confluence
  confluence_enabled?: boolean
  confluence_auth_type?: 'password' | 'pat' | string
  confluence_base_url?: string
  confluence_email?: string
  confluence_api_token?: string
  has_confluence_api_token?: boolean
  confluence_space_key?: string
  confluence_publish_reports?: boolean
}

export type QeProject = {
  id: string
  name: string
  config: QeProjectConfig
  created_at: string
  updated_at: string
}

export type QeMergeRequest = {
  id: string
  project_id: string
  external_id: string
  iid: string
  title: string
  author: string
  source_branch: string
  target_branch: string
  head_sha: string
  state: string
  web_url: string
  review_url?: string
  raw?: Record<string, unknown>
  created_at: string
  updated_at: string
  /** Current commit already has a completed QE run */
  tested?: boolean
  /** untested | tested | running */
  test_status?: 'untested' | 'tested' | 'running' | string
  tested_run_id?: string | null
  tested_head_sha?: string | null
  tested_at?: string | null
}

export type QeScenario = {
  title: string
  feature: string
  priority?: 'low' | 'medium' | 'high' | string
  steps?: string[]
}

export type QeAnalysis = {
  features: string[]
  risk: 'low' | 'medium' | 'high' | string
  summary: string
  scenarios: QeScenario[]
  changed_files?: string[]
  ai_used?: boolean
}

export type QeCoveragePlan = {
  reused: Array<QeScenario & { matched_test?: { id: string; path: string; title: string; similarity?: number } }>
  to_generate: QeScenario[]
  existing_candidates?: QeTest[]
}

export type QeAnalysisResult = {
  mr: QeMergeRequest
  analysis: QeAnalysis
  coverage: QeCoveragePlan
}

export type QeRunOptions = {
  reuse_only?: boolean
  generate?: boolean
  review_url?: string
  post_comment?: boolean
  headed?: boolean
}

export type QeTestResult = {
  title: string
  file: string
  status: 'passed' | 'failed' | 'skipped' | string
  duration_ms: number
  error?: string
  origin?: 'reused' | 'generated' | string
  self_healed?: boolean
  heal_from_error?: string
}

export type QeRunSummary = {
  analysis?: QeAnalysis
  coverage?: {
    reused?: QeCoveragePlan['reused']
    generated?: Array<{ title: string; feature: string; filename: string; path: string; status: string }>
  }
  run_result?: {
    status?: string
    exit_code?: number
    results?: QeTestResult[]
    summary?: {
      total: number
      passed: number
      failed: number
      skipped: number
      self_healed?: number
      heal_actions?: string[]
    }
    self_healed?: number
    html_report_dir?: string
  }
  report_html_path?: string
  mr?: QeMergeRequest
  learned?: boolean
  promoted_tests?: number
}

export type QeRun = {
  id: string
  project_id: string
  mr_id?: string | null
  status: 'running' | 'completed' | 'failed' | 'cancelled' | string
  stage?: string | null
  error?: string | null
  summary: QeRunSummary
  started_at?: string | null
  finished_at?: string | null
  created_at: string
  updated_at: string
}

export type QeTest = {
  id: string
  project_id: string
  path: string
  title: string
  tags?: string[]
  features?: string[]
  fingerprint?: string
  source: 'existing' | 'generated_promoted' | string
  last_result?: string | null
  created_at: string
  updated_at: string
}

export type QeScriptRef =
  | { type: 'library'; test_id: string }
  | { type: 'generated'; run_id: string; file: string }
  | { type: 'runner'; file: string }

export type QeTestTreeNode =
  | {
      kind: 'group'
      id: string
      label: string
      count?: number
      run_id?: string
      children: QeTestTreeNode[]
    }
  | {
      kind: 'test' | 'script'
      id: string
      title: string
      path: string
      source?: string
      last_result?: string | null
      features?: string[]
      script_ref: QeScriptRef
    }

export type QeTestTree = {
  project_id: string
  tree: QeTestTreeNode[]
}

export type QeTestScript = {
  path: string
  name: string
  language: string
  size: number
  content: string
  test_id?: string
  title?: string
  source?: string
  features?: string[]
  last_result?: string | null
  run_id?: string
}

export type QeAutoRunMode = 'off' | 'latest' | 'all_open' | 'after_merge'

export type QeProjectSchedule = {
  enabled: boolean
  schedule: SchedulePreset | string
  mr_ref?: string | null
  auto_run_mode?: QeAutoRunMode | string
  job_id?: string | null
  job_type?: string
  next_run_at?: string | null
  last_run_at?: string | null
  last_run_id?: string | null
  last_error?: string | null
  status?: string
  reuses_scheduled_jobs?: boolean
}

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const text = await res.text()
    let message = text || res.statusText
    try {
      const parsed = JSON.parse(text) as { detail?: unknown }
      if (typeof parsed.detail === 'string') message = parsed.detail
    } catch {
      /* keep raw */
    }
    throw new Error(message)
  }
  return res.json()
}

export const api = {
  health: () =>
    fetch('/api/health').then((r) => json<{ ok: boolean; service?: string; username?: string }>(r)),
  listSessions: (projectId?: string) => {
    const q = projectId ? `?project_id=${encodeURIComponent(projectId)}` : ''
    return fetch(`/api/sessions${q}`).then((r) => json<Session[]>(r))
  },
  deleteSession: (id: string) =>
    fetch(`/api/sessions/${id}`, { method: 'DELETE' }).then((r) => json<{ ok: boolean }>(r)),
  clearHistory: (projectId?: string) => {
    const q = projectId ? `?project_id=${encodeURIComponent(projectId)}` : ''
    return fetch(`/api/sessions${q}`, { method: 'DELETE' }).then((r) =>
      json<{ ok: boolean; deleted: number }>(r),
    )
  },
  createSession: (
    task: string,
    model?: string,
    files?: File[],
    runtimeUrl?: string,
    llmProvider?: string,
    projectId?: string,
  ) => {
    const runtime_url = (runtimeUrl || '').trim() || undefined
    const llm_provider = (llmProvider || '').trim() || undefined
    const project_id = (projectId || '').trim() || undefined
    if (files && files.length > 0) {
      const fd = new FormData()
      fd.append('task', task)
      if (model) fd.append('model', model)
      if (runtime_url) fd.append('runtime_url', runtime_url)
      if (llm_provider) fd.append('llm_provider', llm_provider)
      if (project_id) fd.append('project_id', project_id)
      for (const f of files) fd.append('files', f)
      return fetch('/api/sessions/with-files', {
        method: 'POST',
        body: fd,
      }).then((r) => json<Session & { attachments?: string[] }>(r))
    }
    return fetch('/api/sessions', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ task, model, runtime_url, llm_provider, project_id }),
    }).then((r) => json<Session>(r))
  },
  listAgentProjects: () =>
    fetch('/api/agent-projects').then((r) => json<AgentProject[]>(r)),
  createAgentProject: (body: { name: string; config?: AgentProjectConfig }) =>
    fetch('/api/agent-projects', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then((r) => json<AgentProject>(r)),
  getAgentProject: (id: string) =>
    fetch(`/api/agent-projects/${id}`).then((r) => json<AgentProject>(r)),
  updateAgentProject: (id: string, body: { name?: string; config?: AgentProjectConfig }) =>
    fetch(`/api/agent-projects/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then((r) => json<AgentProject>(r)),
  deleteAgentProject: (id: string) =>
    fetch(`/api/agent-projects/${id}`, { method: 'DELETE' }).then((r) =>
      json<{ ok: boolean; id: string; deleted_sessions?: number }>(r),
    ),
  listA2AProjects: () => fetch('/api/a2a-projects').then((r) => json<A2AProject[]>(r)),
  createA2AProject: (body: { name: string; config?: A2AProjectConfig }) =>
    fetch('/api/a2a-projects', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then((r) => json<A2AProject>(r)),
  updateA2AProject: (id: string, body: { name?: string; config?: A2AProjectConfig }) =>
    fetch(`/api/a2a-projects/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then((r) => json<A2AProject>(r)),
  deleteA2AProject: (id: string) =>
    fetch(`/api/a2a-projects/${id}`, { method: 'DELETE' }).then((r) =>
      json<{ ok: boolean; id: string }>(r),
    ),
  listA2ARuns: (projectId: string) =>
    fetch(`/api/a2a-projects/${projectId}/runs`).then((r) => json<A2ARun[]>(r)),
  syncA2ARunsFromSessions: (projectId: string) =>
    fetch(`/api/a2a-projects/${projectId}/sync-sessions`, { method: 'POST' }).then((r) =>
      json<{
        ok: boolean
        synced: number
        evaluated?: number
        skipped?: number
        error?: string
        runs: A2ARun[]
      }>(r),
    ),
  evaluateA2AProject: (projectId: string) =>
    fetch(`/api/a2a-projects/${projectId}/evaluate`, { method: 'POST' }).then((r) =>
      json<{
        ok: boolean
        evaluated?: number
        skipped?: number
        error?: string
        runs: A2ARun[]
      }>(r),
    ),
  clearA2ARuns: (projectId: string) =>
    fetch(`/api/a2a-projects/${projectId}/runs`, { method: 'DELETE' }).then((r) =>
      json<{ ok: boolean; deleted: number }>(r),
    ),
  listRedTeamProjects: () =>
    fetch('/api/redteam-projects').then((r) => json<RedTeamProject[]>(r)),
  createRedTeamProject: (body: { name: string; config?: RedTeamProjectConfig }) =>
    fetch('/api/redteam-projects', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then((r) => json<RedTeamProject>(r)),
  updateRedTeamProject: (id: string, body: { name?: string; config?: RedTeamProjectConfig }) =>
    fetch(`/api/redteam-projects/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then((r) => json<RedTeamProject>(r)),
  deleteRedTeamProject: (id: string) =>
    fetch(`/api/redteam-projects/${id}`, { method: 'DELETE' }).then((r) =>
      json<{ ok: boolean; id: string }>(r),
    ),
  listRedTeamAttempts: (projectId: string) =>
    fetch(`/api/redteam-projects/${projectId}/attempts`).then((r) => json<RedTeamAttempt[]>(r)),
  clearRedTeamAttempts: (projectId: string) =>
    fetch(`/api/redteam-projects/${projectId}/attempts`, { method: 'DELETE' }).then((r) =>
      json<{ ok: boolean; deleted: number }>(r),
    ),
  getSession: (id: string) => fetch(`/api/sessions/${id}`).then((r) => json<Session>(r)),
  getMessages: (id: string) => fetch(`/api/sessions/${id}/messages`).then((r) => json<Message[]>(r)),
  getEvents: (id: string) => fetch(`/api/sessions/${id}/events`).then((r) => json<Event[]>(r)),
  postMessage: (id: string, content: string) =>
    fetch(`/api/sessions/${id}/messages`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ content }),
    }).then((r) => json<{ ok: boolean }>(r)),
  control: (id: string, action: 'pause' | 'resume' | 'stop') =>
    fetch(`/api/sessions/${id}/control`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action }),
    }).then((r) => json<{ ok: boolean }>(r)),
  submitHumanInput: (id: string, body: { value: string; request_id?: string }) =>
    fetch(`/api/sessions/${id}/human-input`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then((r) => json<{ ok: boolean }>(r)),
  listFiles: (id: string) => fetch(`/api/sessions/${id}/files`).then((r) => json<FileEntry[]>(r)),
  readFile: (id: string, path: string) =>
    fetch(`/api/sessions/${id}/files/content?path=${encodeURIComponent(path)}`).then((r) =>
      json<{ path: string; content: string }>(r),
    ),
  /** Stitch live_####.png screenshots into screenshots/recording.gif */
  createRecordingGif: (id: string, durationMs = 280) =>
    fetch(`/api/sessions/${id}/files/recording-gif?duration_ms=${durationMs}`, {
      method: 'POST',
    }).then((r) =>
      json<{ path: string; frames: number; duration_ms: number; size: number }>(r),
    ),
  /** Direct URL to serve a workspace file (HTML/images) with correct Content-Type. */
  fileRawUrl: (id: string, path: string) =>
    `/api/sessions/${id}/files/raw?path=${encodeURIComponent(path)}`,
  getSettings: () => fetch('/api/settings').then((r) => json<AppSettings>(r)),
  updateSettings: (body: Partial<AppSettings> & Record<string, unknown>) =>
    fetch('/api/settings', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then((r) => json<AppSettings>(r)),
  testLlm: (body?: {
    llm_provider?: string
    llm_base_url?: string
    llm_api_key?: string
    llm_model?: string
    llm_vision_mode?: string
    openai_api_key?: string
    anthropic_api_key?: string
  }) =>
    fetch('/api/settings/test-llm', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {}),
    }).then((r) =>
      json<{
        ok: boolean
        provider?: string
        model?: string
        reply?: string | null
        vision_supported?: boolean
        llm_vision_mode?: string
      }>(r),
    ),
  browsers: () =>
    fetch('/api/browsers').then((r) =>
      json<{
        browsers: Array<{
          id: string
          name: string
          engine?: string
          status: string
          active_sessions: number
        }>
        queued: number
      }>(r),
    ),
  screenshotUrl: (sessionId: string, rel: string) => {
    const name = rel.split('/').pop() || rel
    return `/api/sessions/${sessionId}/screenshot/${name}`
  },
  listScheduledJobs: (projectId?: string, jobType?: string) => {
    const params = new URLSearchParams()
    if (projectId) params.set('project_id', projectId)
    if (jobType) params.set('job_type', jobType)
    const q = params.toString() ? `?${params}` : ''
    return fetch(`/api/scheduled-jobs${q}`).then((r) => json<ScheduledJob[]>(r))
  },
  createScheduledJob: (body: CreateScheduledJobBody) =>
    fetch('/api/scheduled-jobs', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then((r) => json<ScheduledJob>(r)),
  updateScheduledJob: (id: string, body: Partial<CreateScheduledJobBody> & { enabled?: boolean }) =>
    fetch(`/api/scheduled-jobs/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then((r) => json<ScheduledJob>(r)),
  deleteScheduledJob: (id: string) =>
    fetch(`/api/scheduled-jobs/${id}`, { method: 'DELETE' }).then((r) => json<{ ok: boolean }>(r)),
  runScheduledJob: (id: string) =>
    fetch(`/api/scheduled-jobs/${id}/run`, { method: 'POST' }).then((r) =>
      json<{ ok: boolean; session_id?: string | null; run_id?: string | null; job: ScheduledJob }>(r),
    ),
  integrationStatus: (projectId?: string) =>
    fetch(
      projectId
        ? `/api/integrations/status?project_id=${encodeURIComponent(projectId)}`
        : '/api/integrations/status',
    ).then((r) => json<IntegrationStatus>(r)),
  testIntegration: (
    service: 'jira' | 'confluence' | 'keycloak' | 'gitlab' | 'testrail',
    projectId?: string,
  ) =>
    fetch('/api/integrations/test', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ service, project_id: projectId || null }),
    }).then((r) =>
      json<{
        ok: boolean
        display_name?: string
        projects?: { key: string; name: string }[]
        spaces?: { key: string; name: string }[]
        suites?: { key: string; name: string }[]
      }>(r),
    ),
  createJiraIssue: (body: {
    summary: string
    description?: string
    issue_type?: string
    project_key?: string
    session_id?: string
    agent_project_id?: string
  }) =>
    fetch('/api/integrations/jira/issues', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then((r) => json<JiraIssueResult>(r)),
  createConfluencePage: (body: {
    title: string
    body_html?: string
    space_key?: string
    session_id?: string
    agent_project_id?: string
  }) =>
    fetch('/api/integrations/confluence/pages', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then((r) => json<ConfluencePageResult>(r)),

  // API Test Console
  listApiProjects: () => fetch('/api/api-test/projects').then((r) => json<ApiProject[]>(r)),
  createApiProject: (body: {
    name: string
    base_url?: string
    openapi_url?: string
    config?: ApiProjectConfig
  }) =>
    fetch('/api/api-test/projects', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then((r) => json<ApiProject>(r)),
  getApiProject: (id: string) =>
    fetch(`/api/api-test/projects/${id}`).then((r) => json<ApiProject>(r)),
  updateApiProject: (
    id: string,
    body: Partial<{ name: string; base_url: string; openapi_url: string; config: ApiProjectConfig }>,
  ) =>
    fetch(`/api/api-test/projects/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then((r) => json<ApiProject>(r)),
  deleteApiProject: (id: string) =>
    fetch(`/api/api-test/projects/${id}`, { method: 'DELETE' }).then((r) => json<{ ok: boolean }>(r)),
  listApiServices: (projectId: string) =>
    fetch(`/api/api-test/projects/${projectId}/services`).then((r) => json<ApiService[]>(r)),
  createApiService: (
    projectId: string,
    body: { key: string; name?: string; base_url?: string; openapi_url?: string; sort_order?: number },
  ) =>
    fetch(`/api/api-test/projects/${projectId}/services`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then((r) => json<ApiService>(r)),
  updateApiService: (
    projectId: string,
    serviceId: string,
    body: Partial<{ key: string; name: string; base_url: string; openapi_url: string; sort_order: number }>,
  ) =>
    fetch(`/api/api-test/projects/${projectId}/services/${serviceId}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then((r) => json<ApiService>(r)),
  deleteApiService: (projectId: string, serviceId: string) =>
    fetch(`/api/api-test/projects/${projectId}/services/${serviceId}`, { method: 'DELETE' }).then((r) =>
      json<{ ok: boolean }>(r),
    ),
  ingestApiService: (projectId: string, serviceId: string, url?: string) =>
    fetch(`/api/api-test/projects/${projectId}/services/${serviceId}/ingest`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url }),
    }).then((r) =>
      json<{
        project: ApiProject
        service?: ApiService
        endpoint_count: number
        security_schemes: ApiSecurityScheme[]
        drift: ApiDrift
        source?: string
      }>(r),
    ),
  ingestApiServiceUpload: (projectId: string, serviceId: string, file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return fetch(`/api/api-test/projects/${projectId}/services/${serviceId}/ingest/upload`, {
      method: 'POST',
      body: fd,
    }).then((r) =>
      json<{
        project: ApiProject
        service?: ApiService
        endpoint_count: number
        security_schemes: ApiSecurityScheme[]
        drift: ApiDrift
        source?: string
        mock_fixtures?: number
        collection_steps?: number
      }>(r),
    )
  },
  ingestApiProject: (id: string, url?: string) =>
    fetch(`/api/api-test/projects/${id}/ingest`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url }),
    }).then((r) =>
      json<{
        project: ApiProject
        endpoint_count: number
        security_schemes: ApiSecurityScheme[]
        drift: ApiDrift
      }>(r),
    ),
  ingestApiUpload: (id: string, file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return fetch(`/api/api-test/projects/${id}/ingest/upload`, { method: 'POST', body: fd }).then((r) =>
      json<{
        project: ApiProject
        endpoint_count: number
        security_schemes: ApiSecurityScheme[]
        drift: ApiDrift
        source?: string
        mock_fixtures?: number
        collection_steps?: number
      }>(r),
    )
  },
  ingestApiPostman: (id: string, file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return fetch(`/api/api-test/projects/${id}/ingest/postman`, { method: 'POST', body: fd }).then((r) =>
      json<{
        project: ApiProject
        endpoint_count: number
        security_schemes: ApiSecurityScheme[]
        drift: ApiDrift
        source: string
        mock_fixtures: number
        collection_steps: number
      }>(r),
    )
  },
  exportApiPostmanCollection: async (id: string) => {
    const r = await fetch(`/api/api-test/projects/${id}/export/postman`)
    if (!r.ok) {
      let detail = r.statusText
      try {
        const body = await r.json()
        detail = body?.detail || body?.message || detail
      } catch {
        /* ignore */
      }
      throw new Error(typeof detail === 'string' ? detail : 'Export failed')
    }
    const blob = await r.blob()
    const cd = r.headers.get('Content-Disposition') || ''
    const match = /filename="?([^"]+)"?/i.exec(cd)
    const filename = match?.[1] || 'api-assurance.postman_collection.json'
    return { blob, filename }
  },
  saveApiMockData: (id: string, mock_data: Record<string, unknown>) =>
    fetch(`/api/api-test/projects/${id}/mock-data`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mock_data }),
    }).then((r) => json<{ ok: boolean; fixture_count: number; mock_mode?: boolean }>(r)),
  saveApiRequestEdit: (
    id: string,
    body: {
      method: string
      path?: string
      path_template?: string
      operation_id?: string
      flow_name?: string
      headers?: Record<string, unknown> | null
      query?: Record<string, unknown> | null
      body?: unknown
      update_mock?: boolean
    },
  ) =>
    fetch(`/api/api-test/projects/${id}/request-edit`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then((r) =>
      json<{
        ok: boolean
        updated_steps: number
        updated_flows: string[]
        mock_updated: boolean
      }>(r),
    ),
  runApiStep: (
    id: string,
    body: {
      method: string
      path: string
      path_template?: string
      operation_id?: string
      flow_name?: string
      headers?: Record<string, unknown> | null
      query?: Record<string, unknown> | null
      body?: unknown
      captures?: Array<Record<string, unknown>>
      seed_var?: Record<string, unknown>
      expected_status?: number[]
      kind?: string
      use_auth?: boolean
      skip_auth?: boolean
    },
  ) =>
    fetch(`/api/api-test/projects/${id}/run-step`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then((r) =>
      json<{
        ok: boolean
        status: string
        auth_applied: boolean
        auth_schemes_ready: string[]
        use_auth: boolean
        mock_mode?: boolean
        warning?: string | null
        result: {
          status?: string
          latency_ms?: number
          error?: string | null
          assertions?: Array<Record<string, unknown>>
          request?: Record<string, unknown>
          response?: Record<string, unknown> | null
          captures?: Record<string, unknown>
        }
      }>(r),
    ),
  listApiEndpoints: (id: string) =>
    fetch(`/api/api-test/projects/${id}/endpoints`).then((r) => json<ApiEndpoint[]>(r)),
  getApiDrift: (id: string) =>
    fetch(`/api/api-test/projects/${id}/drift`).then((r) => json<ApiDrift>(r)),
  resetApiBaseline: (id: string) =>
    fetch(`/api/api-test/projects/${id}/baseline/reset`, { method: 'POST' }).then((r) =>
      json<{ ok: boolean; baseline_at?: string; drift: ApiDrift }>(r),
    ),
  listApiSecurity: (id: string) =>
    fetch(`/api/api-test/projects/${id}/security`).then((r) => json<ApiSecurityScheme[]>(r)),
  saveApiAuth: (
    id: string,
    body: {
      scheme_name: string
      type?: string
      client_id?: string
      client_secret?: string
      username?: string
      password?: string
      api_key?: string
      bearer_token?: string
      access_token?: string
      refresh_token?: string
      scope?: string
      redirect_uri?: string
    },
  ) =>
    fetch(`/api/api-test/projects/${id}/auth`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then((r) =>
      json<{
        scheme_name: string
        configured: boolean
        scheme_type?: string
        security?: ApiSecurityScheme[]
      }>(r),
    ),
  testApiConnection: (id: string, scheme_name?: string) =>
    fetch(`/api/api-test/projects/${id}/test-connection`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ scheme_name: scheme_name || undefined }),
    }).then((r) =>
      json<{
        ok: boolean
        reachable: boolean
        auth_applied: boolean
        auth_ok: boolean | null
        status_code: number | null
        latency_ms: number
        url: string
        method: string
        scheme_name?: string | null
        message: string
        error?: string | null
        body_preview?: string
        base_url?: string
      }>(r),
    ),
  exchangeApiToken: (
    id: string,
    body: { scheme_name: string; grant?: string; code?: string; redirect_uri?: string },
  ) =>
    fetch(`/api/api-test/projects/${id}/auth/token`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then((r) => json<{ ok: boolean; has_access_token?: boolean }>(r)),
  getApiAuthorizeUrl: (
    id: string,
    body: { scheme_name: string; redirect_uri: string; state?: string },
  ) =>
    fetch(`/api/api-test/projects/${id}/auth/authorize-url`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then((r) => json<{ authorize_url: string }>(r)),
  apiOAuthCallback: (
    id: string,
    body: { scheme_name: string; code: string; redirect_uri: string; state?: string },
  ) =>
    fetch(`/api/api-test/projects/${id}/oauth/callback`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then((r) => json<{ ok: boolean }>(r)),
  generateApiFlows: (id: string) =>
    fetch(`/api/api-test/projects/${id}/generate`, { method: 'POST' }).then((r) =>
      json<{
        count: number
        flows: ApiFlow[]
        spectrum?: Record<string, number>
        llm_used?: boolean
        ai_flows?: number
        ai_steps?: number
        ai_batches?: number
        ai_journeys?: number
        bodies_filled?: number
        source?: string
      }>(r),
    ),
  listApiFlows: (id: string) =>
    fetch(`/api/api-test/projects/${id}/flows`).then((r) => json<ApiFlow[]>(r)),
  startApiRun: (id: string, flow_ids?: string[]) =>
    fetch(`/api/api-test/projects/${id}/runs`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ flow_ids }),
    }).then((r) => json<ApiRun>(r)),
  getApiSchedule: (id: string) =>
    fetch(`/api/api-test/projects/${id}/schedule`).then((r) => json<ApiProjectSchedule>(r)),
  saveApiSchedule: (
    id: string,
    body: { enabled: boolean; schedule?: SchedulePreset; flow_ids?: string[] | null },
  ) =>
    fetch(`/api/api-test/projects/${id}/schedule`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then((r) => json<ApiProjectSchedule>(r)),
  runApiScheduleNow: (id: string) =>
    fetch(`/api/api-test/projects/${id}/schedule/run`, { method: 'POST' }).then((r) =>
      json<{ ok: boolean; run_id?: string | null; schedule: ApiProjectSchedule }>(r),
    ),
  listApiHistory: (id: string) =>
    fetch(`/api/api-test/projects/${id}/history`).then((r) => json<ApiRun[]>(r)),
  deleteApiRun: (projectId: string, runId: string) =>
    fetch(`/api/api-test/projects/${projectId}/runs/${runId}`, { method: 'DELETE' }).then((r) =>
      json<{ ok: boolean; id: string }>(r),
    ),
  clearApiHistory: (projectId: string) =>
    fetch(`/api/api-test/projects/${projectId}/history`, { method: 'DELETE' }).then((r) =>
      json<{ ok: boolean; deleted: number }>(r),
    ),
  getApiOverview: (id: string) =>
    fetch(`/api/api-test/projects/${id}/overview`).then((r) => json<ApiOverview>(r)),
  listApiAnomalies: (id: string) =>
    fetch(`/api/api-test/projects/${id}/anomalies`).then((r) => json<ApiAnomaly[]>(r)),
  getApiRun: (runId: string) =>
    fetch(`/api/api-test/runs/${runId}`).then((r) => json<ApiRun>(r)),
  getApiRunSteps: (runId: string) =>
    fetch(`/api/api-test/runs/${runId}/steps`).then((r) => json<ApiRunStep[]>(r)),
  getApiRunInsights: (runId: string) =>
    fetch(`/api/api-test/runs/${runId}/insights`).then((r) =>
      json<{
        run_id: string
        cached: boolean
        insights: NonNullable<ApiRun['summary']['insights']> & {
          recommendations?: string[]
        }
      }>(r),
    ),
  getApiRunReport: (runId: string) =>
    fetch(`/api/api-test/runs/${runId}/report`).then((r) =>
      json<{
        run_id: string
        status: string
        summary: Record<string, unknown>
        insights?: NonNullable<ApiRun['summary']['insights']>
        report_html?: string
        allure_results?: string
        report_dir?: string
        report_url?: string
        has_report?: boolean
      }>(r),
    ),
  apiRunReportViewUrl: (runId: string) => `/api/api-test/runs/${runId}/report/view`,
  apiRunReportDownloadUrl: (runId: string) => `/api/api-test/runs/${runId}/report/download`,

  // QE Agent Console
  listQeProjects: () => fetch('/api/qe/projects').then((r) => json<QeProject[]>(r)),
  createQeProject: (body: { name: string; config?: Partial<QeProjectConfig> }) =>
    fetch('/api/qe/projects', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then((r) => json<QeProject>(r)),
  getQeProject: (id: string) => fetch(`/api/qe/projects/${id}`).then((r) => json<QeProject>(r)),
  updateQeProject: (id: string, body: { name?: string; config?: Partial<QeProjectConfig> }) =>
    fetch(`/api/qe/projects/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then((r) => json<QeProject>(r)),
  deleteQeProject: (id: string) =>
    fetch(`/api/qe/projects/${id}`, { method: 'DELETE' }).then((r) => json<{ ok: boolean; id: string }>(r)),
  testQeConnection: (id: string) =>
    fetch(`/api/qe/projects/${id}/test-connection`, { method: 'POST' }).then((r) =>
      json<{ ok: boolean; message?: string; user?: string }>(r),
    ),
  testQeIntegration: (id: string, service: 'testrail' | 'jira' | 'confluence') =>
    fetch(`/api/qe/projects/${id}/integrations/test`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ service }),
    }).then((r) =>
      json<{
        ok: boolean
        service?: string
        display_name?: string
        projects?: Array<{ id?: string; key?: string; name?: string }>
        message?: string
      }>(r),
    ),
  listQeRepos: (id: string) =>
    fetch(`/api/qe/projects/${id}/repos`).then((r) => json<Array<{ id: string; name: string }>>(r)),
  listQeMergeRequests: (id: string, state: 'opened' | 'merged' | 'closed' = 'opened', sync = true) =>
    fetch(`/api/qe/projects/${id}/merge-requests?state=${state}&sync=${sync}`).then((r) =>
      json<QeMergeRequest[]>(r),
    ),
  analyzeQeMergeRequest: (id: string, mrRef: string) =>
    fetch(`/api/qe/projects/${id}/merge-requests/${encodeURIComponent(mrRef)}/analyze`, {
      method: 'POST',
    }).then((r) => json<QeAnalysisResult>(r)),
  analyzeQeMergeRequestsBulk: (id: string, mrRefs: string[]) =>
    fetch(`/api/qe/projects/${id}/merge-requests/analyze-bulk`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mr_refs: mrRefs }),
    }).then((r) =>
      json<{
        ok: boolean
        total: number
        succeeded: number
        results: Array<QeAnalysisResult & { ok: boolean; mr_ref: string; error?: string }>
      }>(r),
    ),
  runQeMergeRequest: (id: string, mrRef: string, body?: QeRunOptions) =>
    fetch(`/api/qe/projects/${id}/merge-requests/${encodeURIComponent(mrRef)}/run`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {}),
    }).then((r) => json<QeRun>(r)),
  runQeMergeRequestsBulk: (id: string, mrRefs: string[], body?: QeRunOptions) =>
    fetch(`/api/qe/projects/${id}/merge-requests/run-bulk`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mr_refs: mrRefs, ...(body || {}) }),
    }).then((r) => json<{ ok: boolean; total: number; runs: QeRun[] }>(r)),
  listQeTests: (id: string, source?: string) => {
    const q = source ? `?source=${encodeURIComponent(source)}` : ''
    return fetch(`/api/qe/projects/${id}/tests${q}`).then((r) => json<QeTest[]>(r))
  },
  getQeTestsTree: (id: string) =>
    fetch(`/api/qe/projects/${id}/tests/tree`).then((r) => json<QeTestTree>(r)),
  getQeTestScript: (projectId: string, testId: string) =>
    fetch(`/api/qe/projects/${projectId}/tests/${testId}/script`).then((r) => json<QeTestScript>(r)),
  getQeScript: (projectId: string, ref: QeScriptRef) => {
    const params = new URLSearchParams({ type: ref.type })
    if (ref.type === 'library') params.set('test_id', ref.test_id)
    if (ref.type === 'generated') {
      params.set('run_id', ref.run_id)
      params.set('file', ref.file)
    }
    if (ref.type === 'runner') params.set('file', ref.file)
    return fetch(`/api/qe/projects/${projectId}/scripts?${params}`).then((r) => json<QeTestScript>(r))
  },
  reindexQeTests: (id: string) =>
    fetch(`/api/qe/projects/${id}/tests/reindex`, { method: 'POST' }).then((r) =>
      json<{ ok: boolean; indexed: number }>(r),
    ),
  deleteQeTest: (projectId: string, testId: string) =>
    fetch(`/api/qe/projects/${projectId}/tests/${testId}`, { method: 'DELETE' }).then((r) =>
      json<{ ok: boolean; id: string }>(r),
    ),
  learnQeNow: (id: string) =>
    fetch(`/api/qe/projects/${id}/learn`, { method: 'POST' }).then((r) =>
      json<{ ok: boolean; promoted: number }>(r),
    ),
  runQeFullSuite: (
    id: string,
    body?: { mr_ref?: string; review_url?: string; headed?: boolean },
  ) =>
    fetch(`/api/qe/projects/${id}/full-suite/run`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {}),
    }).then((r) => json<QeRun>(r)),
  listQeHistory: (id: string) => fetch(`/api/qe/projects/${id}/history`).then((r) => json<QeRun[]>(r)),
  clearQeHistory: (id: string) =>
    fetch(`/api/qe/projects/${id}/history`, { method: 'DELETE' }).then((r) =>
      json<{ ok: boolean; deleted: number }>(r),
    ),
  getQeRun: (runId: string) => fetch(`/api/qe/runs/${runId}`).then((r) => json<QeRun>(r)),
  getQeRunEvents: (runId: string) => fetch(`/api/qe/runs/${runId}/events`).then((r) => json<Event[]>(r)),
  cancelQeRun: (runId: string) =>
    fetch(`/api/qe/runs/${runId}/cancel`, { method: 'POST' }).then((r) => json<QeRun>(r)),
  getQeRunReport: (runId: string) =>
    fetch(`/api/qe/runs/${runId}/report`).then((r) =>
      json<{ run_id: string; status: string; stage?: string; summary: Record<string, unknown>; report_html_path?: string; report_url?: string }>(r),
    ),
  qeRunReportViewUrl: (runId: string) => `/api/qe/runs/${runId}/report/view`,
  postQeComment: (runId: string, text?: string) =>
    fetch(`/api/qe/runs/${runId}/comment`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text: text || undefined }),
    }).then((r) => json<{ ok: boolean }>(r)),
  getQeSchedule: (id: string) =>
    fetch(`/api/qe/projects/${id}/schedule`).then((r) => json<QeProjectSchedule>(r)),
  saveQeSchedule: (
    id: string,
    body: {
      enabled: boolean
      schedule: SchedulePreset
      mr_ref?: string | null
      auto_run_mode?: QeAutoRunMode | string
    },
  ) =>
    fetch(`/api/qe/projects/${id}/schedule`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then((r) => json<QeProjectSchedule>(r)),
  runQeScheduleNow: (id: string) =>
    fetch(`/api/qe/projects/${id}/schedule/run`, { method: 'POST' }).then((r) =>
      json<{
        ok: boolean
        run_id?: string | null
        auto_run_mode?: string
        schedule: QeProjectSchedule
      }>(r),
    ),
}
