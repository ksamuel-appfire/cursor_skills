"""
Read-only Jira enrichment for Failed to verify: open fix task in QAJMWEJCQ.

Looks for an inward issue on link type "Fixed By" (inward wording: "is a fix for")
linked to the test case, in project QAJMWEJCQ, status not Done/Canceled.

Requires JIRA_EMAIL + JIRA_API_TOKEN (same as Trinity). Optional JIRA_BASE_URL.
"""

from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from env_util import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
DASHBOARD_DATA = ROOT / "dashboard" / "dashboard-data.json"

FIX_LINK_TYPE = "Fixed By"
FIX_PROJECT_KEY = "QAJMWEJCQ"
TERMINAL_STATUSES = frozenset({"Done", "Canceled"})


def _load_env() -> None:
    load_dotenv(ROOT / ".env")


def has_jira_credentials() -> bool:
    return bool(os.environ.get("JIRA_EMAIL") and os.environ.get("JIRA_API_TOKEN"))


def jira_base_url() -> str:
    return os.environ.get("JIRA_BASE_URL", "https://appfire.atlassian.net").rstrip("/")


def _auth_header() -> str:
    email = os.environ.get("JIRA_EMAIL")
    token = os.environ.get("JIRA_API_TOKEN")
    if not email or not token:
        raise RuntimeError("Set JIRA_EMAIL and JIRA_API_TOKEN in .env")
    raw = base64.b64encode(f"{email}:{token}".encode()).decode()
    return f"Basic {raw}"


def _jira_get(path: str) -> dict:
    url = f"{jira_base_url()}{path}"
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": _auth_header(),
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        body = exc.read().decode(errors="replace")[:500]
        raise RuntimeError(f"Jira HTTP {exc.code}: {body}") from exc


def _linked_issue_status_name(issue: dict, fix_key: str) -> str:
    status_name = ((issue.get("fields") or {}).get("status") or {}).get("name") or ""
    if status_name:
        return status_name
    detail = _jira_get(f"/rest/api/3/issue/{urllib.parse.quote(fix_key)}?fields=status")
    return ((detail.get("fields") or {}).get("status") or {}).get("name") or ""


def _is_open_fix_candidate(fix_key: str, issue: dict, test_case_key: str) -> bool:
    if fix_key == test_case_key:
        return False
    if not fix_key.startswith(f"{FIX_PROJECT_KEY}-"):
        return False
    itype = ((issue.get("fields") or {}).get("issuetype") or {}).get("name") or ""
    if itype == "Test":
        return False
    status_name = _linked_issue_status_name(issue, fix_key)
    return status_name not in TERMINAL_STATUSES


def find_open_fix_task_key(test_case_key: str) -> str | None:
    """Return QAJMWEJCQ fix task key linked via Fixed By to test_case_key, or None."""
    q = urllib.parse.quote(test_case_key)
    data = _jira_get(f"/rest/api/3/issue/{q}?fields=issuelinks")
    links = (data.get("fields") or {}).get("issuelinks") or []

    for link in links:
        ltype = (link.get("type") or {}).get("name")
        if ltype != FIX_LINK_TYPE:
            continue
        # Jira may expose the fix on inwardIssue or outwardIssue depending on link direction.
        for side in ("inwardIssue", "outwardIssue"):
            issue = link.get(side)
            if not issue:
                continue
            fix_key = issue.get("key") or ""
            if _is_open_fix_candidate(fix_key, issue, test_case_key):
                return fix_key
    return None


def enrich_rows_jira_fix(rows: list[dict]) -> tuple[list[dict], dict]:
    """Attach jiraFix on each row (testCaseKey); return (rows, meta)."""
    checked_at = datetime.now(timezone.utc).isoformat()
    if not rows:
        return rows, {"configured": has_jira_credentials(), "checkedAt": checked_at, "enriched": 0}

    if not has_jira_credentials():
        for row in rows:
            row["jiraFix"] = {
                "hasOpenFixTask": False,
                "configured": False,
                "checkedAt": checked_at,
            }
        return rows, {
            "configured": False,
            "checkedAt": checked_at,
            "message": "Set JIRA_EMAIL and JIRA_API_TOKEN in .env to enable Jira ticket column.",
            "enriched": len(rows),
        }

    base = jira_base_url()
    errors: list[str] = []
    yes_count = 0
    for row in rows:
        test_key = row.get("testCaseKey") or ""
        fix_key: str | None = None
        try:
            fix_key = find_open_fix_task_key(test_key)
        except Exception as exc:
            errors.append(f"{test_key}: {exc}")
        has_open = bool(fix_key)
        if has_open:
            yes_count += 1
        row["jiraFix"] = {
            "hasOpenFixTask": has_open,
            "fixTaskKey": fix_key,
            "fixTaskUrl": f"{base}/browse/{fix_key}" if fix_key else None,
            "configured": True,
            "checkedAt": checked_at,
        }

    meta = {
        "configured": True,
        "checkedAt": checked_at,
        "enriched": len(rows),
        "openFixCount": yes_count,
        "errors": errors[:20],
    }
    return rows, meta


def _merge_jira_meta(parts: list[dict]) -> dict:
    if not parts:
        return {"configured": has_jira_credentials(), "enriched": 0, "openFixCount": 0}
    configured = any(p.get("configured") for p in parts)
    return {
        "configured": configured,
        "checkedAt": max((p.get("checkedAt") or "") for p in parts),
        "enriched": sum(int(p.get("enriched") or 0) for p in parts),
        "openFixCount": sum(int(p.get("openFixCount") or 0) for p in parts),
        "errors": [e for p in parts for e in (p.get("errors") or [])][:20],
        "message": next((p.get("message") for p in parts if p.get("message")), None),
    }


def refresh_dashboard_jira_fix() -> dict:
    """Re-read dashboard-data.json, enrich failedToVerify + skippedTests, write back."""
    if not DASHBOARD_DATA.is_file():
        raise FileNotFoundError(f"No dashboard data at {DASHBOARD_DATA}")
    dashboard = json.loads(DASHBOARD_DATA.read_text(encoding="utf-8"))
    verify, meta_v = enrich_rows_jira_fix(dashboard.get("failedToVerify") or [])
    skipped, meta_s = enrich_rows_jira_fix(dashboard.get("skippedTests") or [])
    dashboard["failedToVerify"] = verify
    dashboard["skippedTests"] = skipped
    meta = _merge_jira_meta([meta_v, meta_s])
    dashboard["jiraFixMeta"] = meta
    DASHBOARD_DATA.write_text(json.dumps(dashboard, indent=2), encoding="utf-8")
    return meta


def enrich_failed_to_verify_rows(rows: list[dict]) -> tuple[list[dict], dict]:
    """Backward-compatible alias."""
    return enrich_rows_jira_fix(rows)


def main() -> None:
    import argparse

    _load_env()
    parser = argparse.ArgumentParser(description="Refresh Jira fix-task status in dashboard JSON")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print status only, do not write dashboard-data.json",
    )
    args = parser.parse_args()

    if not DASHBOARD_DATA.is_file():
        raise SystemExit(f"Missing {DASHBOARD_DATA} — run ingest first.")

    dashboard = json.loads(DASHBOARD_DATA.read_text(encoding="utf-8"))
    verify, meta_v = enrich_rows_jira_fix(dashboard.get("failedToVerify") or [])
    skipped, meta_s = enrich_rows_jira_fix(dashboard.get("skippedTests") or [])
    meta = _merge_jira_meta([meta_v, meta_s])

    print(json.dumps(meta, indent=2))
    for row in verify + skipped:
        jf = row.get("jiraFix") or {}
        flag = "Yes" if jf.get("hasOpenFixTask") else "No"
        extra = f" → {jf.get('fixTaskKey')}" if jf.get("fixTaskKey") else ""
        print(f"  {row.get('testCaseKey')}: {flag}{extra}")

    if not args.dry_run:
        dashboard["failedToVerify"] = verify
        dashboard["skippedTests"] = skipped
        dashboard["jiraFixMeta"] = meta
        DASHBOARD_DATA.write_text(json.dumps(dashboard, indent=2), encoding="utf-8")
        print(f"Updated {DASHBOARD_DATA}")


if __name__ == "__main__":
    main()