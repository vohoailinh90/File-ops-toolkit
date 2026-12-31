"""The report-number list: read it from an .xlsx, and write a copy of it with each row's result added."""

from __future__ import annotations

import copy
import io
import re
import zipfile
from datetime import date, time, timedelta
from pathlib import Path
from typing import Callable

from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font
from openpyxl.worksheet.worksheet import Worksheet

from .copier import MAX_RENAMES, _numbered
from .excel import MAX_ROWS, ExcelError, JobRow, _text
from .i18n import Translator
from .paths import AddressError
from .reports import clean_number
from .runner import RowResult

TEMPLATE_NAME = "report-number-template.xlsx"
GUIDE = ("one_per_row", "whole_number", "as_text", "keep_header", "other_columns")
COLUMNS = ("result", "error", "file", "source", "older", "time")
_WIDTHS = (18, 40, 50, 50, 40, 20)
MAX_COLUMNS = 16_384  # Excel's own limit
# One piece of a number format. Quoted and escaped text comes first, so nothing inside it is read as a code.
_FORMAT_PIECE = re.compile(r"""
    "(?P<quoted>[^"]*)" | \\(?P<escaped>.) | (?P<plain>[-+ ()]) | (?P<end>;)
  | (?P<spacing>_. | \*[ ] | \[(?:black|blue|cyan|green|magenta|red|white|yellow|color ?[0-9]+)\])
  | (?P<value>\#,\#\#0 | \#*0+ | \#+ | @) | (?P<other>.)
""", re.VERBOSE | re.IGNORECASE | re.DOTALL)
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
    number = number.strip()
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
    if value is None or isinstance(value, bool) or code in ("General", "@"):
        return _text(value)
    sections = _format_sections(code)
    if isinstance(value, str):
        section = sections[3] if len(sections) > 3 else sections[-1]
        if len(sections) < 4 and ("value", "@") not in section:
            return _text(value)  # a format without a text part leaves text as it is
        return _render(section, "@", lambda _: value)  # unstripped: its spaces may end up inside
    if value < 0 or value != int(value):
        return None
    section = sections[2] if value == 0 and len(sections) > 2 else sections[0]
    return _render(section, "0", lambda digits: _digits(int(value), digits))


def _format_sections(code: str) -> list[list[tuple[str, str]]]:
    """The `;`-separated parts of a number format, each as (kind, text) pieces."""
    sections: list[list[tuple[str, str]]] = [[]]
    for match in _FORMAT_PIECE.finditer(code):
        kind = match.lastgroup or "other"
        if kind == "end":
            sections.append([])
        else:
            sections[-1].append((kind, match.group(kind)))
    return sections


def _render(section: list[tuple[str, str]], wanted: str, show: Callable[[str], str | None]) -> str | None:
    """The section's fixed text around its one value. None for a condition, a date code, a hidden value, ..."""
    values = [text for kind, text in section if kind == "value"]
    if len(values) != 1 or (values[0] == "@") != (wanted == "@") or any(kind == "other" for kind, _ in section):
        return None
    shown = show(values[0])
    if shown is None:
        return None
    return "".join(shown if kind == "value" else text for kind, text in section if kind != "spacing")


def _digits(value: int, code: str) -> str | None:
    if value == 0 and "0" not in code:
        return None  # `#` shows nothing for zero
    return str(value).zfill(0 if "," in code else code.count("0"))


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


def template(tr: Translator) -> bytes:
    """An empty list to fill in. Column A is Text, so Excel keeps 0042 and does not turn 1-12 into a date.

    The rules are on a second sheet: an example row on the first would be searched for like any other.
    """
    book = Workbook()
    sheet = book.active
    sheet.title = tr.t("template.sheet")
    _write(sheet["A1"], tr.t("reports.number"))
    sheet["A1"].font = Font(bold=True)
    sheet.column_dimensions["A"].width = 30
    sheet.column_dimensions["A"].number_format = "@"
    sheet.freeze_panes = "A2"
    guide = book.create_sheet(tr.t("template.guide"))
    guide.column_dimensions["A"].width = 100
    for row, name in enumerate(GUIDE, start=1):
        cell = guide.cell(row, 1)
        _write(cell, f"{row}. " + tr.t(f"template.{name}"))
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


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
