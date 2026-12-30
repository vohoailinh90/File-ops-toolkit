"""Find PDF reports by report number: search the given folders, copy the newest match to the destination.

A report matches when its file name holds the whole number. The number comes from a spreadsheet and is
only ever compared as text: it is never a wildcard and never part of a path.
"""

from __future__ import annotations

import os
import re
import threading
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

from .copier import copy_without_overwrite
from .excel import JobRow
from .finder import FolderError, scan_folder
from .paths import AddressError, normalize_address
from .runner import FileResult, JobRun, RowResult, _key, check_destination

MAX_FOLDERS = 50
_DIGITS = re.compile(r"[0-9]+")
_SEPARATORS = re.compile(r"[\s_\-\u2010-\u2015\u2212]+")  # spaces, underscores, hyphens and dashes
_ASCII_LETTER = re.compile(r"[a-z]")


@dataclass
class ReportResult(RowResult):
    """A row's outcome. `file_name` holds the report number; files marked "older" were found but not copied."""

    finished_at: str = ""


@dataclass
class PdfIndex:
    by_digits: dict[str, list[tuple[str, str]]] = field(default_factory=dict)  # digit run -> (name, path)
    failed: list[tuple[str, str]] = field(default_factory=list)  # (searched folder, code under `status`)
    unreadable: list[str] = field(default_factory=list)  # sub-folders that could not be opened


def comparable(text: str) -> str:
    """One spelling for what people write in several ways: case, full-width forms (１２３) and separators.

    A list says 1K01-12B-005 where the file is named 1K01_12B_005. A separator is never the same as none.
    """
    return _SEPARATORS.sub("-", unicodedata.normalize("NFKC", text).casefold())


def clean_number(raw: str) -> str:
    """A report number as compared. Raises AddressError (a code under `status`) when it cannot be one."""
    number = raw.strip()
    if number.lower().endswith(".pdf"):
        number = number[:-4].rstrip()
    if not number:
        raise AddressError("missing_number")
    if "/" in number or "\\" in number or "\x00" in number or not _DIGITS.search(comparable(number)):
        raise AddressError("invalid_number")  # no file name holds a separator; "N/A" or "TBD" is not a number
    return comparable(number)


def holds_number(name: str, number: str) -> bool:
    """Whether `number` stands whole in `name`: 123 is in `QMC123_rev1` but not in `1234` or `0123`."""
    start = name.find(number)
    while start >= 0:
        end = start + len(number)
        if not (start and _continues(name[start - 1], number[0])) \
                and not (end < len(name) and _continues(number[-1], name[end])):
            return True
        start = name.find(number, start + 1)
    return False


def _continues(left: str, right: str) -> bool:
    """Two digits, or two Latin letters, side by side belong to one word."""
    return any(kind.match(left) and kind.match(right) for kind in (_DIGITS, _ASCII_LETTER))


def clean_folders(raw: list[str]) -> list[str]:
    """The folders to search, blanks and repeats dropped. Raises AddressError for one that cannot be opened here."""
    folders: dict[str, str] = {}
    for text in raw:
        if text.strip().strip("\"'").strip():
            address = normalize_address(text)
            folders.setdefault(_key(os.path.normcase(address)), address)
    if not folders:
        raise AddressError("no_folders")
    if len(folders) > MAX_FOLDERS:
        raise AddressError("too_many_folders")
    return list(folders.values())


def check_report_destination(folders: list[str], dest: str) -> None:
    check_destination([JobRow(0, folder, "") for folder in folders], dest)


def index_pdfs(folders: list[str], recursive: bool = True, cancel: threading.Event | None = None,
               on_folder: Callable[[str], None] | None = None) -> PdfIndex:
    """Walk every folder once. A folder that cannot be opened is recorded, and the others are still searched."""
    index = PdfIndex()
    seen: set[str] = set()  # a folder and its sub-folder may both be listed
    for folder in folders:
        if cancel is not None and cancel.is_set():
            break
        if on_folder is not None:
            on_folder(folder)
        try:
            found = scan_folder(folder, recursive, cancel=cancel)
        except FolderError as exc:
            index.failed.append((folder, exc.code))
            continue
        index.unreadable.extend(found.unreadable)
        for _, _, path in found.files:
            stem, extension = os.path.splitext(os.path.basename(path))
            identity = os.path.normcase(path)
            if extension.lower() != ".pdf" or identity in seen:
                continue
            seen.add(identity)
            name = comparable(stem)
            for digits in set(_DIGITS.findall(name)):
                index.by_digits.setdefault(digits, []).append((name, path))
    return index


def find_reports(index: PdfIndex, number: str) -> list[str]:
    """Every PDF whose name holds `number`. Its digit runs are whole runs in the name, so one narrows the search."""
    digits = max(_DIGITS.findall(number), key=len)
    return [path for name, path in index.by_digits.get(digits, []) if holds_number(name, number)]


def run_reports(rows: list[JobRow], folders: list[str], dest: str, recursive: bool = True,
                on_result: Callable[[RowResult], None] | None = None,
                cancel: threading.Event | None = None,
                on_folder: Callable[[str], None] | None = None,
                on_index: Callable[[PdfIndex], None] | None = None) -> list[RowResult]:
    """Process every row, in list order. A cancelled run keeps what it finished."""
    check_report_destination(folders, dest)
    cancel = cancel or threading.Event()
    index = index_pdfs(folders, recursive, cancel, on_folder)
    if on_index is not None:
        on_index(index)
    results: list[RowResult] = []
    for job in rows:
        if cancel.is_set():
            break
        result = _run_number(job, index, len(folders), dest)
        result.finished_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        results.append(result)
        if on_result is not None:
            on_result(result)
    return results


def _run_number(job: JobRow, index: PdfIndex, folder_count: int, dest: str) -> ReportResult:
    result = ReportResult(job.row, "", job.file_name, job.error or "not_found")
    if job.error:
        return result
    skipped = [folder for folder, _ in index.failed] + index.unreadable
    dated, undated = _newest_first(find_reports(index, clean_number(job.file_name)))
    if undated and not dated:
        result.status, result.detail = "error", undated[0]
        result.files = [FileResult(path, "", "error") for path in undated]
        return result
    skipped += undated
    if dated:
        _copy_newest(result, dated, dest)
        if skipped:
            result.warning = "report_scan_incomplete"  # a newer revision may be where the search could not look
    elif len(index.failed) == folder_count:
        result.status = index.failed[0][1]
    elif skipped:
        result.status = "scan_incomplete"
    if skipped:
        parts = ([result.detail] if result.detail else []) + skipped[:5] + (["…"] if len(skipped) > 5 else [])
        result.detail = "; ".join(parts)
    return result


def _newest_first(paths: list[str]) -> tuple[list[str], list[str]]:
    """Paths by modification time, newest first, and those whose time could not be read."""
    dated, undated = [], []
    for path in paths:
        try:
            dated.append((os.stat(path).st_mtime, path))
        except OSError:
            undated.append(path)
    dated.sort(key=lambda item: item[0], reverse=True)  # stable: on a tie the folder listed first wins
    return [path for _, path in dated], undated


def _copy_newest(result: ReportResult, paths: list[str], dest: str) -> None:
    """Copy the first path. When that fails the row is an error: an older revision is not a substitute."""
    try:
        outcome = copy_without_overwrite(paths[0], dest)
        result.status = "already_copied" if outcome.already_there else "copied"
        result.files.append(FileResult(paths[0], outcome.dest, "already_there" if outcome.already_there else "copied"))
    except OSError as exc:
        result.status, result.detail = "error", exc.strerror or type(exc).__name__
        result.files.append(FileResult(paths[0], "", "error", result.detail))
    result.files += [FileResult(path, "", "older") for path in paths[1:]]


class ReportRun(JobRun):
    """A report search in a background thread; the UI also sees which folder is being searched."""

    def __init__(self, rows: list[JobRow], folders: list[str], dest: str, recursive: bool = True):
        super().__init__(rows, dest)
        self.folders, self.recursive = folders, recursive
        self._searching = ""
        self._failed: list[tuple[str, str]] = []

    def _execute(self) -> None:
        run_reports(self.rows, self.folders, self.dest, self.recursive, self._record, self._cancel,
                    self._on_folder, self._on_index)

    def _on_folder(self, folder: str) -> None:
        with self._lock:
            self._searching = folder

    def _on_index(self, index: PdfIndex) -> None:
        with self._lock:
            self._searching, self._failed = "", list(index.failed)

    def snapshot(self, since: int = 0) -> dict:
        with self._lock:
            extra = {"searching": self._searching,
                     "failed_folders": [{"path": path, "code": code} for path, code in self._failed]}
        return {**super().snapshot(since), **extra}
