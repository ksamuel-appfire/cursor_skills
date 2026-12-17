#!/usr/bin/env python3
"""Fetch latest Bitbucket nightly artifact and ingest into the dashboard."""

from __future__ import annotations

import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

from env_util import load_dotenv  # noqa: E402
from fetch_bitbucket import fetch_latest_report, has_bitbucket_credentials  # noqa: E402
from ingest import ingest  # noqa: E402


def refresh_from_bitbucket() -> dict:
    load_dotenv(ROOT / ".env")
    if not has_bitbucket_credentials():
        raise RuntimeError(
            "Bitbucket credentials missing. Copy .env.example to .env and fill in values."
        )

    workspace = os.environ.get("BITBUCKET_WORKSPACE", "appfire")
    repo = os.environ.get("BITBUCKET_REPO", "connect-jmwe")
    selector = os.environ.get("BITBUCKET_PIPELINE_SELECTOR", "nightly-jmwe-tests")
    branch = os.environ.get("BITBUCKET_BRANCH") or None

    report_dir, meta = fetch_latest_report(
        workspace=workspace,
        repo=repo,
        pipeline_selector=selector,
        branch=branch,
    )

    created = meta.get("pipelineCreatedOn") or ""
    label = f"bitbucket {selector}"
    if created:
        label += f" ({created})"

    run_dir = ingest(report_dir, label=label)
    return {
        "ok": True,
        "refreshAt": datetime.now(timezone.utc).isoformat(),
        "reportDir": str(report_dir),
        "runDir": str(run_dir),
        "bitbucket": meta,
        "config": {"workspace": workspace, "repo": repo, "pipelineSelector": selector},
    }


def status() -> dict:
    load_dotenv(ROOT / ".env")
    return {
        "bitbucketCredentials": has_bitbucket_credentials(),
        "workspace": os.environ.get("BITBUCKET_WORKSPACE", "appfire"),
        "repo": os.environ.get("BITBUCKET_REPO", "connect-jmwe"),
        "pipelineSelector": os.environ.get(
            "BITBUCKET_PIPELINE_SELECTOR", "nightly-jmwe-tests"
        ),
    }


def main() -> None:
    result = refresh_from_bitbucket()
    print(result["runDir"])


if __name__ == "__main__":
    main()