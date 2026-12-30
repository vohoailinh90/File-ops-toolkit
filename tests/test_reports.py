import contextlib
import io
import json
import os
import threading
import time
import unittest
import zipfile
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from openpyxl import Workbook, load_workbook
from openpyxl.styles import PatternFill
from openpyxl.worksheet.worksheet import Worksheet

from file_ops_toolkit import cli
from file_ops_toolkit.excel import ExcelError
from file_ops_toolkit.i18n import Translator
from file_ops_toolkit.paths import AddressError
from file_ops_toolkit.report_list import read_numbers, result_name, save_new, template, updated_list
from file_ops_toolkit.reports import clean_folders, clean_number, holds_number, run_reports
from file_ops_toolkit.runner import DestinationError
from tests.test_fetch_core import touch
from tests.test_fetch_server import ServerTests as _ServerBase


def number_list(numbers, edit=None) -> bytes:
    book = Workbook()
    book.active.append(["Report No", "Customer"])
    for number in numbers:
        book.active.append([number, "c"])
    if edit is not None:
        edit(book.active)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def translator(locale="en") -> Translator:
    return Translator.from_dir(cli.LOCALES_DIR, locale)


class Folders(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.a, self.b, self.dest = self.root / "a", self.root / "b", self.root / "out"
        self.a.mkdir()
        self.b.mkdir()

    def run_list(self, numbers, folders=None, **options):
        rows = read_numbers(number_list(numbers))
        return run_reports(rows, [str(f) for f in folders or (self.a, self.b)], str(self.dest), **options)


class NumberTests(unittest.TestCase):
    def test_a_number_matches_only_when_it_stands_whole(self):
        cases = {
            "123": (("qmc_123_rev1", True), ("qmc123", True), ("123a", True), ("1234", False), ("0123", False),
                    ("1234_123", True)),
            "qmc-12": (("x_qmc-12", True), ("aqmc-12", False), ("qmc-123", False), ("qmc_12", False)),
            "12a": (("12a_1", True), ("12ab", False)),
        }
        for number, names in cases.items():
            for name, expected in names:
                with self.subTest(number=number, name=name):
                    self.assertEqual(holds_number(name, number), expected)

    def test_what_is_not_a_report_number_is_refused(self):
        for raw, code in (("", "missing_number"), (".pdf", "missing_number"), ("N/A", "invalid_number"),
                          ("TBD", "invalid_number"), ("..\\12", "invalid_number"), ("a/12", "invalid_number")):
            with self.subTest(raw=raw), self.assertRaises(AddressError) as ctx:
                clean_number(raw)
            self.assertEqual(ctx.exception.code, code)
        self.assertEqual(clean_number(" QMC-１２.PDF "), "qmc-12")

    def test_folders_are_validated_and_repeats_dropped(self):
        self.assertEqual(clean_folders(["", " /x/a ", "/x/a/", "/x/b"]), ["/x/a", "/x/b"])
        for raw, code in (([" ", '""'], "no_folders"), (["reports"], "invalid_address"),
                          (["https://c.sharepoint.com/sites/x"], "unsupported_link"),
                          ([f"/x/{n}" for n in range(51)], "too_many_folders")):
            with self.subTest(code=code), self.assertRaises(AddressError) as ctx:
                clean_folders(raw)
            self.assertEqual(ctx.exception.code, code)


class RunTests(Folders):
    def test_the_newest_pdf_across_the_folders_is_copied_and_the_others_are_named(self):
        old = touch(self.a / "R_100.pdf", "old", 1_000)
        new = touch(self.b / "sub" / "R_100_rev2.PDF", "new", 9_000)
        touch(self.b / "R_100_rev3.xlsx", "not a pdf", 99_000)
        [result] = self.run_list(["100"])
        self.assertEqual(result.status, "copied")
        self.assertEqual([p.name for p in self.dest.iterdir()], ["R_100_rev2.PDF"])
        self.assertEqual([(f.source, f.outcome) for f in result.files], [(str(new), "copied"), (str(old), "older")])
        self.assertTrue(result.finished_at)

    def test_sub_folders_are_left_out_when_asked(self):
        touch(self.a / "sub" / "100.pdf")
        self.assertEqual(self.run_list(["100"], recursive=False)[0].status, "not_found")

    def test_the_kind_of_separator_does_not_matter_but_its_place_does(self):
        file = touch(self.a / "1K01_12B_005.pdf")
        for number in ("1K01-12B-005", "1k01 12b 005", "1K01_12B-005", "1K01－12B – 005"):
            with self.subTest(number=number):
                self.assertEqual([f.source for f in self.run_list([number])[0].files], [str(file)])
        for number in ("1K0112B005", "1K01-12B-00", "1K01-12B-0055", "1K01-1-2B-005"):
            with self.subTest(number=number):
                self.assertEqual(self.run_list([number])[0].status, "not_found")

    def test_wildcards_in_the_list_are_plain_text(self):
        touch(self.a / "R_100.pdf")
        self.assertEqual([r.status for r in self.run_list(["1*", "10?", "R.100"])], ["not_found"] * 3)

    def test_overlapping_folders_do_not_repeat_a_file(self):
        touch(self.a / "sub" / "100.pdf")
        [result] = self.run_list(["100"], [self.a, self.a / "sub"])
        self.assertEqual(len(result.files), 1)

    def test_a_second_run_reports_the_file_as_already_there(self):
        touch(self.a / "100.pdf", mtime=5_000)
        self.run_list(["100"])
        self.assertEqual(self.run_list(["100"])[0].status, "already_copied")
        self.assertEqual(len(list(self.dest.iterdir())), 1)

    def test_a_folder_that_cannot_be_opened_does_not_stop_the_others_and_is_reported(self):
        touch(self.a / "100.pdf")
        gone = self.root / "gone"
        found, missing = self.run_list(["100", "200"], [gone, self.a])
        self.assertEqual((found.status, found.warning), ("copied", "report_scan_incomplete"))
        self.assertEqual((missing.status, missing.detail), ("scan_incomplete", str(gone)))
        [only] = self.run_list(["100"], [gone])
        self.assertEqual((only.status, only.detail), ("folder_missing", str(gone)))

    def test_a_failed_copy_is_an_error_and_an_older_file_is_not_used_instead(self):
        touch(self.a / "100.pdf", mtime=1_000)
        touch(self.a / "100_new.pdf", mtime=2_000)
        with mock.patch("file_ops_toolkit.reports.copy_without_overwrite", side_effect=PermissionError(13, "denied")):
            [result] = self.run_list(["100"])
        self.assertEqual((result.status, result.detail), ("error", "denied"))
        self.assertFalse(self.dest.exists())

    def test_a_destination_inside_a_searched_folder_is_refused(self):
        self.dest = self.a / "out"
        with self.assertRaises(DestinationError):
            self.run_list(["100"])
        self.assertFalse(self.dest.exists())


class ListTests(Folders):
    def cells(self, data, row):
        return [cell.value for cell in load_workbook(io.BytesIO(data)).active[row]]

    def test_numbers_are_read_as_shown_and_blank_rows_skipped(self):
        def edit(sheet):
            sheet["A2"].number_format = "000000"
            sheet["B4"] = None
        rows = read_numbers(number_list([39, 230005433535, None, None, "TBD"], edit))
        self.assertEqual([(r.row, r.file_name, r.error) for r in rows],
                         [(2, "000039", None), (3, "230005433535", None), (5, "", "missing_number"),
                          (6, "TBD", "invalid_number")])
        for data, code in ((b"junk", "unreadable_workbook"), (number_list([]), "empty_workbook")):
            with self.subTest(code=code), self.assertRaises(ExcelError) as ctx:
                read_numbers(data)
            self.assertEqual(ctx.exception.code, code)

    def test_a_number_is_searched_as_its_format_shows_it(self):
        cases = (('"QMC-"0000', 12, "QMC-0012"), ("0000;@", 39, "0039"), ("00000_)", 39, "00039"), ("0_ ", 39, "39"),
                 ("#,##0", 12345, "12345"), ("0", 7, "7"), ("\\R0", 7, "R7"), ("000-000", 123456, None),
                 ("0.00E+00", 123, None), ("0", 1.5, None), ("yyyy-mm-dd", datetime(2024, 1, 12), None),
                 # the section that applies to the value
                 ("[>=100]0000;000000", 12, None), ("[>5]0000;000000", 3, None),
                 ("0000;-0;000", 0, "000"), ("0000;-0", 0, "0000"),
                 ("0;-0;;@", 0, None), ("[Red]0000", 12, "0012"), ("#", 0, None),
                 # codes inside quoted or escaped text are text
                 ('"[R]"0000', 12, "[R]0012"), ('"R_1"0000', 12, "R_10012"), ('"a;b"0', 12, "a;b12"),
                 # the value itself is not shown
                 ('"R123"', 12, None), ('""', 12, None), (";;;", 12, None),
                 # text has formats too
                 ('"QMC-"@', "12", "QMC-12"), ("0000", "12", "12"), ("_(* #,##0_);_(@_)", "12", "12"),
                 ("0;0;0;", "12", None),
                 ('"R"@', " 12", "R 12"), ('@"R"', "12 ", "12 R"), ('"R"@', "12 ", "R12"))
        for code, value, shown in cases:
            with self.subTest(code=code, value=value):
                [row] = read_numbers(number_list([value], lambda s: setattr(s["A2"], "number_format", code)))
                self.assertEqual((row.file_name, row.error) if shown else row.error,
                                 (shown, None) if shown else "number_format")

    def test_the_template_holds_no_row_and_a_filled_one_is_read(self):
        for locale in ("en", "ja", "vi"):
            with self.subTest(locale=locale):
                data = template(translator(locale))
                with self.assertRaises(ExcelError) as ctx:
                    read_numbers(data)
                self.assertEqual(ctx.exception.code, "empty_workbook")
                book = load_workbook(io.BytesIO(data))
                self.assertEqual(book.active.column_dimensions["A"].number_format, "@")
                book.active["A2"], book.active["A2"].number_format = "0042", "@"
                out = io.BytesIO()
                book.save(out)
                self.assertEqual([r.file_name for r in read_numbers(out.getvalue())], ["0042"])

    def test_a_formula_without_a_saved_result_is_reported(self):
        [row] = read_numbers(number_list(["=1000+1"], lambda s: s.__setitem__("B2", None)))
        self.assertEqual((row.row, row.error), (2, "number_not_calculated"))

    def test_a_formatted_cell_far_right_does_not_make_the_list_huge(self):
        def edit(sheet):
            sheet["XFD400"].fill = PatternFill("solid", fgColor="FFFF00")
        data = number_list(["100"], edit)
        with mock.patch.object(Worksheet, "iter_rows", side_effect=AssertionError("walks every cell")):
            rows = read_numbers(data)
            out = updated_list(data, rows, [], translator())
        self.assertEqual(self.cells(out, 2)[2], "Not processed (cancelled)")
        with self.assertRaises(ExcelError):
            read_numbers(number_list(["1"], lambda s: s.__setitem__("XFD1", "x")))

    def test_merged_cells_in_the_result_columns_are_split(self):
        data = number_list(["100", "200"], lambda sheet: sheet.merge_cells("C2:D3"))
        rows = read_numbers(data)
        out = updated_list(data, rows, run_reports(rows, [str(self.a)], str(self.dest)), translator())
        self.assertEqual(self.cells(out, 3)[2:4], ["Failed", "File not found"])

    def test_a_failed_copy_keeps_its_reason_when_a_folder_was_skipped_too(self):
        touch(self.a / "100.pdf")
        data = number_list(["100"])
        rows, gone = read_numbers(data), str(self.root / "gone")
        with mock.patch("file_ops_toolkit.reports.copy_without_overwrite", side_effect=PermissionError(13, "denied")):
            results = run_reports(rows, [str(self.a), gone], str(self.dest))
        error = self.cells(updated_list(data, rows, results, translator()), 2)[3]
        for part in ("Copy failed", "denied", "newer version", gone):
            self.assertIn(part, error)

    def test_the_copy_keeps_the_sheet_and_adds_downloads_and_errors(self):
        source = touch(self.a / "R_100.pdf")
        data = number_list(["100", "200", "300"], lambda sheet: sheet.__setitem__("C2", "=1+1"))
        rows = read_numbers(data)
        results = run_reports(rows, [str(self.a)], str(self.dest))[:2]  # as if cancelled before row 4
        out = updated_list(data, rows, results, translator())
        self.assertEqual(self.cells(out, 1)[:5], ["Report No", "Customer", None, "Download result", "Error"])
        self.assertEqual(self.cells(out, 2)[:7],
                         ["100", "c", "=1+1", "Downloaded", None, str(self.dest / "R_100.pdf"), str(source)])
        self.assertEqual(self.cells(out, 3)[3:5], ["Failed", "File not found"])
        self.assertEqual(self.cells(out, 4)[3], "Not processed (cancelled)")

    def test_an_updated_list_run_again_in_another_language_reuses_its_columns(self):
        data = number_list(["100"])
        rows = read_numbers(data)
        first = updated_list(data, rows, run_reports(rows, [str(self.a)], str(self.dest)), translator("vi"))
        touch(self.a / "100.pdf")
        again = updated_list(first, rows, run_reports(rows, [str(self.a)], str(self.dest)), translator("en"))
        self.assertEqual(len(self.cells(again, 1)), 8)
        self.assertEqual(self.cells(again, 2)[2:4], ["Downloaded", None])

    def test_a_path_that_looks_like_a_formula_stays_text(self):
        data = number_list(["100"])
        rows = read_numbers(data)
        [result] = run_reports(rows, [str(self.a)], str(self.dest))
        result.detail, result.finished_at = "", "=cmd()\x01"
        sheet = load_workbook(io.BytesIO(updated_list(data, rows, [result], translator()))).active
        self.assertEqual((sheet["H2"].value, sheet["H2"].data_type), ("=cmd()", "s"))

    def test_result_names_never_replace_a_file_and_keep_macros_in_xlsm(self):
        self.assertEqual(result_name("list.xlsm", number_list(["1"])), "list_result.xlsx")
        macro = io.BytesIO(number_list(["1"]))
        with zipfile.ZipFile(macro, "a") as archive:
            archive.writestr("xl/vbaProject.bin", b"x")
        self.assertEqual(result_name("list.xlsm", macro.getvalue()), "list_result.xlsm")
        save_new(self.a, "x.xlsx", b"1")
        self.assertEqual(save_new(self.a, "x.xlsx", b"2").name, "x (2).xlsx")
        self.assertEqual((self.a / "x.xlsx").read_bytes(), b"1")


class ApiTests(Folders):
    call = _ServerBase.call

    def setUp(self):
        super().setUp()
        from file_ops_toolkit.server import make_server
        self.server = make_server()
        self.state = self.server.app_state
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def start(self, **request):
        status, body, _ = self.call("/api/reports/run", "POST", json.dumps(request).encode())
        return status, json.loads(body).get("error")

    def test_upload_run_status_and_updated_list(self):
        touch(self.a / "100.pdf")
        status, body, _ = self.call("/api/reports/upload", "POST", number_list(["100", "200"]),
                                    headers={"X-File-Name": "C:%5Cx%5Cs%E1%BB%91.xlsx"})
        self.assertEqual((status, json.loads(body)["file"]), (200, "số.xlsx"))
        gone = str(self.root / "gone")
        self.assertEqual(self.start(folders=[str(self.a), gone], dest=str(self.dest)), (200, None))
        self.state.reports.run.join(10)
        snap = json.loads(self.call("/api/reports/status")[1])
        self.assertEqual((snap["state"], snap["counts"]), ("done", {"copied": 1, "scan_incomplete": 1}))
        self.assertEqual(snap["failed_folders"], [{"path": gone, "code": "folder_missing"}])
        status, data, headers = self.call("/api/reports/list.xlsx?lang=vi")
        self.assertEqual(status, 200)
        self.assertIn("s%E1%BB%91_result.xlsx", headers["Content-Disposition"])
        self.assertEqual(load_workbook(io.BytesIO(data)).active["C2"].value, "Đã tải")

    def test_every_call_needs_the_token(self):
        for path, method in (("upload", "POST"), ("run", "POST"), ("cancel", "POST"), ("status", "GET"),
                             ("list.xlsx", "GET"), ("template.xlsx", "GET")):
            with self.subTest(path=path):
                body = b"{}" if method == "POST" else None
                self.assertEqual(self.call(f"/api/reports/{path}", method, body, token=False)[0], 401)

    def test_the_template_downloads_in_the_chosen_language(self):
        status, data, headers = self.call("/api/reports/template.xlsx?lang=vi")
        self.assertEqual(status, 200)
        self.assertIn("report-number-template.xlsx", headers["Content-Disposition"])
        self.assertEqual(load_workbook(io.BytesIO(data)).sheetnames, ["Danh sách", "Hướng dẫn"])

    def test_bad_requests_get_codes(self):
        folder, dest = str(self.a), str(self.dest)
        self.assertEqual(self.call("/api/reports/list.xlsx")[0], 409)
        self.assertEqual(self.start(folders=[folder], dest=dest), (409, "no_list"))
        self.call("/api/reports/upload", "POST", number_list(["100"]))
        self.assertEqual(self.start(folders=folder, dest=dest), (400, "bad_request"))
        self.assertEqual(self.start(folders=[], dest=dest), (422, "no_folders"))
        self.assertEqual(self.start(folders=["https://x.sharepoint.com/a"], dest=dest), (422, "unsupported_link"))
        self.assertEqual(self.start(folders=[folder], dest=str(self.a / "in")), (422, "dest_inside_source"))
        self.assertEqual(self.call("/api/reports/run", "POST", b"[]")[0], 400)

    def test_a_running_search_cannot_be_replaced_and_can_be_cancelled(self):
        self.call("/api/reports/upload", "POST", number_list(["100"]))
        release = threading.Event()
        self.addCleanup(release.set)
        real = os.path.isdir

        def slow(path):
            if str(path) == str(self.a):
                release.wait(10)
            return real(path)
        with mock.patch("file_ops_toolkit.finder.os.path.isdir", slow):
            request = {"folders": [str(self.a)], "dest": str(self.dest)}
            self.assertEqual(self.start(**request)[0], 200)
            self.assertEqual(self.start(**request), (409, "run_in_progress"))
            self.assertEqual(self.call("/api/reports/upload", "POST", number_list(["1"]))[0], 409)
            for _ in range(100):
                if json.loads(self.call("/api/reports/status")[1])["searching"] == str(self.a):
                    break
                time.sleep(0.02)
            else:
                self.fail("the folder being searched is not reported")
            self.call("/api/reports/cancel", "POST", b"{}")
            release.set()
            self.state.reports.run.join(10)
        self.assertEqual(json.loads(self.call("/api/reports/status")[1])["state"], "cancelled")


class CliTests(Folders):
    def test_find_reports_leaves_the_updated_list_in_the_destination(self):
        touch(self.a / "100.pdf")
        listing = self.root / "list.xlsx"
        listing.write_bytes(number_list(["100", "200"]))
        before = listing.read_bytes()
        args = ["--lang", "en", "find-reports", str(listing), str(self.dest), "--folder", str(self.a),
                "--folder", str(self.b)]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(args), 1)  # one number was not found
        self.assertEqual({p.name for p in self.dest.iterdir()}, {"100.pdf", "list_result.xlsx"})
        self.assertIn("list_result.xlsx", out.getvalue())
        self.assertEqual(listing.read_bytes(), before)

    def test_a_web_link_exits_2(self):
        listing = self.root / "list.xlsx"
        listing.write_bytes(number_list(["100"]))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(cli.main(["--lang", "en", "find-reports", str(listing), str(self.dest),
                                       "--folder", "https://x.sharepoint.com/a"]), 2)
        self.assertIn("OneDrive", err.getvalue())


del _ServerBase  # imported for `call` only; left here, its tests would run twice

if __name__ == "__main__":
    unittest.main()
