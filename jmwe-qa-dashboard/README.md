# JMWE automated test dashboard

A **local web page** that shows JMWE nightly test results: what failed, what was skipped, screenshots, and how many times in a row a test has failed.

It does **not** replace Jira or Playwright — it organizes what is already in the pipeline report.

---

## Everyday use

1. **Start the server** (leave this terminal open):

   ```bash
   cd ~/Dev/cursor_skills/jmwe-qa-dashboard
   python3 scripts/serve.py
   ```

2. Open in your browser: **http://127.0.0.1:8765/dashboard/**

3. Click **Import report** and choose the file from Bitbucket (usually a `.gz` or `.zip` pipeline artifact).

You will see the latest import.

> **Important:** Do not open `index.html` from disk (`file://`). Always use `serve.py`, otherwise screenshots may not load.

---

## Where to get the import file

1. Bitbucket → **connect-jmwe** → **Pipelines**.
2. Pick a run (e.g. nightly) → **Artifacts** → download the archive.
3. In the dashboard: **Import report** → select that file.

Supported formats: `.gz`, `.zip`, `.tar.gz`.

---

## What the tabs mean

| Tab | What you see |
|-----|----------------|
| **Failed** | Tests that **did not pass** in the last import |
| **Skipped** | Tests **skipped** in the last import |
| **Failed to verify** | Tests that failed **and** have **3 or more** failures in a row — needs attention |

Click a row to open the side panel: error details, history, links to Jira and Playwright.

---

## How data updates

| What changed | What to do |
|--------------|------------|
| **New pipeline / new night** | **Import report**, then reload the page if needed (import via the UI reloads data automatically). |
| **Only Jira changed** (new link, task closed, etc.) | Click **Sync data from Jira** in the top bar (server must be running). Tests are **not** re-imported. |
| **Nothing** | The screen shows the last saved local data. |

**Sync data from Jira** does not download a new test report. **Import report** does not re-query Jira unless you also sync (Jira is updated on import when `.env` is set).

---

## “Jira ticket for fix” column

On **Failed to verify** and **Skipped**.

**Counts as “has a ticket”:** In Jira (project **QAJMWEJCQ**) there is an **open** task linked to the test with **Fixed By** (“is a fix for”), and the task status is **not** **Done** or **Canceled**.

| In the table | Meaning |
|--------------|---------|
| **Yes** (green) | At least one open fix task (not Done/Canceled) |
| **No** (red) | No open fix tasks |
| **History icon + number** | That many **Done** or **Canceled** linked tasks — click to open the list |

The **ⓘ** icon next to the column title explains open tasks and history in plain language.

**Yes** opens the fix task in Jira (or a small list when several are open). **No** shows a tooltip; use the history control for Done/Canceled tasks.

In the side panel:

- **Open TC in Jira** — the **test** issue,
- **Open Jira ticket for fix** — only when an open fix task exists,
- **Playwright report** — HTML report from this import.

The dashboard **only reads** Jira. It does **not** create or edit issues.

### One-time Jira setup (for the column)

You need an Atlassian account that can **read** issues in **QAJMWEJCQ**. Use a normal **Atlassian API token** — **not** a Forge token.

1. Copy `.env.example` to `.env` in this folder.
2. Set:
   - `JIRA_EMAIL` — your Atlassian email,
   - `JIRA_API_TOKEN` — from [Create API token](https://id.atlassian.com/manage-profile/security/api-tokens).
3. Refresh Jira data:
   - Click **Sync data from Jira** in the dashboard, **or**
   - Run `python3 scripts/jira_fix.py` in the terminal.

Do **not** commit `.env` — it contains a secret token.

**Sync shows certificate / SSL errors?** Run `serve.py` from **Terminal.app** (or iTerm), not from a restricted sandbox. If your company uses a TLS-inspecting proxy and Python still cannot verify Atlassian, add `JIRA_SSL_VERIFY=false` to `.env` (dashboard traffic stays on localhost; only the server calls Jira).

---

## Command reference (technical)

| Goal | Command |
|------|---------|
| Server + UI | `python3 scripts/serve.py` |
| Import from a report folder | `python3 scripts/ingest.py --report-dir "…/dist/report" --label "description"` |
| Refresh Jira column only | `python3 scripts/jira_fix.py` or **Sync data from Jira** |
| Clear local data | **Clear all data** in the UI |

---

## Folders on disk

| Path | Purpose |
|------|---------|
| `dashboard/` | Web UI |
| `data/runs/` | Archived imported reports |
| `data/history.json` | Local test history (do not commit) |
| `scripts/` | Import, server, Jira sync |

For the Cursor agent, see **`SKILL.md`** in this folder.