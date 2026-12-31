import io
import os
import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from openpyxl import load_workbook

from file_ops_toolkit.excel import JobRow, read_jobs
from file_ops_toolkit.history import (PATH_VAR, Entry, History, HistoryError, Recorder, default_path,
                                      retry_workbook)
from file_ops_toolkit.i18n import Translator
from file_ops_toolkit.runner import FileResult, JobRun, Options, RowResult
from file_ops_toolkit.server import LOCALES_DIR
from tests.test_fetch_core import workbook_bytes

OLD, NEW = r"\\srv\share\old", r"\\srv\share\new"


def result(address, name, status="not_found", dest=""):
    return RowResult(2, address, name, status, [FileResult("s", dest, "copied")] if dest else [])


class HistoryTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "new folder" / "history.db"
        self.history = self.reopen()

    def reopen(self):
        history = History(self.path)
        self.addCleanup(history.close)
        return history

    def record(self, row_result, when, previous=None):
        self.history.save([], [(row_result, previous)], when)

    def lines(self, which="all"):
        return [(e.address, e.file_name, e.status) for e in self.history.entries(which)]

    def test_a_later_result_overwrites_the_earlier_one_and_survives_a_restart(self):
        self.record(result(OLD, "A.pdf"), 100.0)
        self.record(result(OLD + "\\", "a.PDF", "copied", "D:\\x\\a.pdf"), 200.0)
        self.history.close()
        entry, = self.reopen().entries()
        self.assertEqual((entry.status, entry.updated_at, entry.files), ("copied", 200.0, ["D:\\x\\a.pdf"]))

    def test_failed_lists_every_status_that_is_not_a_success(self):
        for number, status in enumerate(("copied", "already_copied", "not_found", "folder_missing", "error")):
            self.record(result(OLD, f"{number}.txt", status), 1.0)
        self.assertEqual([line[2] for line in self.lines("failed")], ["not_found", "folder_missing", "error"])
        self.assertEqual(self.history.counts(), {"all": 5, "failed": 3})
        self.assertEqual(len(self.history.entries("all", limit=2)), 2)

    def test_the_latest_run_comes_first_in_list_order(self):
        for name, when in (("old", 1.0), ("b", 2.0), ("a", 2.0)):
            self.record(result(OLD, name), when)
        self.assertEqual([line[1] for line in self.lines()], ["b", "a", "old"])

    def test_a_row_without_a_file_name_is_not_a_file(self):
        self.record(result(OLD, "", "missing_name"), 1.0)
        self.assertEqual(self.lines(), [])

    def test_success_in_a_new_folder_answers_the_failed_line_of_the_previous_folder(self):
        self.record(result(OLD, "a.pdf"), 1.0)
        self.record(result(OLD, "b.pdf"), 1.0)
        self.record(result(NEW, "a.pdf", "copied"), 2.0, previous=OLD)
        self.assertEqual(self.lines(), [(NEW, "a.pdf", "copied"), (OLD, "b.pdf", "not_found")])

    def test_the_previous_line_stays_when_the_new_folder_fails_or_it_was_a_success(self):
        self.record(result(OLD, "a.pdf"), 1.0)
        self.record(result(NEW, "a.pdf"), 2.0, previous=OLD)
        self.assertEqual(len(self.lines()), 2)
        self.record(result(OLD, "b.pdf", "copied"), 1.0)
        self.record(result(NEW, "b.pdf", "copied"), 2.0, previous=OLD)
        self.assertIn((OLD, "b.pdf", "copied"), self.lines())

    def test_the_same_name_in_another_folder_is_another_file_unless_the_list_says_otherwise(self):
        self.record(result(OLD, "a.pdf"), 1.0)
        self.record(result(NEW, "a.pdf", "copied"), 2.0)
        self.assertEqual(self.lines("failed"), [(OLD, "a.pdf", "not_found")])

    def test_a_file_from_a_newer_version_is_refused_and_left_alone(self):
        self.record(result(OLD, "a.pdf"), 1.0)
        self.history.close()
        db = sqlite3.connect(self.path)
        db.execute("PRAGMA user_version = 99")
        db.close()
        with self.assertRaises(HistoryError):
            self.history.entries()

    def test_two_unusable_links_to_the_same_name_are_two_files_and_keep_their_text(self):
        links = ["https://sp.example/a", "https://sp.example/b"]
        rows = read_jobs(workbook_bytes([(link, "r.pdf") for link in links]))
        recorder = Recorder(self.history, rows)
        for job in rows:
            recorder.result(RowResult(job.row, job.address, job.file_name, job.error))
        recorder.finish()
        self.assertEqual(self.lines("failed"), [(link, "r.pdf", "unsupported_link") for link in links])

    def test_rows_a_cancelled_run_did_not_reach_are_listed_without_hiding_an_earlier_result(self):
        self.record(result(OLD, "had.pdf", "copied"), 1.0)
        rows = [JobRow(2, OLD, "a.pdf"), JobRow(3, OLD, "b.pdf"), JobRow(4, OLD, "had.pdf")]
        run = JobRun(rows, str(self.path.parent / "out"), Options(), Recorder(self.history, rows))
        run.cancel()
        run.start()
        run.join(10)
        self.assertEqual(run.state, "cancelled")
        self.assertEqual(self.lines("failed"), [(OLD, "a.pdf", "not_run"), (OLD, "b.pdf", "not_run")])
        self.assertIn((OLD, "had.pdf", "copied"), self.lines())

    def test_results_that_could_not_be_saved_are_saved_later(self):
        rows = [JobRow(2, OLD, "a.pdf"), JobRow(3, OLD, "b.pdf")]
        recorder = Recorder(self.history, rows)
        with mock.patch.object(self.history, "save", side_effect=HistoryError("locked")) as save:
            recorder.start()
            recorder.result(RowResult(2, OLD, "a.pdf", "not_found"))
        self.assertEqual((save.call_count, recorder.failed), (1, True))  # no 5 s wait for every row
        recorder.finish()
        self.assertFalse(recorder.failed)
        self.assertEqual([line[1:] for line in self.lines()], [("a.pdf", "not_found"), ("b.pdf", "not_run")])

    def test_the_history_is_one_file(self):
        self.record(result(OLD, "a.pdf"), 1.0)
        self.assertEqual([p.name for p in self.path.parent.iterdir()], ["history.db"])

    def test_the_path_can_be_overridden(self):
        with mock.patch.dict(os.environ, {PATH_VAR: "/x/h.db"}):
            self.assertEqual(default_path(), Path("/x/h.db"))


class RetryWorkbookTests(unittest.TestCase):
    def export(self, *files):
        entries = [Entry(address, name, "not_found", "", "", [], 1_700_000_000.0) for address, name in files]
        return retry_workbook(entries, Translator.from_dir(LOCALES_DIR, locale="en"))

    def test_the_export_reads_back_as_the_same_list(self):
        files = [(OLD, "=1+1.txt"), (NEW, "0005"), (OLD, "1.0"), ("", "a.pdf")]
        rows = read_jobs(io.BytesIO(self.export(*files)))
        self.assertEqual([(r.address, r.file_name, r.previous) for r in rows], [(a, n, a) for a, n in files])
        self.assertEqual([r.error for r in rows], [None, None, None, "missing_address"])

    def test_a_name_with_a_control_character_does_not_break_the_export(self):
        self.assertEqual(read_jobs(io.BytesIO(self.export((OLD, "a\x07b"))))[0].file_name, "ab")

    def test_cells_are_text_and_carry_a_date(self):
        sheet = load_workbook(io.BytesIO(self.export((OLD, "=x")))).active
        self.assertEqual((sheet["B2"].data_type, sheet["B2"].number_format), ("s", "@"))
        self.assertEqual(sheet["E2"].value.year, 2023)

    def test_column_c_of_an_ordinary_list_means_nothing(self):
        self.assertIsNone(read_jobs(workbook_bytes([(NEW, "a.pdf", OLD)]))[0].previous)


if __name__ == "__main__":
    unittest.main()
