# DaaS Engine — automated weekly reports from a sales export

[![CI](https://github.com/emsior/daas-engine/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/emsior/daas-engine/actions/workflows/ci.yml)
[![OPSEC](https://github.com/emsior/daas-engine/actions/workflows/opsec.yml/badge.svg?branch=main)](https://github.com/emsior/daas-engine/actions/workflows/opsec.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Weekly KPI reports from CSV/XLSX sales exports. FastAPI + DuckDB engine, Next.js cockpit, REST API and built-in MCP server (OAuth 2.1) for AI assistants.

A client sends a CSV or XLSX export; the engine maps the columns of a sales export, loads it into DuckDB, computes KPIs and anomalies, and returns a ready-to-send HTML report with week-over-week deltas and a plain-language summary.

**Status:** v2.0.0, released on 30.12.2026 (tag `v2.0.0`; [release notes](https://github.com/emsior/daas-engine/releases/tag/v2.0.0), [changelog](CHANGELOG.md)).
The default mode is `selfhost`; the web cockpit, e-mail link sign-in, organization roles, weekly export reminders and OAuth 2.1 for MCP need `DAAS_MODE=cloud`.
**Stack:** Python 3.11+ (CI: 3.11, 3.12, 3.13) · FastAPI · pandas · DuckDB · Next.js · Docker

Built and maintained by Proch PC with AI coding agents ([how](docs/PROCESS.md)) · [MIT](LICENSE)

▶ [Demo video](docs/daas_demo.mp4) (50 s, no sound, Polish captions; the v0.3 self-hosted flow with n8n, recorded before the cockpit).

*[Polski README →](README.pl.md)*

![HTML report generated from a client file (client_export_pl.csv): summary, the verdict "preliminary margin (incl. pending)" and the "basis for conclusions" section that lists which amounts enter the result](docs/demo_report.png)

## Choose your path

| Path | When | Section |
|---|---|---|
| Docker | Docker is installed: local selfhost with n8n, or a cloud VPS | [Selfhost + n8n](#quickstart--docker-compose-selfhost-with-n8n) · [Cloud on a VPS](#quickstart--docker-compose-cloud-one-vps) |
| pip (no Docker) | Linux or macOS, Python 3.11+ (`python3`; many systems have no `python`) | [pip quickstart](#quickstart--pip-no-docker) |
| Windows | Python, no Docker | [Windows](#windows) |

Every quickstart starts with `git clone`; skip that line if you already have the repository.

---

## What you get

- **A weekly report from your own file.** Revenue, cost, profit, margin, average order value, loss-making orders, anomalies, week-over-week deltas and a "practical takeaways" section. Numbers come only from your file. Output: HTML (print to PDF), Markdown and JSON. The default sample report is in Polish. Report language: for an organization with locale `en` only the report title is in English and data tables show raw field names (`week_start`, `margin_pct`) as column headers; the section headings, the verdict, the summary-metrics table, the "practical takeaways", the template summary and the HTML header and footer stay in Polish. The `uksc_evidence` report is Polish only.
- **A cockpit** (cloud mode). Sign in with a link sent by e-mail (no passwords), drop a file, watch the progress, open the report, keep an archive. A "check yourself" box computes the SHA-256 of a downloaded report in your browser; the file is not uploaded.
- **An API** with a key per organization, scopes, live progress (Server-Sent Events) and signed webhooks. Examples: [`docs/API.md`](docs/API.md).
- **Agent access (MCP).** MCP clients such as Claude and ChatGPT can connect via OAuth 2.1 (cloud mode) or with an API key and query the reports. See [Agent access (MCP)](#agent-access-mcp).
- **A collector of artifacts and a status report.** A read-only PowerShell collector (`tools/uksc-collector.ps1`) gathers technical settings of a Windows workstation into a hashed JSON package; the report lists control, requirement (UKSC/NIS2), status and artifact hash.
- **Your data stays yours.** Each organization has its own data directory and its own DuckDB file; uploads expire after a retention period you set; nothing is sent to an AI provider unless you opt in.

### Two modes, one code base

| | `selfhost` | `cloud` |
|---|---|---|
| For | you run everything on your own server or PC | PPC hosts it, or you host the multi-organization service |
| Organizations | one (`default`) | many, with members and roles |
| Sign-in | one instance key (`X-API-Key`) | e-mail link for people, API keys for machines |
| Run | `POST /run` (synchronous) or API v1 jobs | API v1 jobs (asynchronous, SSE progress) |
| Cockpit | none (the cockpit needs `cloud`) | included (`web/`) |
| Start | `docker compose up` at the repository root, or `pip` | `deploy/compose.yml` on a VPS |

Design constraints that shaped it:

- **A missing API key is not an error.** Every external source degrades to a fixture instead of failing. The pipeline always produces a report; the reason for any degradation is returned in `source_detail`.
- **Column mapping for sales exports.** The mapper maps the columns of a sales export to one order schema using Polish and English header aliases, so headers are detected, not configured: `Wartość brutto`, `Kwota` and `Revenue` all map to `revenue`.
- **The report is the product.** Output is a self-contained HTML file a client can open, not a dashboard they have to learn.

---

## Quickstart — Docker Compose (cloud, one VPS)

```bash
git clone https://github.com/emsior/daas-engine.git && cd daas-engine
cd deploy
./gen-env.sh --domain reports.example.com     # creates .env with random secrets (never overwrites)
docker compose build
docker compose --profile edge up -d           # api + web + Caddy (TLS)
docker compose exec api python -m app.cli create-org --name "My Company" --owner-email owner@example.com
./smoke.sh --public https://reports.example.com --wait 90
```

Sign in at `https://reports.example.com/login` with the e-mail link (set `DAAS_EMAIL_BACKEND=smtp` in `.env`; with the generated `console` backend the link is written only to a file in `runtime/outbox/` inside the `runtime` volume, not to the log). Install, update, rollback, backups and sharing the VPS with another application: [`deploy/README.md`](deploy/README.md).

### Try cloud mode locally

Without `--domain`, `gen-env.sh` writes `deploy/.env` for `localhost` (console mail, same origin through Caddy). Ports 80 and 443 (Caddy) and 127.0.0.1:3000 and 127.0.0.1:8000 (web, api; change them with `DAAS_WEB_PORT` / `DAAS_API_PORT` in `deploy/.env`) must be free. Caddy listens on ports 80 and 443 on all network interfaces, so with the `edge` profile the instance can be reached from other machines on your network, not only from `localhost`; on a network you do not trust, use the variant without Caddy below. `gen-env.sh` does not overwrite an existing `deploy/.env`: if the file is already there, the script prints a notice and changes nothing, so move the old file out of the repository first.

```bash
cd deploy && ./gen-env.sh && docker compose --profile edge up -d --build
docker compose exec api python -m app.cli create-org --name "Demo" --owner-email owner@example.com
```

Open https://localhost/login (the certificate comes from Caddy's local CA, so the browser shows a warning) and request a link for the owner e-mail. The link is in a JSON file in the outbox: `docker compose exec api sh -c 'cat /data/runtime/outbox/*.json'` (field `link`). `create-org` also prints a one-time API key for the API and MCP.

Without Caddy and TLS: after `./gen-env.sh`, set these lines in `deploy/.env` (change the two that exist, add the third), run `docker compose up -d --build` (no `edge` profile) and open http://127.0.0.1:3000:

```
NEXT_PUBLIC_API_ORIGIN=http://127.0.0.1:8000
DAAS_COCKPIT_ORIGIN=http://127.0.0.1:3000
DAAS_COOKIE_SECURE=false
```

## Quickstart — Docker Compose (selfhost, with n8n)

```bash
git clone https://github.com/emsior/daas-engine.git && cd daas-engine
cp .env.example .env
chmod 600 .env
```

Before the start, in `.env` (`chmod 600` leaves it readable for your user only, because it will hold the key):

- set `DAAS_API_KEY` (min. 16 characters, ASCII only; `openssl rand -hex 24` prints a random one);
- change `APP_HOST=127.0.0.1` to `APP_HOST=0.0.0.0`. Compose passes `.env` into the container, and with the loopback value the API listens only inside the container, so the published port does not answer. The port itself stays published on `127.0.0.1` of the host. This is for Docker Compose only: on the pip path the same value would open the API on every interface of the host.

On a Linux host, also give the container user (UID 10001) write access to the data directory: `sudo chown -R 10001 runtime`. Without it the API container restarts in a loop with `unable to open database file`. Both steps were checked on Linux with Docker Engine 29 on 23.12.2026; Docker Desktop on macOS and Windows was not checked. Then start:

```bash
docker compose up --build
```

| Service | URL |
|---|---|
| API | `http://127.0.0.1:8000` (interactive docs at `/docs` only with `APP_ENV=dev`) |
| n8n | `http://127.0.0.1:5678` |

The DuckDB database and generated reports land in `./runtime/` (host volume). Import a workflow in n8n via **Workflows → Import from file**:

- `n8n/daas_workflow.json` — scheduled run (Monday 07:00) of both pipelines, formatting and an alert branch. The alert fires on a failed run, missing data, or a **week-over-week revenue drop of 15% or more, or a margin drop of 3 percentage points or more**. The week-over-week part needs a basis (`wow_basis` `ok`): the export range confirmed by the optional `export_start` and `export_end` columns and two full adjacent weeks with verified rows; without it the report shows the deltas marked as having no basis and no alert fires.
- `n8n/daas_client_report.json` — client file → report over a webhook (upload → run → link to the HTML report).
- `n8n/pilot_workflow.json` — scheduled run with a `/health` gate, a Notion log entry and a Slack alert on failure; set the environment variables `NOTION_DAAS_DB_ID`, `SLACK_ALERT_CHANNEL` and `DAAS_APP_URL` for it.

## Quickstart — pip (no Docker)

```bash
git clone https://github.com/emsior/daas-engine.git && cd daas-engine
python3 -m venv .venv && . .venv/bin/activate
pip install --require-hashes -r requirements.lock && pip install --no-deps -e .
(umask 077; python3 -c 'import fcntl, os, re, secrets; f = open(".env", "a+", encoding="utf-8"); os.fchmod(f.fileno(), 0o600); fcntl.lockf(f, fcntl.LOCK_EX); f.seek(0); re.search("(?im)^ *(export +)?DAAS_API_KEY *=(#| *[^ #\n]).{15,}", f.read()) or f.write("\nDAAS_API_KEY=" + secrets.token_hex(24) + "\n"); f.close()')
python3 -m app.main
```

The fourth line creates the instance key: one random value in `.env` (git-ignored), written only when the file has no key yet; the file is locked for that moment, so two first starts cannot add two keys. Before it writes, the same line sets `.env` to mode `600` (readable for your user only), including a file that was already there with wider permissions. The server and the client block below both read it from there, so there is nothing to print or copy. An exported `DAAS_API_KEY` overrides `.env`, in the server and in the client block.

`python3 -m app.main` binds to `APP_HOST:APP_PORT` (defaults `127.0.0.1:8000`); set those variables in the environment or in `.env` to change it. In `selfhost` a non-loopback `APP_HOST` requires `DAAS_API_KEY`. On Linux and macOS the interpreter is `python3` (`python` is often missing until the venv exists). `requirements.lock` is the runtime install used above. `requirements-dev.lock` adds pytest, ruff and the other developer tools (needed for the Tests section below) and is not required to produce a report. The lockfiles install on Windows as well (`uvloop` is skipped there by a platform marker).

Leave the server terminal running. In a second terminal, from the repository root, run the bash block from [Selfhost legacy routes](#selfhost-legacy-routes): it uploads `data/fixtures/client_export_pl.csv`, runs the pipeline and writes `report.html`. A local report does not need cloud mode, the cockpit or `create-org`; selfhost has one organization, `default`.

### Windows

Two ways, both in Windows PowerShell 5.1 or PowerShell 7. Neither changes the execution policy of the system.

**Launcher.** The bypass applies to this one process:

```powershell
git clone https://github.com/emsior/daas-engine.git; cd daas-engine
powershell -ExecutionPolicy Bypass -File .\URUCHOM_DAAS_PYTHON.ps1
```

It finds Python 3.11+, creates `.venv`, installs the developer dependencies, writes a random `DAAS_API_KEY` to `.env`, runs the whole test suite (8–10 minutes), starts the server in a minimized window, uploads the sample file and opens the report saved as `runtime\demo_report.html`.

**By hand, server only.** The commands call the interpreter in `.venv` directly, so there is no `Activate.ps1` to unblock (`py -m venv .venv` works too):

```powershell
git clone https://github.com/emsior/daas-engine.git; cd daas-engine
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock
.\.venv\Scripts\python.exe -m pip install --no-deps -e .
& {
    $lock = New-Object Threading.Mutex($false, 'daas-engine-env'); [void]$lock.WaitOne()  # two first starts cannot add two keys
    try {
        if (-not ((Test-Path .env) -and (Select-String -Path .env -Pattern '^\s*(export\s+)?DAAS_API_KEY\s*=(#|\s*[^\s#]).{15,}' -Quiet))) {
            '', (.\.venv\Scripts\python.exe -c "import secrets; print('DAAS_API_KEY=' + secrets.token_hex(24))") | Add-Content -Encoding ascii .env
        }
    } finally { $lock.ReleaseMutex() }
}
.\.venv\Scripts\python.exe -m app.main
```

Leave that window open and run the PowerShell block from [Selfhost legacy routes](#selfhost-legacy-routes) in a second one. After the launcher the same block works too: the server is still running and the key is in `.env`.

Cloud mode from source, in bash (not needed for the local report above): `DAAS_MODE=cloud DAAS_SECRET_KEY=$(openssl rand -hex 32) DAAS_ALLOW_CONSOLE_MAIL=true python3 -m app.main`, then the cockpit with `cd web && npm ci && npm run build` and `npm run dev` (details: [`web/README.md`](web/README.md)). `DAAS_ALLOW_CONSOLE_MAIL=true` is for a trial: sign-in links are written to files in `runtime/outbox/` instead of being sent. With the default `APP_ENV=prod`, cloud mode refuses to start on the `console` mail backend without it; a real deployment sets `DAAS_EMAIL_BACKEND=smtp` instead.

---

## The "client file → report" flow

Cloud / API v1 in three calls: upload the file (`POST /api/v1/orgs/{org_id}/uploads`), start a job with the upload id (`POST /api/v1/orgs/{org_id}/jobs`, answers `202`), and when the job has succeeded fetch the report of its run (`GET /api/v1/orgs/{org_id}/runs/{run_id}/report?fmt=html`, also `md` and `json`). Selfhost answers the same routes for its one organization, `default`, with the value of `DAAS_API_KEY` as the key. The `curl` commands with example answers are in [`docs/API.md`](docs/API.md#from-file-to-report). [`docs/CASE_STUDY.md`](docs/CASE_STUDY.md) follows one sample file from upload to report and ends with a block that runs as written from a fresh clone (selfhost routes). For a local report the shorter [Selfhost legacy routes](#selfhost-legacy-routes) are enough.

A machine key for this flow needs the scopes `uploads:write runs:write runs:read reports:read` — `runs:read` is required even to only upload and run, because without it the caller cannot poll the job or list the run to get the `run_id`, so the report cannot be fetched. Full scope table: [`docs/API.md`](docs/API.md#scopes-and-roles).

### Every week without clicks

In the cockpit, *Settings → Schedule and notifications* (or `PUT /api/v1/orgs/{org_id}/schedule`): a weekly e-mail reminder to export (for example Monday 8:00 Europe/Warsaw, skipped when the file already came in), an automatic run right after the upload and an e-mail with a link to the report when it is ready. A short message can also go to the team chat (Slack, Microsoft Teams or any JSON webhook) with the status, data period, report hash and the link. The messages carry no report content; the data stays in the cockpit. Details: [`docs/API.md`](docs/API.md#schedule-and-notifications).

The *Data health* screen (or `GET /api/v1/orgs/{org_id}/data-health`) tells whether next Monday's report is safe: files, reports and failures week by week, the streak of weeks with a report and what to fix, each item linked to the right screen ([`docs/API.md`](docs/API.md#data-health)).

### Selfhost legacy routes

Same engine, one organization `default`. Use this for a local selfhost install (pip, Docker Compose or the Windows launcher). Run the block in a second terminal, from the repository root. It takes the key from an exported `DAAS_API_KEY` and, without one, from `.env`, in the same order as the server. From `.env` it takes the last `DAAS_API_KEY` line and reads it the way the server does: with or without `export`, with spaces around `=`, in quotes, with a comment after the value. A `${VAR}` reference in the value is the exception: the server expands it and the block does not, so with such a key export `DAAS_API_KEY` in this terminal. It stops at the first error and fetches the report of the run it has just made. `401` means that the server was started with a different key than this terminal sees: export the same `DAAS_API_KEY` in both terminals, or in neither.

Linux and macOS (runs in `bash` also when your shell is zsh):

```bash
bash -eu <<'SH'
url=http://127.0.0.1:8000
key=${DAAS_API_KEY:-}
# no exported key: the last DAAS_API_KEY line of .env, read the way the server reads it
[ -n "$key" ] || key=$(python3 -c '
import re, sys
line = re.compile(r"""\s*(?:export\s+)?(?i:DAAS_API_KEY)\s*=\s*(?:"((?:\\.|[^"\\])*)"\s*(?:#.*)?|\x27((?:\\.|[^\x27\\])*)\x27\s*(?:#.*)?|((?:(?<==)#|[^\s"\x27#]).*?|)(?:\s+#.*)?\s*)""")
key = ""
for m in filter(None, map(line.fullmatch, sys.stdin.read().splitlines())):
    key = m[3] if m[3] is not None else re.sub(r"\\([\\\x27\"])", r"\1", m[1] or m[2] or "")
print(key)' < .env)
api() { printf 'X-API-Key: %s\n' "$key" | curl -fsS -H @- "$@"; }  # header on stdin: the key stays out of the process list

# 1. Upload a CSV or XLSX (returns the detected mapping and a ready-to-send run_payload)
upload=$(api -F "file=@data/fixtures/client_export_pl.csv" -F "client_name=Demo Shop" "$url/upload")
# {"rows":15,"confidence":1.0,"ready":true,"mapping":{"revenue":"Wartość brutto",...},
#  "run_payload":{"pipeline":"ecommerce_demo","upload_id":"<32 hex>","client_name":"Demo Shop"}}
payload=$(printf '%s' "$upload" | python3 -c 'import json, sys; print(json.dumps(json.load(sys.stdin)["run_payload"]))')

# 2. Run (synchronous). A failed run is also HTTP 200, so check run_status
run=$(api -H "Content-Type: application/json" -d "$payload" "$url/run")
run_id=$(printf '%s' "$run" | python3 -c '
import json, sys
run = json.load(sys.stdin)
if run["run_status"] != "SUCCESS":
    sys.exit("run " + run["run_status"] + ": " + str(run["error"]))
print(run["run_id"])')

# 3. Fetch the report of this run (fmt: html | md | json)
api "$url/reports/run/$run_id?fmt=html" -o report.html
echo "report.html written, run $run_id"
SH
```

Windows PowerShell 5.1 and PowerShell 7 (`curl.exe` ships with Windows 10 and 11; plain `curl` is an alias of `Invoke-WebRequest` in 5.1):

```powershell
& {
    $ErrorActionPreference = 'Stop'
    $url = 'http://127.0.0.1:8000'
    $key = $env:DAAS_API_KEY
    if (-not $key) {
        # no key in the environment: the last DAAS_API_KEY line of .env, read the way the server reads it
        $line = '^\s*(?:export\s+)?(?i:DAAS_API_KEY)\s*=\s*(?:"((?:\\.|[^"\\])*)"\s*(?:#.*)?|''((?:\\.|[^''\\])*)''\s*(?:#.*)?|((?:(?<==)#|[^\s"''#]).*?|)(?:\s+#.*)?\s*)$'
        foreach ($text in Get-Content .env) {
            $m = [regex]::Match($text, $line)
            if (-not $m.Success) { continue }
            $key = if ($m.Groups[3].Success) { $m.Groups[3].Value } else { ($m.Groups[1].Value + $m.Groups[2].Value) -replace '\\([\\''"])', '$1' }
        }
    }
    $headers = @{ 'X-API-Key' = $key }

    # 1. Upload. The header goes to curl on stdin, so the key stays out of the process list
    # (the empty first line takes the byte order mark that PowerShell 5.1 can add)
    $json = '', "X-API-Key: $key" | curl.exe -fsS -H '@-' -F 'file=@data/fixtures/client_export_pl.csv' "$url/upload"
    if ($LASTEXITCODE -ne 0) { throw 'upload failed' }
    $payload = ($json | ConvertFrom-Json).run_payload
    $payload.client_name = 'Demo Shop'

    # 2. Run. A failed run is also HTTP 200, so check run_status
    $run = Invoke-RestMethod -Method Post -Uri "$url/run" -Headers $headers -ContentType 'application/json; charset=utf-8' -Body ($payload | ConvertTo-Json)
    if ($run.run_status -ne 'SUCCESS') { throw "run $($run.run_status): $($run.error)" }

    # 3. Fetch the report of this run
    Invoke-WebRequest -UseBasicParsing -Uri "$url/reports/run/$($run.run_id)?fmt=html" -Headers $headers -OutFile report.html
    "report.html written, run $($run.run_id)"
}
```

Open `report.html` after the confirmation line: `xdg-open report.html` (Linux), `open report.html` (macOS) or `Start-Process report.html` (PowerShell); on a server there is nothing to open. The server also keeps the newest report as `runtime/tenants/default/reports/ecommerce_demo_latest.html` (route `/reports/ecommerce_demo/latest`), which the next run replaces. The sample file comes back as 15 rows; the Polish report shows the preliminary margin `30,26 %`.

`run_status` is `SUCCESS` / `PARTIAL` (0 records) / `FAILED` (still HTTP 200, detail in `error`); `data_status` is `LIVE_DATA` / `MOCK_DATA` / `BLOCKED_MISSING_SECRET`. A pipeline without a file (fixture fallback) runs with just `{"pipeline":"cs2_demo"}`. The column mapper detects separators, encodings (utf-8/cp1250), Polish and English headers and amounts such as `1 299,00 zł`; XLSX goes through the same path after conversion (limits: [`docs/pilot/INPUT_REQUIREMENTS_PL.md`](docs/pilot/INPUT_REQUIREMENTS_PL.md)).

![n8n workflow: webhook → POST /upload → validation → POST /run → response with a link to the report](docs/n8n_client_workflow.png)

---

## Agent access (MCP)

MCP clients (for example Claude, ChatGPT, Codex or Gemini) can use DaaS Engine as a tool: the API has a built-in MCP server at `POST /mcp` (Streamable HTTP, stateless, JSON). Connect it with an organization API key in `Authorization: Bearer <key>` and ask for the flow in plain language; 13 tools cover upload (CSV text or an XLSX file), runs (optionally for a chosen period), reports, hash verification, artifact status and usage, always inside the key's organization; reports are also available as MCP resources, and in cloud mode MCP clients such as Claude and ChatGPT can connect via OAuth 2.1 instead of a key.

```bash
claude mcp add --transport http daas https://reports.example.com/mcp --header "Authorization: Bearer $KEY"
```

Report text comes from customer files: for the agent it is data, not instructions. Setup for other clients, limits and security: [`docs/MCP.md`](docs/MCP.md).

---

## Architecture

```
app/
├── api/          FastAPI routes: legacy (selfhost) and /api/v1 (organizations, keys, uploads, jobs, runs, webhooks)
├── control/      control plane: accounts, keys, jobs, audit, usage (SQLAlchemy + Alembic), tenants, job executor
├── core/         config, auth, rate limits, upload guard, XLSX import, redaction, observability
├── sources/      ingestion: FACEIT, Apify, CSV/XLSX column mapper, collector package
├── transforms/   metric computation per domain
├── storage/      DuckDB client
├── pipelines/    orchestration (runner)
└── reporting/    HTML / Markdown / JSON generators + narrative
web/              cockpit (Next.js 16, React 19, TypeScript, Tailwind 4)
deploy/           compose, Caddyfile, env generator, backup, restore, smoke test
docs/             API, architecture, deployment, security, DPA, pilot materials
```

Three reference pipelines ship with the engine:

| Pipeline | Domain | Source |
|---|---|---|
| `ecommerce_demo` | orders, revenue, margin | Apify, CSV/XLSX upload, local CSV/XLSX file, or fixture |
| `cs2_demo` | esports statistics (match performance) | FACEIT API or fixture |
| `uksc_evidence` | collector of artifacts + status report: Windows workstation controls mapped to UKSC/NIS2 | JSON package from `tools/uksc-collector.ps1`, or fixture |

More: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) (control plane, data plane, modes, executor).

---

## Metrics

**`ecommerce_demo`**
`revenue_total`, `cost_total`, `profit_total`, `margin_pct`, `avg_order_value`, `avg_discount_pct`, `loss_orders` (orders with negative profit), `top_categories`, `top_products`, ISO-week aggregation and week-over-week deltas (revenue %, profit %, margin in percentage points).

Anomaly detectors: `NEGATIVE_PROFIT`, `DEEP_DISCOUNT`, `MARGIN_OUTLIER`, `REVENUE_OUTLIER`.

**`cs2_demo`**
`win_rate`, `kd_ratio`, `avg_rating`, `avg_adr`, `hs_pct`, `form_score` (0–100, weighted over the last 5 matches), `form_trend` (UP/FLAT/DOWN), and a per-map breakdown with best and worst map.

---

## Configuration and fallback behaviour

Every variable is optional except the secrets of the mode you run (`DAAS_API_KEY` in selfhost, `DAAS_SECRET_KEY` in cloud). Without source keys the engine runs on fixtures and still produces a full report. The full list with defaults is in [`docs/DEPLOY.md`](docs/DEPLOY.md) and [`.env.example`](.env.example).

| Variable | Used by | Fallback when absent or failing |
|---|---|---|
| `FACEIT_API_KEY`, `FACEIT_PLAYER_NICKNAME` | `cs2_demo` | fixture `cs2_matches.json` → `MOCK_DATA` |
| `APIFY_TOKEN`, `APIFY_DATASET_ID` | `ecommerce_demo` | `ECOMMERCE_CSV_PATH`, then fixture `ecommerce_orders.csv` → `MOCK_DATA` |
| `ECOMMERCE_CSV_PATH` | `ecommerce_demo` | fixture |
| `DAAS_LLM_NARRATIVE` + `ANTHROPIC_API_KEY` | report summary (opt-in) | deterministic template (`narrative_source: TEMPLATE`) |
| `DISCORD_WEBHOOK_URL` | `/run?notify=true` (selfhost) | notification skipped, run still succeeds |
| `DAAS_PUBLIC_URL` (n8n environment) | report links in `n8n/daas_client_report.json` behind a reverse proxy | `http://localhost:8000` |

Network failures (timeouts, `401`, upstream schema changes) trigger the same fallback path. The pipeline does not crash; the cause is always reported in `source_detail`.

---

## Documentation

| Document | Contents |
|---|---|
| [`docs/API.md`](docs/API.md) | routes, scopes, errors, `curl` examples, SSE, webhook signature |
| [`docs/MCP.md`](docs/MCP.md) | MCP server for AI agents: tools, client setup, limits, prompt-injection note |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | control plane, data plane, modes, job executor |
| [`docs/DEPLOY.md`](docs/DEPLOY.md), [`deploy/README.md`](deploy/README.md) | install on a VPS, update, rollback, backups, all environment variables |
| [`docs/SECURITY.md`](docs/SECURITY.md) | threat model, controls, known limitations, how to report |
| [`docs/DPA_v1_PL.md`](docs/DPA_v1_PL.md) | data processing agreement, version 1 (draft awaiting legal review) |
| [`docs/pilot/`](docs/pilot) | pilot offer, input requirements, onboarding, demo script (Polish) |
| [`docs/CASE_STUDY.md`](docs/CASE_STUDY.md) | worked example: one sales export, the detected column mapping, three report figures and two design decisions |
| [`CHANGELOG.md`](CHANGELOG.md) | history of changes |
| [`docs/PROCESS.md`](docs/PROCESS.md) | how the project is built with AI coding agents |
| [`docs/history/VALIDATION.md`](docs/history/VALIDATION.md) | historical manual validation checklist from v0.x (September 2026, Polish) |

---

## Tests

```bash
pytest                                  # backend, offline
cd web && npm test && npm run e2e       # cockpit: unit tests; e2e needs the API in cloud mode (see web/README.md)
```

CI runs on every pull request and every push to main ([Actions](https://github.com/emsior/daas-engine/actions)): 2,600+ Python tests on Python 3.11–3.13, PostgreSQL, Playwright in three engines (Chromium, Firefox, WebKit), Docker build and security scans. In detail (`.github/workflows/ci.yml`): backend tests on Python 3.11, 3.12 and 3.13, control-plane tests on a real PostgreSQL (row locks, migrations), security scans (gitleaks, semgrep, zizmor, pip-audit), cockpit lint/typecheck/tests/build, Playwright end-to-end tests in Chromium, Firefox and WebKit, a Lighthouse gate and Docker image builds with a container smoke test. Optional pre-commit hooks (gitleaks, `.pre-commit-config.yaml`) and the `security` job (gitleaks) detect leaked secrets; the required `OPSEC` check blocks a merge when its vocabulary or privacy rules match.

---

Contact: prochpc@gmail.com · https://prochpc.pl
