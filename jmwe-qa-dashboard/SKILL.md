---
name: jmwe-qa-dashboard
description: >-
  Local JMWE nightly test dashboard: import Playwright HTML reports, show failed/skipped
  tests, streaks, screenshots, Jira fix-ticket column. Use for qa-coe-e2e, Bitbucket
  pipeline artifacts, QAJMWEJCQ monitoring, reports_skill / jmwe-qa-dashboard folder.
---

# Skill: JMWE QA dashboard

## Purpose 

Help the user **review JMWE automated test results** in a local browser dashboard: failures, skips, tests failing repeatedly, and whether Jira has an **open fix task** linked to a test case.

Data source: **Playwright HTML report** from the pipeline (Bitbucket artifact).

Project folder: **`jmwe-qa-dashboard`** (e.g. `~/Dev/cursor_skills/jmwe-qa-dashboard`).

User-facing setup and Jira: point to **`README.md`** in this folder instead of long technical explanations.

---

## Before you start

1. User should run: `python3 scripts/serve.py` → **http://127.0.0.1:8765/dashboard/**
2. Do not use `file://` for the dashboard — screenshots need the server.
3. For human-readable steps (import, Jira, sync button), use **README.md**.

---

## Workflows

### New nightly report

1. User has the Playwright report archive (e.g. downloaded from the pipeline **Artifacts** in Bitbucket).
2. Import:
   - **UI:** **Import report**, **or**
   - **CLI:**

     ```bash
     cd <path>/jmwe-qa-dashboard
     python3 scripts/ingest.py --report-dir "<PATH>/dist/report" --label "short label"
     ```

3. If the server is running, UI import refreshes data; otherwise reload the browser after ingest.

### Jira “ticket for fix” column

- Requires `.env`: `JIRA_EMAIL` + `JIRA_API_TOKEN` (standard Atlassian API token, not Forge).
- User can click **Sync data from Jira** in the header, or run:

  ```bash
  python3 scripts/jira_fix.py
  ```

- **Read-only:** open task in **QAJMWEJCQ**, link type **Fixed By** to the test, status not Done/Canceled.
- **Import report** does not replace **Sync data from Jira** when only Jira changed.

---

## Do not

- Commit `.env` or `data/history.json`.
- Promise Jira issue creation from the dashboard (read-only v1).

---

## Key files

| File | Role |
|------|------|
| `dashboard/dashboard-data.json` | Data shown in the UI |
| `data/history.json` | Run history, streaks, failed-to-verify |
| `scripts/ingest.py` | Import report + rebuild dashboard JSON |
| `scripts/jira_fix.py` | Refresh Jira fix status in JSON |
| `scripts/serve.py` | HTTP server, import API, `/api/refresh-jira` |

---

## Escalate to the user

- User has no report file — point them to README (manual artifact download + **Import report**).
- Jira column always **No** but an open task exists — check `.env`, **Sync data from Jira** / `jira_fix.py`, **Fixed By** link direction (README).
- Jira permission errors — token must **read** issues and links in QAJMWEJCQ.