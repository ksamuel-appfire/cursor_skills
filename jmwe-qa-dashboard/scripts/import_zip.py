#!/usr/bin/env python3
"""Extract a Playwright report from a pipeline artifact archive and ingest it."""

from __future__ import annotations

import shutil
import tarfile
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from fetch_bitbucket import find_report_dir
from ingest import ingest


def _file_magic(path: Path) -> bytes:
    with path.open("rb") as handle:
        return handle.read(4)


def is_zip_archive(path: Path) -> bool:
    return zipfile.is_zipfile(path)


def is_gzip_archive(path: Path) -> bool:
    return _file_magic(path)[:2] == b"\x1f\x8b"


def allowed_archive_filename(name: str) -> bool:
    """Bitbucket UI often uses names like ``artifact_{uuid}`` with no extension."""
    n = name.lower()
    if n.startswith("artifact"):
        return True
    return (
        n.endswith(".zip")
        or n.endswith(".tar.gz")
        or n.endswith(".tgz")
        or (n.endswith(".gz") and not n.endswith(".tar.gz"))
    )


def extract_archive(archive: Path, dest: Path) -> None:
    """Unpack Bitbucket .zip, .gz tar, or extensionless ``artifact_*`` downloads."""
    dest.mkdir(parents=True, exist_ok=True)
    if is_zip_archive(archive):
        with zipfile.ZipFile(archive) as zf:
            zf.extractall(dest)
        return

    if is_gzip_archive(archive) or archive.name.lower().endswith(
        (".tar.gz", ".tgz", ".gz")
    ):
        try:
            with tarfile.open(archive, "r:gz") as tf:
                tf.extractall(dest)
            return
        except tarfile.TarError as err:
            raise ValueError(
                f"Could not read {archive.name} as gzip/tar archive: {err}"
            ) from err

    raise ValueError(
        "Unsupported archive. Use the Bitbucket Artifacts download "
        "(.gz, .zip, or artifact_{uuid})."
    )


def _relative_to(path: Path, base: Path) -> str:
    try:
        return str(path.relative_to(base))
    except ValueError:
        return str(path)


def import_report_archive(
    archive_source: Path | bytes,
    *,
    label: str | None = None,
    original_name: str | None = None,
) -> dict:
    """
    Accept a Bitbucket artifact (.gz / .tar.gz / .zip) or an archive of ``report/``.

    Expected layouts inside the archive:
    - ``qa-coe-e2e/JMWE/dist/report/index.html`` (nightly pipeline artifact)
    - ``report/index.html`` or ``index.html`` next to ``data/``
    """
    tmp_root = Path(tempfile.mkdtemp(prefix="jmwe-import-"))
    archive_path: Path
    try:
        if isinstance(archive_source, bytes):
            archive_path = tmp_root / (original_name or "upload.gz")
            archive_path.write_bytes(archive_source)
        else:
            archive_path = archive_source

        extract_to = tmp_root / "extracted"
        extract_archive(archive_path, extract_to)

        report_dir = find_report_dir(extract_to)
        if not report_dir:
            raise ValueError(
                "No Playwright report found in archive. "
                "Use the pipeline artifact that contains qa-coe-e2e/JMWE/dist/report/, "
                "or an archive of the report/ folder (index.html + data/)."
            )

        if not label:
            base = original_name or archive_path.name
            label = f"import {base}"

        run_dir = ingest(report_dir, label=label)
        return {
            "ok": True,
            "importedAt": datetime.now(timezone.utc).isoformat(),
            "reportDir": _relative_to(report_dir, extract_to),
            "runDir": str(run_dir),
            "label": label,
        }
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)


def import_report_zip(
    zip_source: Path | bytes,
    *,
    label: str | None = None,
    original_name: str | None = None,
) -> dict:
    return import_report_archive(
        zip_source, label=label, original_name=original_name
    )


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(
        description="Ingest Playwright report from .zip or .gz artifact"
    )
    parser.add_argument("archive_path", type=Path)
    parser.add_argument("--label", default=None)
    args = parser.parse_args()
    result = import_report_archive(args.archive_path, label=args.label)
    print(result["runDir"])


if __name__ == "__main__":
    main()