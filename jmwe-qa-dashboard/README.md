# JMWE nightly QA dashboard

Local E2E test monitoring based on the **Playwright HTML** report (`index.html` + `data/` folder).

## Quick start

```bash
cd ~/Dev/reports_skill

# 1) Import a fresh report (full report directory from the CI artifact)
python3 scripts/ingest.py \
  --report-dir "/Users/.../JMWE/dist/report" \
  --label "local-run"

# 2) Open the dashboard (serves dashboard + run assets)
python3 scripts/serve.py
# → http://127.0.0.1:8765/dashboard/
```

## Import from Bitbucket (ZIP / GZ)

1. In Bitbucket UI: **connect-jmwe → Pipelines** → pick a run → **Artifacts** → download.
2. `python3 scripts/serve.py` → **Import report** → select that file.

Supported formats: **`.gz`** (common Bitbucket UI download), `.tar.gz`, `.zip`.

Expected layout inside: `qa-coe-e2e/JMWE/dist/report/` or a packed `report/` folder.

CLI: `python3 scripts/import_zip.py path/to/artifact.gz`

API reference: [Bitbucket Pipelines REST](https://developer.atlassian.com/cloud/bitbucket/rest/api-group-pipelines/#api-repositories-workspace-repo-slug-pipelines-get).

## Layout

| Path | Description |
|------|-------------|
| `scripts/playwright_report.py` | Parser `index.html` → JSON |
| `scripts/ingest.py` | Import run + history + `dashboard/dashboard-data.json` |
| `scripts/fetch_bitbucket.py` | Download artifact from latest matching pipeline |
| `scripts/serve.py` | HTTP + `/api/import`, `/api/clear`, `/api/status` |
| `scripts/refresh.py` | Bitbucket fetch + ingest (CLI / automation) |
| `dashboard/` | Static UI |
| `data/runs/` | Run archive (copied report + metadata) |
| `data/history.json` | Per-`QAJMWEJCQ-*` result history (local, not committed) |

## Cursor skill

See `SKILL.md` — tells the agent when to import reports and refresh the dashboard.

## Environment

Copy `.env.example` to `.env` for optional Bitbucket refresh (`scripts/refresh.py` / fetch). Never commit `.env`.