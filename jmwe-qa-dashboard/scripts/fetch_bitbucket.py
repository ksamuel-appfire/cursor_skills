#!/usr/bin/env python3
"""
Download pipeline artifacts from the latest matching Bitbucket custom pipeline.

Requires:
  BITBUCKET_USER + BITBUCKET_APP_PASSWORD (or BITBUCKET_ACCESS_TOKEN)
"""

from __future__ import annotations

import argparse
import base64
import fnmatch
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "artifacts" / "latest"


def has_bitbucket_credentials() -> bool:
    if os.environ.get("BITBUCKET_ACCESS_TOKEN"):
        return True
    return bool(
        os.environ.get("BITBUCKET_USER") and os.environ.get("BITBUCKET_APP_PASSWORD")
    )


def _auth_header() -> str:
    token = os.environ.get("BITBUCKET_ACCESS_TOKEN")
    if token:
        return f"Bearer {token}"
    user = os.environ.get("BITBUCKET_USER")
    password = os.environ.get("BITBUCKET_APP_PASSWORD")
    if not user or not password:
        raise RuntimeError(
            "Set BITBUCKET_USER + BITBUCKET_APP_PASSWORD or BITBUCKET_ACCESS_TOKEN"
        )
    raw = base64.b64encode(f"{user}:{password}".encode()).decode()
    return f"Basic {raw}"


def _api_json(url: str) -> dict:
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": _auth_header(),
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        raise SystemExit(f"HTTP {e.code} for {url}: {body[:500]}") from e


def _download(url: str, dest: Path) -> None:
    req = urllib.request.Request(url, headers={"Authorization": _auth_header()})
    dest.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(req, timeout=300) as resp, dest.open("wb") as out:
        shutil_copy(resp, out)


def shutil_copy(resp, out):
    while True:
        chunk = resp.read(1 << 20)
        if not chunk:
            break
        out.write(chunk)


def find_latest_pipeline(
    workspace: str, repo: str, selector: str, branch: str | None
) -> dict:
    q = urllib.parse.urlencode({"sort": "-created_on", "pagelen": 50})
    url = (
        f"https://api.bitbucket.org/2.0/repositories/{workspace}/{repo}/pipelines/?{q}"
    )
    data = _api_json(url)
    selector_lower = selector.lower()
    for pipe in data.get("values") or []:
        target = pipe.get("target") or {}
        ref_name = (target.get("ref_name") or "").lower()
        if branch and ref_name != branch.lower():
            continue
        # custom pipeline name often in target.selector.pattern or build_number metadata
        blob = json.dumps(pipe).lower()
        if selector_lower in blob:
            return pipe
    raise SystemExit(
        f"No pipeline matching '{selector}' in the last 50 runs"
    )


def pipeline_steps(workspace: str, repo: str, pipeline_uuid: str) -> list[dict]:
    uuid = pipeline_uuid.strip("{}")
    url = (
        f"https://api.bitbucket.org/2.0/repositories/{workspace}/{repo}/"
        f"pipelines/{uuid}/steps/?pagelen=100"
    )
    return (_api_json(url).get("values")) or []


def download_step_artifacts(
    workspace: str,
    repo: str,
    step: dict,
    out_dir: Path,
    artifact_glob: str,
) -> list[Path]:
    links = (step.get("links") or {}).get("artifacts") or {}
    href = links.get("href")
    if not href:
        return []
    arts = _api_json(href).get("values") or []
    saved: list[Path] = []
    for art in arts:
        name = art.get("name") or "artifact.zip"
        if not fnmatch.fnmatch(name, artifact_glob) and artifact_glob != "*":
            # also match path inside zip later; download all zips if glob looks like path
            if not name.endswith(".zip"):
                continue
        dl = ((art.get("links") or {}).get("self") or {}).get("href")
        if not dl:
            continue
        zip_path = out_dir / name
        _download(dl, zip_path)
        saved.append(zip_path)
        if zip_path.suffix == ".zip":
            extract_matching(zip_path, out_dir, artifact_glob)
    return saved


def find_report_dir(search_root: Path) -> Path | None:
    """Prefer qa-coe-e2e/JMWE/dist/report/index.html."""
    preferred = search_root / "qa-coe-e2e" / "JMWE" / "dist" / "report" / "index.html"
    if preferred.is_file():
        return preferred.parent
    for path in sorted(search_root.rglob("index.html")):
        if path.parent.name == "report":
            return path.parent
    paths = list(search_root.rglob("index.html"))
    return paths[0].parent if paths else None


def fetch_latest_report(
    *,
    workspace: str = "appfire",
    repo: str = "connect-jmwe",
    pipeline_selector: str = "nightly-jmwe-tests",
    branch: str | None = None,
    artifact_glob: str = "qa-coe-e2e/JMWE/dist/**",
    out: Path | None = None,
) -> tuple[Path, dict]:
    """
    Download artifacts from the latest matching pipeline and return report directory.

    Returns (report_dir, meta) where meta includes pipeline uuid and created_on.
    """
    if not has_bitbucket_credentials():
        raise RuntimeError("Bitbucket credentials are not configured")

    dest = out or DEFAULT_OUT
    if dest.exists():
        import shutil

        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)

    pipe = find_latest_pipeline(workspace, repo, pipeline_selector, branch)
    uuid = pipe.get("uuid") or ""
    steps = pipeline_steps(workspace, repo, uuid)
    for step in steps:
        download_step_artifacts(workspace, repo, step, dest, artifact_glob)

    report_dir = find_report_dir(dest)
    if not report_dir:
        raise RuntimeError(
            "Download finished but no Playwright index.html found — check artifact_glob"
        )
    meta = {
        "pipelineUuid": uuid,
        "pipelineCreatedOn": pipe.get("created_on"),
        "pipelineState": (pipe.get("state") or {}).get("name")
        or pipe.get("state"),
        "reportDir": str(report_dir),
    }
    return report_dir, meta


def extract_matching(zip_path: Path, out_dir: Path, glob_pattern: str) -> None:
    with zipfile.ZipFile(zip_path) as zf:
        for member in zf.namelist():
            if glob_pattern in ("*", "**"):
                target = out_dir / member
            elif fnmatch.fnmatch(member, glob_pattern):
                target = out_dir / member
            elif glob_pattern.endswith("/**") and member.startswith(
                glob_pattern[:-3].rstrip("/") + "/"
            ):
                target = out_dir / member
            elif "/report/" in glob_pattern and "/report/" in member:
                target = out_dir / Path(member).name
                target = out_dir / member
            else:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member) as src, target.open("wb") as dst:
                dst.write(src.read())


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", default="appfire")
    parser.add_argument("--repo", default="connect-jmwe")
    parser.add_argument(
        "--pipeline-selector",
        default="nightly-jmwe-tests",
        help="Substring to match custom pipeline name in pipeline JSON",
    )
    parser.add_argument("--branch", default=None, help="e.g. main / master")
    parser.add_argument(
        "--artifact-glob",
        default="qa-coe-e2e/JMWE/dist/**",
        help="fnmatch path inside the Bitbucket artifact ZIP",
    )
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    report_dir, meta = fetch_latest_report(
        workspace=args.workspace,
        repo=args.repo,
        pipeline_selector=args.pipeline_selector,
        branch=args.branch,
        artifact_glob=args.artifact_glob,
        out=args.out,
    )
    print(f"Pipeline: {meta['pipelineUuid']} created {meta['pipelineCreatedOn']}")
    print(f"Report: {report_dir}")
    print(
        f"python3 scripts/ingest.py --report-dir '{report_dir}' "
        f"--label 'bitbucket {args.pipeline_selector}'"
    )


if __name__ == "__main__":
    main()