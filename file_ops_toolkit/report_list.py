"""The report-number list: read it from an .xlsx, and write a copy of it with each row's result added."""

from __future__ import annotations

import copy
import io
import zipfile
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font
from openpyxl.worksheet.worksheet import Worksheet

from .copier import MAX_RENAMES, _numbered
from .excel import MAX_ROWS, ExcelError, JobRow, _name_text
from .i18n import Translator
from .paths import AddressError
from .reports import clean_number
from .runner import RowResult

COLUMNS = ("result", "error", "file", "source", "older", "time")
_WIDTHS = (18, 40, 50, 50, 40, 20)
_DOWNLOADED = {"copied": "downloaded", "already_copied": "already_there"}


def read_numbers(data: bytes) -> list[JobRow]:
    """Column A from row 2. `file_name` of each row is the report number as the sheet shows it."""
    rows: list[JobRow] = []
    for cells in _sheet(data, data_only=True)[1].iter_rows(min_row=2):
        if all(cell.value is None or not str(cell.value).strip() for cell in cells):
            continue
        if len(rows) >= MAX_ROWS:
            raise ExcelError("too_many_rows")
        number, error = _name_text(cells[0]), None
        try:
            clean_number(number)
        except AddressError as exc:
            error = exc.code
        rows.append(JobRow(cells[0].row, "", number, error))
    if not rows:
        raise ExcelError("empty_workbook")
    return rows


def _sheet(data: bytes, data_only: bool):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            macros = "xl/vbaProject.bin" in archive.namelist()
        book = load_workbook(io.BytesIO(data), data_only=data_only, keep_vba=macros and not data_only)
    except Exception as exc:  # zipfile and openpyxl raise many types for a corrupt or non-xlsx file
        raise ExcelError("unreadable_workbook") from exc
    if not isinstance(book.active, Worksheet):
        raise ExcelError("empty_workbook")
    return book, book.active


def updated_list(data: bytes, rows: list[JobRow], results: list[RowResult], tr: Translator) -> bytes:
    """The user's workbook with result columns after its last one. A row the run never reached says so."""
    book, sheet = _sheet(data, data_only=False)
    first = _first_result_column(sheet, tr)
    for offset, name in enumerate(COLUMNS):
        header = sheet.cell(1, first + offset)
        _write(header, tr.t(f"list.{name}"))
        header.font = Font(bold=True)
        sheet.column_dimensions[header.column_letter].width = _WIDTHS[offset]
    done = {result.row: result for result in results}
    for job in rows:
        for offset, text in enumerate(_cells(done.get(job.row), tr)):
            _write(sheet.cell(job.row, first + offset), text)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _first_result_column(sheet: Worksheet, tr: Translator) -> int:
    """Where the result columns go: over those of an earlier run (in any language), else after the last used one."""
    headers = [str(cell.value or "") for cell in sheet[1]]
    other = copy.copy(tr)  # its locale changes below; the caller's must not
    for locale in tr.locales:
        other.set_locale(locale)
        wanted = [other.t(f"list.{name}") for name in COLUMNS]
        for start in range(len(headers) - len(wanted) + 1):
            if headers[start:start + len(wanted)] == wanted:
                return start + 1
    used = max((cell.column for row in sheet.iter_rows() for cell in row if cell.value is not None), default=1)
    return max([used] + [area.max_col for area in sheet.merged_cells.ranges]) + 1


def _cells(result: RowResult | None, tr: Translator) -> list[str]:
    if result is None:
        return [tr.t("list.not_run"), "", "", "", "", ""]
    outcome = _DOWNLOADED.get(result.status)
    reason = "" if outcome else tr.t(f"status.{result.status}")
    if result.warning:
        reason = tr.t(f"warnings.{result.warning}")
    if result.detail:
        reason = f"{reason} ({result.detail})"
    main = next((f for f in result.files if f.outcome != "older"), None)
    older = "\n".join(f.source for f in result.files if f.outcome == "older")
    return [tr.t(f"list.{outcome or 'failed'}"), reason, main.dest if main else "", main.source if main else "",
            older, getattr(result, "finished_at", "")]


def _write(cell, text: str) -> None:
    """Text only: a path from the share that starts with = must not become a formula."""
    cell.value = ILLEGAL_CHARACTERS_RE.sub("", text)[:32767] or None
    if cell.value is not None:
        cell.data_type = "s"


def result_name(file_name: str, data: bytes) -> str:
    """`list_result.xlsx`; .xlsm only when the copy really carries macros, or Excel refuses to open it."""
    macros = "xl/vbaProject.bin" in zipfile.ZipFile(io.BytesIO(data)).namelist()
    return f"{Path(file_name).stem}_result{'.xlsm' if macros else '.xlsx'}"


def save_new(folder: Path, name: str, data: bytes) -> Path:
    """Write `data` as `name`, or `name (2)`, ... : an existing file is never replaced."""
    for attempt in range(1, MAX_RENAMES + 1):
        target = folder / (name if attempt == 1 else _numbered(name, attempt))
        try:
            with open(target, "xb") as writer:
                writer.write(data)
            return target
        except FileExistsError:
            continue
    raise FileExistsError(f"no free name for {name} in {folder}")
