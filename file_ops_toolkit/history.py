"""The download history: one SQLite file on this PC holding the latest result of every file asked for.

A file is a (folder, file name) pair. Running it again overwrites its line, so the history always answers
"which files are still missing?". The history is a record only: a failure here never stops a copy.
"""

from __future__ import annotations

import io
import json
import os
import sqlite3
import threading
import time
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

from .excel import PREVIOUS_FOLDER_HEADER, JobRow
from .finder import fold
from .i18n import Translator
from .runner import RowResult, folder_key

PATH_VAR = "FOT_HISTORY_DB"
SCHEMA_VERSION = 1
SUCCESS = ("copied", "already_copied")
FILTERS = ("failed", "all")
NOT_RUN = "not_run"
SAVE_EVERY = 1.0  # seconds between saves during a run
RETRY_AFTER = 30.0  # seconds before trying again after a failed save: a locked file already waits 5 s
_FAILED_SQL = "status NOT IN ('copied', 'already_copied')"
_SCHEMA = """
CREATE TABLE IF NOT EXISTS downloads (
    address_key TEXT NOT NULL,
    name_key    TEXT NOT NULL,
    address     TEXT NOT NULL,
    file_name   TEXT NOT NULL,
    status      TEXT NOT NULL,
    warning     TEXT NOT NULL,
    detail      TEXT NOT NULL,
    files       TEXT NOT NULL,
    updated_at  REAL NOT NULL,
    UNIQUE (address_key, name_key)
)
"""

_INSERT = "INSERT INTO downloads VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (address_key, name_key) "
_OVERWRITE = """DO UPDATE SET address = excluded.address, file_name = excluded.file_name,
status = excluded.status, warning = excluded.warning, detail = excluded.detail, files = excluded.files,
updated_at = excluded.updated_at"""


class HistoryError(Exception):
    """The history file cannot be read or written."""


@dataclass(frozen=True)
class Entry:
    address: str
    file_name: str
    status: str  # a catalog key under `status`
    warning: str
    detail: str
    files: list[str]  # where the copies are
    updated_at: float  # when the run that produced this result started (epoch seconds)


def default_path() -> Path:
    """In the user's own profile, never beside the program: a one-file exe unpacks to a temporary folder."""
    override = os.environ.get(PATH_VAR)
    if override:
        return Path(override)
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / "FileOpsToolkit" / "history.db"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "file-ops-toolkit" / "history.db"


class History:
    """The history file. Opened on first use; safe to share between threads."""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path is not None else default_path()
        self._lock = threading.Lock()
        self._db: sqlite3.Connection | None = None

    def _open(self) -> sqlite3.Connection:
        if self._db is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(self.path, check_same_thread=False)
            try:
                if db.execute("PRAGMA user_version").fetchone()[0] > SCHEMA_VERSION:
                    raise HistoryError("written by a newer version of this tool")
                with db:
                    db.execute(_SCHEMA)
                    db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            except BaseException:
                db.close()
                raise
            self._db = db
        return self._db

    def close(self) -> None:
        with self._lock:
            if self._db is not None:
                self._db.close()
                self._db = None

    def save(self, planned: list[JobRow], results: list[tuple[RowResult, str | None]], when: float) -> None:
        """Save a part of one run, all or nothing.

        `planned` rows get a "not run" line unless the file already has a line. Each result overwrites the
        earlier line of its file. With a result comes the folder the file was looked for before the user
        pointed the row at a new one: once the new folder delivers, the old folder's failed line is answered
        and goes away. A row without a file name is not a file.
        """
        try:
            with self._lock, self._open() as db:
                db.executemany(_INSERT + "DO NOTHING", [
                    _line(RowResult(job.row, job.address or job.given, job.file_name, NOT_RUN), when)
                    for job in planned if job.file_name])
                for result, previous in results:
                    if not result.file_name:
                        continue
                    line = _line(result, when)
                    db.execute(_INSERT + _OVERWRITE, line)
                    if previous is not None and result.status in SUCCESS and _address_key(previous) != line[0]:
                        db.execute(f"DELETE FROM downloads WHERE address_key = ? AND name_key = ? AND {_FAILED_SQL}",
                                   (_address_key(previous), line[1]))
        except (sqlite3.Error, OSError, ValueError) as exc:
            raise HistoryError(str(exc)) from exc

    def counts(self) -> dict[str, int]:
        total, failed = self._query(f"SELECT COUNT(*), COALESCE(SUM({_FAILED_SQL}), 0) FROM downloads")[0]
        return {"all": total, "failed": failed}

    def entries(self, which: str = "all", limit: int = -1) -> list[Entry]:
        """The latest run first, in the order the files were first asked for."""
        where = f"WHERE {_FAILED_SQL} " if which == "failed" else ""
        rows = self._query("SELECT address, file_name, status, warning, detail, files, updated_at FROM downloads "
                           f"{where}ORDER BY updated_at DESC, rowid LIMIT ?", (limit,))
        return [Entry(*row[:5], json.loads(row[5]), row[6]) for row in rows]

    def _query(self, sql: str, params: tuple = ()) -> list[tuple]:
        try:
            with self._lock:
                return self._open().execute(sql, params).fetchall()
        except (sqlite3.Error, OSError) as exc:
            raise HistoryError(str(exc)) from exc


class Recorder:
    """Saves one run as it goes: every row as "not run" first, so a run that is cut short leaves nothing out.

    A save that fails is kept and tried again later, last of all in `finish`; `failed` means some of the run
    is not in the history. Used by the run's thread only.
    """

    def __init__(self, history: History, rows: list[JobRow]):
        self.history = history
        self.failed = False
        self._when = time.time()
        self._jobs = {job.row: job for job in rows}
        self._planned = rows
        self._results: list[tuple[RowResult, str | None]] = []
        self._next_save = 0.0

    def start(self) -> None:
        self._save()

    def result(self, result: RowResult) -> None:
        job = self._jobs[result.row]
        if not result.address:  # an address the tool cannot use: keep what the list said
            result = replace(result, address=job.given)
        self._results.append((result, job.previous))
        if time.monotonic() >= self._next_save:
            self._save()

    def finish(self) -> None:
        self._save()

    def _save(self) -> None:
        try:
            self.history.save(self._planned, self._results, self._when)
        except HistoryError:
            self.failed = True
            self._next_save = time.monotonic() + RETRY_AFTER
        else:
            self.failed, self._planned, self._results = False, [], []
            self._next_save = time.monotonic() + SAVE_EVERY


def _line(result: RowResult, when: float) -> tuple:
    return (_address_key(result.address), fold(result.file_name), result.address, result.file_name, result.status,
            result.warning, result.detail, json.dumps([f.dest for f in result.files if f.dest]), when)


def _address_key(address: str) -> str:
    return folder_key(address) if address else ""


def entry_dict(entry: Entry) -> dict:
    return asdict(entry)


def retry_workbook(entries: list[Entry], tr: Translator) -> bytes:
    """The entries as a list this tool reads: edit column A to try another folder, then load the file again."""
    book = Workbook()
    sheet = book.active
    sheet.title = "Files"
    sheet.append(["Address", "File_Name", PREVIOUS_FOLDER_HEADER, tr.t("report.status"), tr.t("report.date")])
    for number, entry in enumerate(entries, start=2):
        texts = (entry.address, entry.file_name, entry.address, tr.t(f"status.{entry.status}"))
        for column, text in enumerate(texts, start=1):
            cell = sheet.cell(number, column)
            cell.value = ILLEGAL_CHARACTERS_RE.sub("", text)
            cell.data_type = "s"  # a name starting with "=" is text, not a formula
            cell.number_format = "@"  # and stays text (0005, =x) when the user edits the cell
        date = sheet.cell(number, 5, datetime.fromtimestamp(entry.updated_at).replace(microsecond=0))
        date.number_format = "yyyy-mm-dd hh:mm"
    for column, width in zip("ABCDE", (70, 32, 70, 28, 18)):
        sheet.column_dimensions[column].width = width
    sheet.freeze_panes = "A2"
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
