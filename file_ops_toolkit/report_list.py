"""The report-number list: read it from an .xlsx, and write a copy of it with each row's result added."""

from __future__ import annotations

import copy
import io
import re
import zipfile
from datetime import date, time, timedelta
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font
from openpyxl.worksheet.worksheet import Worksheet

from .copier import MAX_RENAMES, _numbered
from .excel import MAX_ROWS, ExcelError, JobRow, _text
from .i18n import Translator
from .paths import AddressError
from .reports import clean_number
from .runner import RowResult

COLUMNS = ("result", "error", "file", "source", "older", "time")
_WIDTHS = (18, 40, 50, 50, 40, 20)
MAX_COLUMNS = 16_384  # Excel's own limit
_LITERAL = r'((?:"[^"]*"|\\.|[-+ ()])*)'
_NUMBER_FORMAT = re.compile(_LITERAL + "(#,##0|#*0*)" + _LITERAL)  # one block of digits, fixed text around it
_FORMAT_PADDING = re.compile(r"\[[^\]]*\]|[_*].")  # colours, and the spacing in formats like `0_ `
_DOWNLOADED = {"copied": "downloaded", "already_copied": "already_there"}


def read_numbers(data: bytes) -> list[JobRow]:
    """Column A from row 2. `file_name` of each row is the report number as the sheet shows it."""
    formulas, values = _sheet(data, data_only=False)[1], _sheet(data, data_only=True)[1]
    if _last_used_column(formulas) + len(COLUMNS) > MAX_COLUMNS:
        raise ExcelError("too_many_columns")
    used = sorted({cell.row for cell in _filled(formulas) if cell.row > 1})
    if not used:
        raise ExcelError("empty_workbook")
    if len(used) > MAX_ROWS:
        raise ExcelError("too_many_rows")
    return [_number_row(row, formulas.cell(row, 1), values.cell(row, 1)) for row in used]


def _number_row(row: int, formula_cell, cell) -> JobRow:
    if formula_cell.data_type == "f" and cell.value is None:
        return JobRow(row, "", str(formula_cell.value), "number_not_calculated")
    number = _shown_number(cell)
    if number is None:
        return JobRow(row, "", str(cell.value), "number_format")
    try:
        clean_number(number)
    except AddressError as exc:
        return JobRow(row, "", number, exc.code)
    return JobRow(row, "", number)


def _shown_number(cell) -> str | None:
    """What the user sees in the cell. None when its format shows something this cannot reproduce.

    A cell holding 12 may show QMC-0012; searching for 12 would then fetch some other report.
    """
    value, code = cell.value, cell.number_format or "General"
    if isinstance(value, (date, time, timedelta)):
        return None  # Excel turned something like 1-12 into a date
    if isinstance(value, bool) or not isinstance(value, (int, float)) or code in ("General", "@"):
        return _text(value)
    shape = _NUMBER_FORMAT.fullmatch(_FORMAT_PADDING.sub("", code.split(";")[0]))
    if shape is None or value < 0 or value != int(value):
        return None
    before, digits, after = shape.groups()
    return _literal(before) + str(int(value)).zfill(0 if "," in digits else digits.count("0")) + _literal(after)


def _literal(text: str) -> str:
    return re.sub(r'"([^"]*)"|\\(.)', lambda m: m.group(1) if m.group(1) is not None else m.group(2), text)


def _filled(sheet: Worksheet) -> list:
    """The cells that hold something. Not iter_rows: one formatted cell in column XFD would make it build millions."""
    return [cell for cell in list(sheet._cells.values()) if cell.value is not None and str(cell.value).strip()]


def _last_used_column(sheet: Worksheet) -> int:
    return max((cell.column for cell in _filled(sheet)), default=1)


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
    for area in list(sheet.merged_cells.ranges):
        if area.max_col >= first:  # a merged cell cannot be written to
            sheet.unmerge_cells(str(area))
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
    try:
        book.save(out)
    except Exception as exc:  # openpyxl can read some content that it cannot write back
        raise ExcelError("list_not_written") from exc
    return out.getvalue()


def _first_result_column(sheet: Worksheet, tr: Translator) -> int:
    """Where the result columns go: over those of an earlier run (in any language), else after the last used one."""
    used = _last_used_column(sheet)
    headers = [str(sheet.cell(1, column).value or "") for column in range(1, used + 1)]
    other = copy.copy(tr)  # its locale changes below; the caller's must not
    for locale in tr.locales:
        other.set_locale(locale)
        wanted = [other.t(f"list.{name}") for name in COLUMNS]
        for start in range(len(headers) - len(wanted) + 1):
            if headers[start:start + len(wanted)] == wanted:
                return start + 1
    return used + 1


def _cells(result: RowResult | None, tr: Translator) -> list[str]:
    if result is None:
        return [tr.t("list.not_run"), "", "", "", "", ""]
    outcome = _DOWNLOADED.get(result.status)
    reasons = [] if outcome else [tr.t(f"status.{result.status}")]
    if result.warning:
        reasons.append(tr.t(f"warnings.{result.warning}"))
    reason = " / ".join(reasons)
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
