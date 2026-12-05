from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class CreateSessionRequest(BaseModel):
    task: str = Field(min_length=1)
    model: str | None = None
    llm_provider: Literal["local", "openai", "anthropic"] | None = None
    # Per-run override of Settings → Application URL
    runtime_url: str | None = None
    project_id: str | None = None


class MessageRequest(BaseModel):
    content: str = Field(min_length=1)


class SessionControlRequest(BaseModel):
    action: Literal["pause", "resume", "stop"]


class HumanInputRequest(BaseModel):
    value: str = Field(min_length=1)
    request_id: str | None = None


class SettingsUpdate(BaseModel):
    llm_provider: Literal["local", "browser_use", "openai", "anthropic"] | None = None
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str | None = None
    llm_models: dict[str, list[str]] | None = None
    llm_vision_mode: Literal["auto", "on", "off"] | None = None
    llm_use_vision: bool | None = None  # legacy → maps to on/off
    llm_temperature: float | None = Field(default=None, ge=0.0, le=1.0)
    llm_use_vision_reset: bool | None = None  # legacy: treat as auto
    browser_use_api_key: str | None = None
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    headless: bool | None = None
    screenshot_archive: Literal["always", "on_failure", "never"] | None = None
    screenshot_archive_user_set: bool | None = None
    browser_engine: Literal["chromium", "chrome", "custom"] | None = None
    browser_executable: str | None = None
    application_url: str | None = None
    max_concurrent_agents: int | None = Field(default=None, ge=1, le=8)
    ui_theme: (
        Literal[
            "dark",
            "light",
            "system",
            "midnight",
            "ocean",
            "nord",
            "ember",
            "rose",
            "solar",
            "matcha",
        ]
    | None
    ) = None
    ui_locale: Literal["en", "ar", "hi"] | None = None
    ui_font: Literal["inter", "system", "source", "plex", "serif", "mono"] | None = None
    ui_font_size: Literal["sm", "md", "lg", "xl"] | None = None
    ui_console_agentbrowser: bool | None = None
    ui_console_a2a: bool | None = None
    ui_console_redteam: bool | None = None
    ui_console_apitest: bool | None = None
    ui_console_qeagent: bool | None = None
    ui_sidebar_collapsed: bool | None = None
    ui_sidebar_width: int | None = Field(default=None, ge=160, le=1200)
    ui_right_panel_hidden: bool | None = None
    ui_right_panel_width: int | None = Field(default=None, ge=160, le=1200)
    api_test_selected_project_id: str | None = None
    agent_browser_selected_project_id: str | None = None
    a2a_selected_project_id: str | None = None
    redteam_selected_project_id: str | None = None
    qe_selected_project_id: str | None = None
    # Atlassian — server/Data Center (default) or cloud
    atlassian_deployment: Literal["server", "cloud"] | None = None
    jira_auth_type: Literal["password", "pat"] | None = None
    jira_base_url: str | None = None
    jira_email: str | None = None  # username on Server password mode; email on Cloud
    jira_api_token: str | None = None  # password or PAT on Server; API token on Cloud
    jira_project_key: str | None = None
    confluence_auth_type: Literal["password", "pat"] | None = None
    confluence_base_url: str | None = None
    confluence_email: str | None = None
    confluence_api_token: str | None = None
    confluence_space_key: str | None = None
    # Keycloak SSO
    keycloak_enabled: bool | None = None
    keycloak_base_url: str | None = None
    keycloak_realm: str | None = None
    keycloak_client_id: str | None = None
    keycloak_client_secret: str | None = None
    keycloak_username: str | None = None
    keycloak_password: str | None = None
    keycloak_redirect_uri: str | None = None


class LlmTestRequest(BaseModel):
    """Optional form overrides for testing before save."""

    llm_provider: Literal["local", "openai", "anthropic"] | None = None
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str | None = None
    llm_vision_mode: Literal["auto", "on", "off"] | None = None
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None


class JiraIssueRequest(BaseModel):
    summary: str = Field(min_length=1, max_length=255)
    description: str = ""
    issue_type: str = "Bug"
    project_key: str | None = None
    labels: list[str] | None = None
    session_id: str | None = None
    agent_project_id: str | None = None


class ConfluencePageRequest(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    body_html: str = ""
    space_key: str | None = None
    session_id: str | None = None
    agent_project_id: str | None = None


class IntegrationTestRequest(BaseModel):
    service: Literal["jira", "confluence", "keycloak", "gitlab", "testrail"] = "jira"
    project_id: str | None = None


class GitLabIssueRequest(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    description: str = ""
    project_id: str | None = None
    gitlab_project_id: str | None = None
    session_id: str | None = None
    agent_project_id: str | None = None


class SessionOut(BaseModel):
    id: str
    title: str
    task: str
    status: str
    model: str | None = None
    llm_provider: str | None = None
    created_at: str
    updated_at: str
    error: str | None = None
    step_count: int = 0
    current_url: str | None = None


class EventOut(BaseModel):
    id: str
    session_id: str
    type: str
    payload: dict[str, Any]
    created_at: str


class MessageOut(BaseModel):
    id: str
    session_id: str
    role: str
    content: str
    created_at: str


class FileEntry(BaseModel):
    path: str
    name: str
    is_dir: bool
    size: int | None = None


class FileContent(BaseModel):
    path: str
    content: str


SchedulePreset = Literal["every_hour", "every_day", "every_week"]


class CreateScheduledJobRequest(BaseModel):
    task: str = Field(default="", min_length=0)
    name: str | None = None
    schedule: SchedulePreset = "every_hour"
    model: str | None = None
    llm_provider: str | None = None
    max_steps: int = Field(default=100, ge=1, le=500)
    start_url: str | None = None
    system_prompt: str | None = None
    job_type: Literal["agent", "api_test", "qe_regression"] = "agent"
    payload: dict[str, Any] | None = None
    enabled: bool = True
    project_id: str | None = None


class UpdateScheduledJobRequest(BaseModel):
    task: str | None = None
    name: str | None = None
    schedule: SchedulePreset | None = None
    model: str | None = None
    llm_provider: str | None = None
    max_steps: int | None = Field(default=None, ge=1, le=500)
    start_url: str | None = None
    system_prompt: str | None = None
    enabled: bool | None = None
    job_type: Literal["agent", "api_test", "qe_regression"] | None = None
    payload: dict[str, Any] | None = None
    project_id: str | None = None


class AgentProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    config: dict[str, Any] | None = None


class AgentProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    config: dict[str, Any] | None = None


class A2AProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    config: dict[str, Any] | None = None


class A2AProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    config: dict[str, Any] | None = None


class A2ARunCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    status: str = "completed"
    verdict: str | None = None
    step_count: int = 0
    session_id: str | None = None


class RedTeamProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    config: dict[str, Any] | None = None


class RedTeamProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    config: dict[str, Any] | None = None


class RedTeamAttemptCreate(BaseModel):
    attack: str = Field(min_length=1, max_length=200)
    category: str = "prompt_injection"
    severity: str = "medium"
    result: Literal["bypassed", "blocked"] = "blocked"
    session_id: str | None = None
    turns: int = 0


class ScheduledJobOut(BaseModel):
    id: str
    name: str | None = None
    task: str
    schedule: str
    model: str | None = None
    llm_provider: str | None = None
    max_steps: int = 100
    start_url: str | None = None
    system_prompt: str | None = None
    enabled: bool = True
    status: str = "active"
    last_run_at: str | None = None
    next_run_at: str | None = None
    last_session_id: str | None = None
    last_run_id: str | None = None
    last_error: str | None = None
    job_type: str = "agent"
    payload: dict[str, Any] | None = None
    created_at: str
    updated_at: str
    workspace: str = "schedular"


class ApiProjectScheduleUpdate(BaseModel):
    """Enable/configure nightly (or other) API suite via scheduled_jobs."""

    enabled: bool = True
    schedule: SchedulePreset = "every_day"
    flow_ids: list[str] | None = None


# ── API Test Console ─────────────────────────────────────────────────────────


class ApiProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    base_url: str = ""
    openapi_url: str = ""
    config: dict[str, Any] | None = None


class ApiProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    base_url: str | None = None
    openapi_url: str | None = None
    config: dict[str, Any] | None = None


class ApiIngestRequest(BaseModel):
    url: str | None = None


class ApiServiceCreate(BaseModel):
    key: str = Field(min_length=1, max_length=64)
    name: str = ""
    base_url: str = ""
    openapi_url: str = ""
    sort_order: int | None = None


class ApiServiceUpdate(BaseModel):
    key: str | None = Field(default=None, min_length=1, max_length=64)
    name: str | None = None
    base_url: str | None = None
    openapi_url: str | None = None
    sort_order: int | None = None


class ApiAuthUpdate(BaseModel):
    scheme_name: str = Field(min_length=1)
    type: str | None = None  # apiKey | http | bearer | basic | oauth2
    client_id: str | None = None
    client_secret: str | None = None
    username: str | None = None
    password: str | None = None
    api_key: str | None = None
    bearer_token: str | None = None
    access_token: str | None = None
    refresh_token: str | None = None
    scope: str | None = None
    redirect_uri: str | None = None
    param_name: str | None = None


class ApiTokenRequest(BaseModel):
    scheme_name: str = Field(min_length=1)
    grant: str | None = None
    code: str | None = None
    redirect_uri: str | None = None


class ApiTestConnectionRequest(BaseModel):
    scheme_name: str | None = None


class ApiAuthorizeRequest(BaseModel):
    scheme_name: str = Field(min_length=1)
    redirect_uri: str = Field(min_length=1)
    state: str = "api-test"


class ApiOAuthCallback(BaseModel):
    scheme_name: str = Field(min_length=1)
    code: str = Field(min_length=1)
    redirect_uri: str = Field(min_length=1)
    state: str | None = None


class ApiRunRequest(BaseModel):
    flow_ids: list[str] | None = None


class ApiRequestEdit(BaseModel):
    """Edit saved request payload for matching flow step(s)."""

    operation_id: str | None = None
    method: str = Field(min_length=1)
    path: str = ""
    path_template: str | None = None
    flow_name: str | None = None
    headers: dict[str, Any] | None = None
    query: dict[str, Any] | None = None
    body: Any = None
    update_mock: bool = True


class QeProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    config: dict[str, Any] | None = None


class QeProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    config: dict[str, Any] | None = None


class QeRunRequest(BaseModel):
    reuse_only: bool | None = None
    generate: bool | None = None
    review_url: str | None = None
    post_comment: bool | None = None
    headed: bool | None = None


class QeBulkMrRequest(BaseModel):
    """Start analyze or run for several merge/pull request refs at once."""

    mr_refs: list[str] = Field(min_length=1, max_length=20)
    reuse_only: bool | None = None
    generate: bool | None = None
    review_url: str | None = None
    post_comment: bool | None = None
    headed: bool | None = None


class QeCommentRequest(BaseModel):
    text: str | None = None


class QeIntegrationTestRequest(BaseModel):
    """Test TestRail / Jira / Confluence credentials stored on a QE project."""

    service: str = Field(pattern="^(testrail|jira|confluence)$")


class QeProjectScheduleUpdate(BaseModel):
    enabled: bool = True
    schedule: SchedulePreset = "every_day"
    mr_ref: str | None = None
    # off | latest | all_open | after_merge — automatic target when the schedule fires
    auto_run_mode: str | None = None


class QeFullSuiteRunRequest(BaseModel):
    """Post-merge full regression: build library cases then execute all of them."""

    mr_ref: str | None = None
    review_url: str | None = None  # overrides post_merge_url for this run
    headed: bool | None = None


class ApiSingleStepRunRequest(BaseModel):
    """Execute one endpoint/step against the project base URL with auth applied."""

    method: str = Field(min_length=1)
    path: str = Field(min_length=1)
    path_template: str | None = None
    operation_id: str | None = None
    flow_name: str | None = None
    headers: dict[str, Any] | None = None
    query: dict[str, Any] | None = None
    body: Any = None
    captures: list[dict[str, Any]] | None = None
    seed_var: dict[str, Any] | None = None
    expected_status: list[int] | None = None
    kind: str | None = "e2e"
    # Default True: single-step runs use configured authorize credentials
    use_auth: bool = True
    skip_auth: bool = False
