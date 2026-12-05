# AI Assurance Platform

A local web app for browser agents: task queue, agent sessions, live step logs, browser screenshots, workspace files, and settings — powered by the open-source .

## Features

- **New Agent** — queue a natural-language browser task
- **Session history** — Postgres-backed runs with status
- **Scheduled Jobs** — recurring agent tasks (no workspace picker; files use `schedular/`)
- **Live timeline** — thoughts/actions streamed over WebSocket
- **Browser preview** — per-step screenshots
- **Files tab** — session workspace downloads / generated files
- **Settings** — local LLM (LM Studio / Ollama) or cloud keys (Browser Use / OpenAI / Anthropic); browser engine (Chromium / local Chrome / custom path)
- **Jira & Confluence** — connect self-hosted Server/Data Center (or Cloud) in Settings, then log issues from chat (`log this to Jira: …`) or the **Log issue** button on a session
- **API Test Console** — ingest OpenAPI/Swagger, discover OAuth2/`securitySchemes`, generate the full testing spectrum (contract, E2E, edge, negative, security, load), run with variable passing + assertions, schema drift, anomalies, flaky detection, and Allure results under `data/api_test_reports/`
- **QE Agent Console** — connect a GitLab or GitHub project you want to test, sync its merge/pull requests, analyze a diff for affected features and risk, reuse or AI-generate real Playwright Test specs, run them against a review environment, and get an evidence-backed HTML report (traces, screenshots) plus an optional MR/PR comment. Learns from merged MRs by promoting passing generated specs into the project's permanent test library, and supports a recurring regression schedule.

  ```bash
  # Example: Petstore E2E + Allure-style HTML report
  cd backend && uv run python scripts/run_petstore_e2e.py
  open ../data/api_test_reports/latest/index.html
  # Optional classic Allure UI (requires Java):
  # npx allure generate ../data/api_test_reports/latest/allure-results -o /tmp/allure --clean && npx allure open /tmp/allure
  ```

## Requirements

- Python **3.11+** (managed via `uv`)
- Node.js 18+
- **Postgres 16+** (local Docker Compose or any `DATABASE_URL`)
- Docker (optional but recommended for local Postgres)
- A browser: Playwright Chromium (default), installed Google Chrome, or a custom binary path
- An LLM:
  - **Local:** LM Studio or Ollama with tool calling + context ≥ 16k
  - **Cloud:**  `OPENAI_API_KEY`, or `ANTHROPIC_API_KEY`
- **QE Agent Console only:** outbound network to GitLab/GitHub APIs and to the MR’s deployed review/preview URL; Playwright runner (`npm install` + Chromium) under `data/qe_workspaces/<project_id>/runner/`. Git clone is **optional** (`clone_repo_for_run`) — open-MR testing uses MR description, diff, and the temp app link from the MR.

## Setup

```bash
cd ~/AgentBrower

# Postgres (local)
docker compose up -d postgres

# Backend (uv sync installs API Test deps: pyyaml, jsonschema, jsonpath-ng, httpx, …)
cd backend
cp .env.example .env          # edit LLM settings + DATABASE_URL
uv sync --python 3.12
uv run browser-use install    # or: uvx playwright install chromium
uv run uvicorn app.main:app --host 127.0.0.1 --port 8742 --reload

# Frontend (separate terminal)
cd ../frontend
npm install
npm run dev
```

`./start.sh` brings up Compose Postgres (if Docker is available), runs `uv sync`, then starts API + UI.

Default `DATABASE_URL`: `postgresql://aia:aia@127.0.0.1:5432/aia`. Point it at any Postgres for shared / multi-user deployments.

To copy an old SQLite `data/app.db` into Postgres once:

```bash
cd backend && uv run python scripts/migrate_sqlite_to_postgres.py
```

Open **http://127.0.0.1:5173**

Or from the repo root (own terminal — not a restricted sandbox):

```bash
./start.sh
```

> **Chrome crashes:** The launcher starts the selected browser via CDP (default: Playwright Chromium / `chrome-headless-shell`). If Chromium still SIGABRTs, you are almost certainly starting the API **from Cursor** — on macOS that often kills child Chromium. Quit embedded servers and run `./start.sh` from **Terminal.app / iTerm** instead. Install Playwright browsers with `cd backend && uv run browser-use install`, or switch **Settings → Browser engine** to Local Chrome / custom path.

## LLM configuration

Edit `backend/.env` or use **Settings** in the UI.

### Local (default)

```env
LLM_PROVIDER=local
LLM_BASE_URL=http://localhost:1234/v1
LLM_API_KEY=lm-studio
LLM_MODEL=your-model-id
```

For Ollama, typically `LLM_BASE_URL=http://localhost:11434/v1`.

### Browser Use Cloud models

```env
LLM_PROVIDER=browser_use
BROWSER_USE_API_KEY=bu_...
LLM_MODEL=bu-latest
```

### OpenAI / Anthropic

```env
LLM_PROVIDER=openai
OPENAI_API_KEY=sk-...
LLM_MODEL=gpt-4o
```

## QE Agent Console

Lets a QE engineer use this platform to test **their own external project's** merge/pull requests — it does not test the AI Assurance Platform codebase itself.

1. Open the **QE Agent** console (sidebar) → **New project**, then go to **Configuration**:
   - **Source control provider** — `gitlab` or `github`
   - **Base URL** — e.g. `https://gitlab.com` or your self-hosted GitLab URL; `https://api.github.com` or a GitHub Enterprise host for GitHub
   - **Access token** — a GitLab personal/project access token (`read_api`, `read_repository`, and `write_repository`/comment scopes as needed) or a GitHub fine-grained/PAT with `contents:read`, `pull_requests:read/write`, `deployments:read`
   - **Repository** — GitLab `group/project` (or numeric project id) / GitHub `owner/repo`
   - **Default branch**, **review environment URL template** (used when a merge request has no detected review-app deployment URL), **test file globs** (default `**/*.spec.ts`), **run timeout**, and toggles for AI test generation, reuse-only mode, and posting the evidence summary as an MR/PR comment
   - **App login credentials** — username/password for the app under test (injected as `QE_LOGIN_USERNAME` / `QE_LOGIN_PASSWORD`; smoke specs call `loginIfConfigured()` when a login form is present)
   - Click **Test SCM connection** to verify, then save
   - Optional integrations (each with enable toggle + **Test connection**):
     - **TestRail** — base URL, email, API key, project/suite IDs; flags to sync cases into the Tests library and push pass/fail after runs
     - **Jira** — Cloud/Server deployment, base URL, email/username, API token, project key; link runs to related issues
     - **Confluence** — base URL, credentials, space key; optionally publish evidence summaries
2. **Merge Requests** tab — syncs open/merged/closed MRs from the connected repo. **Analyze** runs diff-based feature/risk detection and builds a reuse-vs-generate coverage plan (no execution); **Run** executes the full pipeline.
3. Pipeline stages (streamed live over `/ws/qe-runs/{run_id}`): `fetch_mr → (optional checkout) → analyze → coverage → generate → execute → report`. Open MRs are tested against the **deployed review app URL** resolved from GitLab Review Apps / GitHub deployments, a link in the MR description, or `review_url_template` (`{mr_iid}`, `{branch}`, …). Diff + description come from the SCM API — **no clone by default**. Set **Clone repo on every run** only if you need a fresh on-disk index of existing specs.
4. **Runs** tab — live stage log + final Playwright pass/fail per test, with a link to the full evidence HTML report (trace/screenshot/video via Playwright's own HTML reporter) and a **Post comment to MR** action.
5. **Tests** tab — dashboard/table (smoke/regression/sanity filters) plus tree view of indexed repo specs and AI-generated specs promoted after **Learn from merged MRs** (or the nightly `qe_regression` scheduled job).
6. **Manual + automatic MR runs** — on **Merge Requests**, select and Analyze/Run any time. In **Configuration → Automatic MR runs**, enable a schedule (`every_hour` / `every_day` / `every_week`) and choose the target: **latest open MR**, a **specific IID**, **all open MRs in parallel**, or **after merge** (promote/build the full test library, then run every library case against **Post-merge / staging URL**). “Build & run full suite” does the same manually; jobs appear on Scheduled Jobs as `qe_regression`.

AI-generated Playwright specs are gated before they ever run: they must import only from `@playwright/test` and must not reference `require(`, `child_process`, `process.env`, `fs.`, or `eval(`.

**Self-heal (on by default):** if a Playwright spec fails against the review app, the runner applies heuristic locator fixes and an LLM rewrite, then re-runs only the healed specs (see Configuration → Self-heal). Recovered tests are marked `self_healed` in the run report.

## API

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/api/health` | Health check |
| GET/POST | `/api/sessions` | List / create |
| GET | `/api/sessions/{id}` | Session detail |
| POST | `/api/sessions/{id}/messages` | Follow-up message |
| POST | `/api/sessions/{id}/control` | pause / resume / stop |
| GET | `/api/sessions/{id}/files` | Workspace listing |
| GET/PUT | `/api/settings` | LLM settings |
| GET/POST | `/api/scheduled-jobs` | List / create scheduled jobs |
| PATCH/DELETE | `/api/scheduled-jobs/{id}` | Update / delete job |
| POST | `/api/scheduled-jobs/{id}/run` | Run job immediately |
| WS | `/ws/sessions/{id}` | Live events |
| GET/POST | `/api/qe/projects` | List / create QE Agent projects |
| PATCH/DELETE | `/api/qe/projects/{id}` | Update / delete a QE project |
| POST | `/api/qe/projects/{id}/test-connection` | Verify SCM credentials |
| GET | `/api/qe/projects/{id}/merge-requests` | Sync + list merge/pull requests |
| POST | `/api/qe/projects/{id}/merge-requests/{mr}/analyze` | Diff analysis + coverage plan (no execution) |
| POST | `/api/qe/projects/{id}/merge-requests/{mr}/run` | Start a full regression run |
| GET | `/api/qe/projects/{id}/tests` | Indexed/promoted test library |
| POST | `/api/qe/projects/{id}/learn` | Promote passing tests from merged MRs |
| GET/PUT | `/api/qe/projects/{id}/schedule` | Recurring regression schedule |
| GET | `/api/qe/runs/{id}` / `/api/qe/runs/{id}/report` | Run status / evidence report |
| POST | `/api/qe/runs/{id}/cancel` \| `/comment` | Cancel a run / post MR comment |
| WS | `/ws/qe-runs/{run_id}` | Live run events |

## Layout

```
browser-use/
  backend/app/     # FastAPI + queue + browser-use runner
  frontend/        # Vite + React + Tailwind UI
  schedular/       # Default file folder for scheduled jobs
  data/            # Per-session screenshots/workspace + API reports (gitignored)
  docker-compose.yml  # Local Postgres 16
```

Structured data lives in **Postgres** via `DATABASE_URL`:

- Sessions, settings, jobs, API test metadata (`app_settings`, …)
- Screenshots / workspace files (`session_blobs`)
- API test reports (`api_run_blobs`)
- QE Agent projects, merge requests, runs, indexed tests (`qe_projects`, `qe_merge_requests`, `qe_runs`, `qe_tests`, …) and evidence reports (`qe_run_blobs`); optional git clones (when `clone_repo_for_run`) and the per-project Playwright runner live under `data/qe_workspaces/<project_id>/`

`.env` keeps infrastructure (`DATABASE_URL`, host/port, `DATA_DIR`) plus optional first-boot seeds. `data/` is only an ephemeral working cache for the browser agent (real file paths); the API serves blobs from Postgres.

Import an existing `data/` tree once:

```bash
cd backend && uv run python scripts/migrate_data_dir_to_postgres.py
```

## Notes

- Concurrent agents limited by `MAX_CONCURRENT_AGENTS` (default 2).
- Scheduled jobs poll every ~15s and enqueue agent sessions, API Test suite runs, or QE Agent regressions depending on `job_type`; agent job files default to `schedular/` (no workspace picker).
- Screenshot stream is per-step (not 24fps VNC).
- QE Agent project access tokens are masked (`abc••••yz`) in API responses; re-saving a project's configuration without editing the token keeps the existing value.
