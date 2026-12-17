"""Parse Playwright HTML report (index.html with embedded zip)."""

from __future__ import annotations

import base64
import io
import json
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

TCK_RE = re.compile(r"(QAJMWEJCQ-\d+)")
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text)
B64_TEMPLATE_RE = re.compile(
    r'<template id="playwrightReportBase64">data:[^,]+,(.+)</template>',
    re.DOTALL,
)


@dataclass
class FailedTest:
    test_case_key: str
    title: str
    project: str | None
    file_path: str | None
    duration_ms: float | None
    error_message: str
    error_context_md: str | None
    screenshot_rel: str | None
    trace_rel: str | None
    attachments: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class SkippedTest:
    test_case_key: str
    title: str
    project: str | None
    skip_reason: str | None


@dataclass
class ParsedReport:
    metadata: dict[str, Any]
    stats: dict[str, Any]
    start_time: str | None
    duration_ms: float | None
    failed: list[FailedTest]
    skipped: list[SkippedTest]
    all_outcomes: dict[str, str]  # test_case_key -> expected|unexpected|skipped


def extract_zip_from_index(index_html: Path) -> zipfile.ZipFile:
    text = index_html.read_text(encoding="utf-8", errors="replace")
    m = B64_TEMPLATE_RE.search(text)
    if not m:
        raise ValueError(f"No playwrightReportBase64 template in {index_html}")
    raw = base64.b64decode(m.group(1))
    return zipfile.ZipFile(io.BytesIO(raw))


def _load_shards(z: zipfile.ZipFile) -> dict[str, dict[str, Any]]:
    shards: dict[str, dict[str, Any]] = {}
    for name in z.namelist():
        if not name.endswith(".json") or name == "report.json":
            continue
        shard = json.loads(z.read(name))
        shards[shard["fileId"]] = shard
    return shards


def _error_message(err: Any) -> str:
    if not err:
        return ""
    if isinstance(err, str):
        return err
    if isinstance(err, dict) and err.get("message"):
        return str(err["message"])
    return str(err)


def _find_step_error(steps: list[dict[str, Any]]) -> str:
    for step in steps:
        msg = _error_message(step.get("error"))
        if msg:
            return msg
        nested = _find_step_error(step.get("steps") or [])
        if nested:
            return nested
    return ""


def _parse_error_context_md(text: str) -> str:
    """Pull concise error from Playwright error-context attachment."""
    if "# Error details" in text:
        block = text.split("# Error details", 1)[1]
        if "```" in block:
            inner = block.split("```", 2)[1]
            if inner.startswith("\n"):
                inner = inner[1:]
            return inner.strip()[:2000]
    return text.strip()[:2000]


def _test_case_key(title: str) -> str:
    m = TCK_RE.search(title)
    return m.group(1) if m else title


def _pick_attachment(
    attachments: list[dict[str, Any]], *, kind: str
) -> str | None:
    for att in attachments:
        name = (att.get("name") or "").lower()
        path = att.get("path") or ""
        ctype = att.get("contentType") or ""
        if kind == "screenshot":
            if ctype.startswith("image/") or path.endswith(".png"):
                return path or None
        elif kind == "error-context":
            if name == "error-context" or path.endswith(".md"):
                if name == "error-context" or "error-context" in name:
                    return path or None
        elif kind == "trace":
            if name == "trace" or path.endswith(".zip"):
                if name == "trace":
                    return path or None
    # fallback: any error-context md
    if kind == "error-context":
        for att in attachments:
            path = att.get("path") or ""
            if path.endswith(".md"):
                return path
    return None


def parse_index_html(
    index_html: Path,
    *,
    report_dir: Path | None = None,
) -> ParsedReport:
    """Parse report; report_dir is used to read attachment files on disk."""
    z = extract_zip_from_index(index_html)
    report = json.loads(z.read("report.json"))
    shards = _load_shards(z)

    assets_root = report_dir or index_html.parent

    all_outcomes: dict[str, str] = {}
    failed: list[FailedTest] = []
    skipped: list[SkippedTest] = []

    for file_entry in report.get("files") or []:
        shard = shards.get(file_entry.get("fileId")) or file_entry
        for test in shard.get("tests") or []:
            key = _test_case_key(test.get("title") or "")
            outcome = test.get("outcome") or "unknown"
            all_outcomes[key] = outcome

            if outcome == "skipped":
                reason: str | None = None
                results = test.get("results") or []
                anns = list(test.get("annotations") or [])
                if results:
                    anns.extend(results[-1].get("annotations") or [])
                for ann in anns:
                    if ann.get("type") == "skip" and ann.get("description"):
                        reason = str(ann["description"])
                        break
                skipped.append(
                    SkippedTest(
                        test_case_key=key,
                        title=test.get("title") or key,
                        project=test.get("projectName"),
                        skip_reason=reason,
                    )
                )
                continue

            if outcome != "unexpected":
                continue

            results = test.get("results") or []
            if not results:
                continue
            result = results[-1]
            attachments = result.get("attachments") or []

            err = _find_step_error(result.get("steps") or [])
            if not err:
                err = _error_message(result.get("error"))

            error_context_md: str | None = None
            ec_rel = _pick_attachment(attachments, kind="error-context")
            if ec_rel:
                ec_path = assets_root / ec_rel
                if ec_path.is_file():
                    error_context_md = ec_path.read_text(encoding="utf-8", errors="replace")
                    if not err:
                        err = _parse_error_context_md(error_context_md)

            if not err:
                err = "(no message — see error-context / trace in Playwright report)"

            err = strip_ansi(err)

            failed.append(
                FailedTest(
                    test_case_key=key,
                    title=test.get("title") or key,
                    project=test.get("projectName"),
                    file_path=test.get("path"),
                    duration_ms=test.get("duration"),
                    error_message=err[:4000],
                    error_context_md=error_context_md,
                    screenshot_rel=_pick_attachment(attachments, kind="screenshot"),
                    trace_rel=_pick_attachment(attachments, kind="trace"),
                    attachments=attachments,
                )
            )

    meta = report.get("metadata") or {}
    return ParsedReport(
        metadata=meta,
        stats=report.get("stats") or {},
        start_time=report.get("startTime"),
        duration_ms=report.get("duration"),
        failed=sorted(failed, key=lambda f: f.test_case_key),
        skipped=sorted(skipped, key=lambda s: s.test_case_key),
        all_outcomes=all_outcomes,
    )