#!/usr/bin/env python3
"""Import a Playwright report directory and refresh the QA dashboard."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from env_util import load_dotenv  # noqa: E402
from jira_fix import _merge_jira_meta, enrich_rows_jira_fix  # noqa: E402
from playwright_report import TCK_RE, parse_index_html  # noqa: E402

load_dotenv(ROOT / ".env")

DATA_DIR = ROOT / "data"
RUNS_DIR = DATA_DIR / "runs"
HISTORY_PATH = DATA_DIR / "history.json"
DASHBOARD_DATA = ROOT / "dashboard" / "dashboard-data.json"


def _load_history() -> dict:
    if HISTORY_PATH.is_file():
        return json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
    return {"runs": []}


def _save_history(history: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    HISTORY_PATH.write_text(json.dumps(history, indent=2), encoding="utf-8")


def _consecutive_failures(runs: list[dict], test_key: str) -> int:
    count = 0
    for run in reversed(runs):
        outcome = run.get("tests", {}).get(test_key)
        if outcome == "failed":
            count += 1
        elif outcome == "passed":
            break
        elif outcome == "skipped":
            continue
        else:
            break
    return count


def _failed_previous(runs: list[dict], test_key: str) -> bool | None:
    if len(runs) < 2:
        return None
    prev = runs[-2].get("tests", {}).get(test_key)
    if prev is None:
        return None
    return prev == "failed"


def _format_run_label(run: dict) -> str:
    return run.get("ingestedAt") or run.get("startTime") or run.get("id", "")


def _normalize_error_for_compare(message: str) -> str:
    return " ".join(message.split())


def _failure_streak_entries(
    runs: list[dict], test_key: str
) -> list[dict[str, str]]:
    """Errors for each failed run in the current consecutive streak (newest first)."""
    entries: list[dict[str, str]] = []
    for run in reversed(runs):
        if run.get("tests", {}).get(test_key) != "failed":
            break
        detail = (run.get("failureDetails") or {}).get(test_key) or {}
        entries.append(
            {
                "runAt": _format_run_label(run),
                "runId": run.get("id", ""),
                "errorMessage": detail.get("errorMessage") or _MISSING_ERROR,
            }
        )
    return entries


_MISSING_ERROR = "(error not recorded for this import)"


def _dedupe_error_history(entries: list[dict[str, str]]) -> list[dict[str, str]]:
    """
    Collapse consecutive streak errors to unique messages only.

    Entries are newest-first. Each distinct error appears once; runAt is taken
    from the newest run that produced that exact message.
    """
    if any(e.get("errorMessage") != _MISSING_ERROR for e in entries):
        entries = [e for e in entries if e.get("errorMessage") != _MISSING_ERROR]

    seen: set[str] = set()
    out: list[dict[str, str]] = []
    for entry in entries:
        msg = entry.get("errorMessage") or ""
        key = _normalize_error_for_compare(msg)
        if key in seen:
            continue
        seen.add(key)
        out.append(
            {
                "runAt": entry.get("runAt") or "",
                "errorMessage": msg,
            }
        )
    return out


def _build_failed_to_verify(
    runs: list[dict], *, min_streak: int = 3
) -> list[dict]:
    if not runs:
        return []
    latest = runs[-1]
    rows: list[dict] = []
    seen: set[str] = set()
    for test_key, status in latest.get("tests", {}).items():
        if status != "failed":
            continue
        streak = _consecutive_failures(runs, test_key)
        if streak < min_streak:
            continue
        if not TCK_RE.match(test_key):
            continue
        seen.add(test_key)
        detail = (latest.get("failureDetails") or {}).get(test_key) or {}
        screenshot_rel = detail.get("screenshotRel")
        run_id = latest.get("id", "")
        rows.append(
            {
                "testCaseKey": test_key,
                "title": detail.get("title") or test_key,
                "consecutiveFailures": streak,
                "screenshotUrl": (
                    f"/data/runs/{run_id}/{screenshot_rel}"
                    if screenshot_rel and run_id
                    else None
                ),
                "errorHistory": _dedupe_error_history(
                    _failure_streak_entries(runs, test_key)
                ),
            }
        )
    return sorted(rows, key=lambda r: r["testCaseKey"])


def ingest(report_dir: Path, label: str) -> Path:
    report_dir = report_dir.resolve()
    index_html = report_dir / "index.html"
    if not index_html.is_file():
        raise SystemExit(f"Brak index.html w {report_dir}")

    parsed = parse_index_html(index_html, report_dir=report_dir)

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    # Kopia assets (screenshots) — tylko data/
    src_data = report_dir / "data"
    if src_data.is_dir():
        shutil.copytree(src_data, run_dir / "data", dirs_exist_ok=True)
    shutil.copy2(index_html, run_dir / "index.html")

    tests_map: dict[str, str] = {}
    for key, outcome in parsed.all_outcomes.items():
        if outcome == "unexpected":
            tests_map[key] = "failed"
        elif outcome == "skipped":
            tests_map[key] = "skipped"
        else:
            tests_map[key] = "passed"

    failure_details = {
        ft.test_case_key: {
            "title": ft.title,
            "errorMessage": ft.error_message,
            "screenshotRel": ft.screenshot_rel,
        }
        for ft in parsed.failed
    }
    skipped_details = {
        st.test_case_key: {
            "title": st.title,
            "skipReason": st.skip_reason,
        }
        for st in parsed.skipped
    }

    history = _load_history()
    run_record = {
        "id": run_id,
        "label": label,
        "ingestedAt": datetime.now(timezone.utc).isoformat(),
        "startTime": parsed.start_time,
        "stats": parsed.stats,
        "tests": tests_map,
        "failureDetails": failure_details,
        "skippedDetails": skipped_details,
        "runPath": f"data/runs/{run_id}",
    }
    history.setdefault("runs", []).append(run_record)
    _save_history(history)

    runs = history["runs"]
    failed_rows = []
    for ft in parsed.failed:
        failed_rows.append(
            {
                "testCaseKey": ft.test_case_key,
                "title": ft.title,
                "project": ft.project,
                "errorMessage": ft.error_message,
                "screenshotUrl": (
                    f"/data/runs/{run_id}/{ft.screenshot_rel}"
                    if ft.screenshot_rel
                    else None
                ),
                "failedInPreviousRun": _failed_previous(runs, ft.test_case_key),
                "consecutiveFailures": _consecutive_failures(runs, ft.test_case_key),
            }
        )

    dashboard = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "currentRun": {
            "id": run_id,
            "label": label,
            "startTime": parsed.start_time,
            "stats": parsed.stats,
            "playwrightReportUrl": f"/data/runs/{run_id}/index.html",
        },
        "failedTests": failed_rows,
        "skippedTests": [
            {
                "testCaseKey": st.test_case_key,
                "title": st.title,
                "skipReason": st.skip_reason,
            }
            for st in parsed.skipped
        ],
        "failedToVerify": [],
        "runHistory": [
            {
                "id": r["id"],
                "label": r.get("label"),
                "ingestedAt": r.get("ingestedAt"),
                "stats": r.get("stats"),
                "failedCount": sum(1 for v in r.get("tests", {}).values() if v == "failed"),
            }
            for r in runs[-30:]  # longest range offered by the dashboard ("Last 30 runs")
        ],
    }

    verify_rows = _build_failed_to_verify(runs, min_streak=3)
    verify_rows, jira_meta_v = enrich_rows_jira_fix(verify_rows)
    dashboard["failedToVerify"] = verify_rows
    skipped_list = dashboard["skippedTests"]
    skipped_list, jira_meta_s = enrich_rows_jira_fix(skipped_list)
    dashboard["skippedTests"] = skipped_list
    dashboard["jiraFixMeta"] = _merge_jira_meta([jira_meta_v, jira_meta_s])

    DASHBOARD_DATA.parent.mkdir(parents=True, exist_ok=True)
    DASHBOARD_DATA.write_text(json.dumps(dashboard, indent=2), encoding="utf-8")
    return run_dir


def clear_all_data() -> dict:
    """Delete all ingested runs, history, and the dashboard snapshot."""
    if RUNS_DIR.is_dir():
        shutil.rmtree(RUNS_DIR)
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    _save_history({"runs": []})
    if DASHBOARD_DATA.is_file():
        DASHBOARD_DATA.unlink()
    return {"ok": True, "clearedAt": datetime.now(timezone.utc).isoformat()}


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest Playwright HTML report")
    parser.add_argument(
        "--report-dir",
        type=Path,
        required=True,
        help="Directory with index.html and data/ (e.g. JMWE/dist/report)",
    )
    parser.add_argument(
        "--label",
        default="manual-import",
        help="Run label (e.g. bitbucket-nightly #1234)",
    )
    args = parser.parse_args()
    run_dir = ingest(args.report_dir, args.label)
    print(f"Imported run to {run_dir}")
    print(f"Dashboard data: {DASHBOARD_DATA}")


if __name__ == "__main__":
    main()