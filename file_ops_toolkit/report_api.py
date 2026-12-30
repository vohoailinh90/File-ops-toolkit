"""The `/api/reports/` calls. server.py checks the Host header and the token before any of them runs."""

from __future__ import annotations

import json
import threading
from http import HTTPStatus
from pathlib import PureWindowsPath
from urllib.parse import quote, unquote

from .excel import ExcelError, JobRow
from .i18n import Translator
from .paths import AddressError
from .report_list import TEMPLATE_NAME, read_numbers, result_name, template, updated_list
from .reports import ReportRun, check_report_destination, clean_folders
from .runner import DestinationError

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class ReportState:
    """The loaded report-number list and its run."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.file_name = ""
        self.data = b""
        self.rows: list[JobRow] = []
        self.run: ReportRun | None = None

    def running(self) -> bool:
        return self.run is not None and self.run.state == "running"


class ReportRoutes:
    """Mixed into the server's handler, which supplies `_body`, `_json`, `_error` and `_send`."""

    def _reports_upload(self, state: ReportState, limit: int) -> None:
        body = self._body(limit)
        if body is None:
            return
        try:
            rows = read_numbers(body)
        except ExcelError as exc:
            return self._error(HTTPStatus.UNPROCESSABLE_ENTITY, exc.code)
        name = PureWindowsPath(unquote(self.headers.get("X-File-Name", ""))).name or "list.xlsx"
        with state.lock:
            if state.running():
                return self._error(HTTPStatus.CONFLICT, "run_in_progress")
            state.file_name, state.data, state.rows, state.run = name, body, rows, None
        self._json({"file": name, "rows": [row.__dict__ for row in rows],
                    "invalid": sum(1 for row in rows if row.error), "folders": 0})

    def _reports_start(self, state: ReportState) -> None:
        body = self._body(64 * 1024)
        if body is None:
            return
        try:
            request = json.loads(body or b"{}")
            dest = str(request["dest"]).strip()
            raw_folders = request["folders"]
            recursive = bool(request.get("recursive", True))
        except (ValueError, KeyError, TypeError, AttributeError):
            return self._error(HTTPStatus.BAD_REQUEST, "bad_request")
        if not dest or not isinstance(raw_folders, list) or not all(isinstance(f, str) for f in raw_folders):
            return self._error(HTTPStatus.BAD_REQUEST, "bad_request")
        try:
            folders = clean_folders(raw_folders)
            check_report_destination(folders, dest)
        except (AddressError, DestinationError) as exc:
            return self._error(HTTPStatus.UNPROCESSABLE_ENTITY, exc.code)
        with state.lock:
            if not state.rows:
                return self._error(HTTPStatus.CONFLICT, "no_list")
            if state.running():
                return self._error(HTTPStatus.CONFLICT, "run_in_progress")
            state.run = ReportRun(state.rows, folders, dest, recursive)
            state.run.start()
        self._json({"ok": True})

    def _reports_status(self, state: ReportState, since: int) -> None:
        with state.lock:
            run, total = state.run, len(state.rows)
        if run is None:
            return self._json({"state": "idle", "total": total, "done": 0, "counts": {}, "copied_files": 0, "next": 0,
                               "results": [], "error": "", "elapsed": 0, "searching": "", "failed_folders": []})
        self._json(run.snapshot(max(since, 0)))

    def _reports_cancel(self, state: ReportState) -> None:
        with state.lock:
            run = state.run
        if run is not None:
            run.cancel()
        self._json({"ok": True})

    def _reports_template(self, tr: Translator) -> None:
        self._send(200, template(tr), XLSX_MIME,
                   {"Content-Disposition": f"attachment; filename*=UTF-8''{TEMPLATE_NAME}"})

    def _reports_list(self, state: ReportState, tr: Translator) -> None:
        with state.lock:
            run, data, rows, name = state.run, state.data, state.rows, state.file_name
        if run is None:
            return self._error(HTTPStatus.CONFLICT, "no_results")
        try:
            updated = updated_list(data, rows, run.results(), tr)
        except ExcelError as exc:
            return self._error(HTTPStatus.UNPROCESSABLE_ENTITY, exc.code)
        self._send(200, updated, XLSX_MIME,
                   {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(result_name(name, data))}"})
