---
name: jmwe-qa-dashboard
description: >-
  Import Playwright HTML reports from JMWE nightly runs, update the local QA
  dashboard (failed TCKs, screenshots, failure streaks). Use for
  nightly-jmwe-tests monitoring, Bitbucket artifacts, qa-coe-e2e, or reports_skill.
---

# JMWE QA dashboard

## Purpose

Monitor JMWE automated test results: latest run, failed TCK table (`QAJMWEJCQ-*`),
error message, screenshot from the report, whether the test failed in the previous
import, and consecutive failure count.

## Data source

- Reports are **Playwright HTML**: `index.html` plus a `data/` folder (PNG, error-context `.md`).
- `index.html` embeds a ZIP with `report.json` — parsing is in `scripts/playwright_report.py`.
- `index.html` alone is enough for the failure list, but **screenshots require** `data/`.

## Agent workflow

1. Resolve the report path (manual CI export or `fetch_bitbucket.py`).
2. Run ingest:

```bash
cd ~/Dev/reports_skill
python3 scripts/ingest.py --report-dir "<PATH>/dist/report" --label "<description>"
```

3. Optionally serve the UI:

```bash
python3 scripts/serve.py
# http://127.0.0.1:8765/dashboard/
```

4. On each new nightly run, repeat ingest — `data/history.json` tracks streaks and
   “failed in previous run”.

## Bitbucket

Automatic download **works** via REST API when the operator has:

- `BITBUCKET_USER` + `BITBUCKET_APP_PASSWORD` (read repository + pipeline), or a token.
- Correct `workspace`, `repo`, and custom pipeline name (`nightly-jmwe-tests`).

```bash
python3 scripts/fetch_bitbucket.py \
  --pipeline-selector nightly-jmwe-tests
# default repo: appfire/connect-jmwe; artifact: qa-coe-e2e/JMWE/dist/**
```

Without credentials, use **manual import** (download the artifact from Bitbucket UI).

In the UI: **Import report** → upload the Bitbucket artifact → `POST /api/import`.

Confirm with the user: workspace/repo, exact pipeline name, and CI artifact name if unsure.

## Output files

- `dashboard/dashboard-data.json` — data for the UI
- `data/runs/<timestamp>/` — copy of the report
- `data/history.json` — do not commit (`.gitignore`)

## Clear all data

From the dashboard (**Clear all data**) or `POST /api/clear` via `serve.py` — removes runs,
history, and `dashboard-data.json`.