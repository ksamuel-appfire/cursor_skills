#!/usr/bin/env python3
"""Serve dashboard, static assets, and report import API."""

from __future__ import annotations

import cgi
import json
import http.server
import socketserver
import sys
import tempfile
import threading
import traceback
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

from env_util import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

PORT = 8765
MAX_UPLOAD_BYTES = 512 * 1024 * 1024  # 512 MiB
_import_lock = threading.Lock()


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/status":
            self._send_json(
                200,
                {
                    "importSupported": True,
                    "accept": [".zip", ".gz", ".tar.gz"],
                    "hint": "Bitbucket Pipelines artifact (.gz or .zip)",
                },
            )
            return
        super().do_GET()

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/refresh-jira":
            if not _import_lock.acquire(blocking=False):
                self._send_json(409, {"ok": False, "error": "Import or clear already in progress"})
                return
            try:
                from jira_fix import refresh_dashboard_jira_fix

                meta = refresh_dashboard_jira_fix()
                self._send_json(200, {"ok": True, "jiraFixMeta": meta})
            except Exception as exc:
                traceback.print_exc()
                self._send_json(500, {"ok": False, "error": str(exc)})
            finally:
                _import_lock.release()
            return

        if path == "/api/clear":
            if not _import_lock.acquire(blocking=False):
                self._send_json(409, {"ok": False, "error": "Import or clear already in progress"})
                return
            try:
                from ingest import clear_all_data

                self._send_json(200, clear_all_data())
            except Exception as exc:
                traceback.print_exc()
                self._send_json(500, {"ok": False, "error": str(exc)})
            finally:
                _import_lock.release()
            return

        if path != "/api/import":
            self.send_error(404)
            return

        if not _import_lock.acquire(blocking=False):
            self._send_json(409, {"ok": False, "error": "Import already in progress"})
            return

        try:
            content_type = self.headers.get("Content-Type", "")
            if "multipart/form-data" not in content_type:
                self._send_json(
                    400,
                    {"ok": False, "error": "Use multipart form with field name 'file'"},
                )
                return

            length = int(self.headers.get("Content-Length", 0))
            if length > MAX_UPLOAD_BYTES:
                self._send_json(
                    413,
                    {"ok": False, "error": f"ZIP too large (max {MAX_UPLOAD_BYTES // (1024*1024)} MiB)"},
                )
                return

            form = cgi.FieldStorage(
                fp=self.rfile,
                headers=self.headers,
                environ={
                    "REQUEST_METHOD": "POST",
                    "CONTENT_TYPE": content_type,
                    "CONTENT_LENGTH": str(length),
                },
            )
            if "file" not in form:
                self._send_json(400, {"ok": False, "error": "Missing form field: file"})
                return

            item = form["file"]
            if not item.filename:
                self._send_json(400, {"ok": False, "error": "No file selected"})
                return

            filename = Path(item.filename).name
            from import_zip import import_report_archive

            data = item.file.read()
            suffix = Path(filename).suffix.lower()
            if not suffix:
                suffix = ".gz" if data[:2] == b"\x1f\x8b" else ".zip"
            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
                tmp.write(data)
                tmp_path = Path(tmp.name)

            try:
                result = import_report_archive(tmp_path, original_name=filename)
            finally:
                tmp_path.unlink(missing_ok=True)

            self._send_json(200, result)
        except Exception as exc:
            traceback.print_exc()
            self._send_json(500, {"ok": False, "error": str(exc)})
        finally:
            _import_lock.release()


def main() -> None:
    print(f"JMWE QA dashboard: http://127.0.0.1:{PORT}/dashboard/")
    print("Import: use **Import report** and upload .gz or .zip from Bitbucket Artifacts.")
    print("Ctrl+C to stop")
    class ReuseServer(socketserver.TCPServer):
        allow_reuse_address = True

    with ReuseServer(("127.0.0.1", PORT), Handler) as httpd:
        httpd.serve_forever()


if __name__ == "__main__":
    main()