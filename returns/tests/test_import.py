import csv
import tempfile
from datetime import UTC, datetime
from io import StringIO
from json import loads
from pathlib import Path

from django.conf import settings
from django.core.management import CommandError, call_command
from django.db import connection
from django.test import TestCase, override_settings

from returns.importer import COLUMNS, import_history
from returns.models import HistoricalOrder

HISTORY = settings.BASE_DIR / "order_history.csv"
REJECTED = {
    "duplicate_order_id": 2,
    "invalid_email": 2,
    "unknown_sku": 1,
    "extra_not_allowed": 1,
    "bad_total": 1,
    "bad_date": 2,
    "bad_returned": 1,
}


class ImportTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.rejects = self.dir / "rejects.csv"

    def run_command(self):
        out = StringIO()
        call_command("import_history", HISTORY, rejects=self.rejects, stdout=out)
        return loads(out.getvalue().splitlines()[-1])

    def import_rows(self, *rows, **kwargs):
        path = self.dir / "in.csv"
        with open(path, "w", newline="") as f:
            csv.writer(f).writerows([COLUMNS, *rows])
        return import_history(path, self.rejects, **kwargs)

    def reasons(self):
        with open(self.rejects, newline="") as f:
            return [(row["order_id"], row["reason"]) for row in csv.DictReader(f)]

    def test_order_history_counts_and_second_run(self):
        self.assertEqual(
            self.run_command(), {"created": 112, "skippedExisting": 0, "rejected": REJECTED}
        )
        before = list(HistoricalOrder.objects.order_by("id").values())
        self.assertEqual(
            self.run_command(), {"created": 0, "skippedExisting": 112, "rejected": REJECTED}
        )
        self.assertEqual(list(HistoricalOrder.objects.order_by("id").values()), before)
        self.assertEqual(len(self.reasons()), 10)

        ada = HistoricalOrder.objects.get(order_id="H0003")
        self.assertEqual((ada.email, ada.extra_code), ("ada@example.com", None))
        # The first H0008 wins, not the later duplicate.
        self.assertEqual(HistoricalOrder.objects.get(order_id="H0008").email, "eli@example.com")

    def test_first_failed_check_wins_and_values_are_normalised(self):
        good = ["a@b.c", "lamp", "", "web", "2026-01-01T00:00:00Z", "8000", "0"]
        result = self.import_rows(
            ["1", "bad", "desk", "x", "fax", "never", "1", "maybe"],
            ["2", "a@b.c", "desk", "x", "fax", "never", "1", "maybe"],
            ["3", "a@b.c", "lamp", "cushion", "fax", "never", "1", "maybe"],
            ["4", "a@b.c", "stool", "cushion", "fax", "never", "12000", "maybe"],
            ["5", "a@b.c", "lamp", "", "fax", "2026-01-01T00:00:00", "8000", "maybe"],
            ["6", "a@b.c", "lamp", "", "fax", "2026-01-01T00:00:00Z", "8000", "maybe"],
            ["7", "a@b.c", "lamp", "", "fax", "2026-01-01T00:00:00Z", "8000", "0"],
            ["1", *good],  # the earlier line counts even though it was rejected
            ["8", "a@b.c"],  # short row
            [
                "9",
                "A@B.c",
                "STOOL ",
                " Cushion",
                "APP",
                "2026-01-01T01:30:00+02:00",
                "14500",
                "YES",
            ],
        )
        self.assertEqual(result["created"], 1)
        self.assertEqual(
            self.reasons(),
            [
                ("1", "invalid_email"),
                ("2", "unknown_sku"),
                ("3", "extra_not_allowed"),
                ("4", "bad_total"),
                ("5", "bad_date"),
                ("6", "bad_returned"),
                ("7", "bad_channel"),
                ("1", "duplicate_order_id"),
                ("8", "unknown_sku"),
            ],
        )
        row = HistoricalOrder.objects.values().get()
        row.pop("id")
        self.assertEqual(
            row,
            {
                "order_id": "9",
                "email": "a@b.c",
                "sku": "stool",
                "extra_code": "cushion",
                "channel": "app",
                "created_at": datetime(2025, 12, 31, 23, 30, tzinfo=UTC),
                "total_cents": 14500,
                "returned": True,
            },
        )

    def test_duplicates_are_found_across_batches(self):
        good = ["a@b.c", "lamp", "", "web", "2026-01-01T00:00:00Z", "8000", "0"]
        result = self.import_rows(*([i, *good] for i in "ababcc"), batch_size=2)
        self.assertEqual(
            result, {"created": 3, "skippedExisting": 0, "rejected": {"duplicate_order_id": 3}}
        )

    def test_refuses_to_overwrite_its_own_input(self):
        path = self.dir / "in.csv"
        path.write_text("keep me")
        with self.assertRaises(CommandError):
            call_command("import_history", path, rejects=path)
        self.assertEqual(path.read_text(), "keep me")

    def test_wrong_header_stops_before_anything_is_written(self):
        path = self.dir / "in.csv"
        path.write_text("order_id,email\n1,a@b.c\n")
        with self.assertRaisesMessage(CommandError, "expected the header"):
            call_command("import_history", path, rejects=self.rejects)
        self.assertFalse(self.rejects.exists())

    def test_unstorable_email_rejects_the_row_not_the_import(self):
        rest = ["lamp", "", "web", "2026-01-01T00:00:00Z", "8000", "0"]
        result = self.import_rows(
            ["1", "a\0@b.c", *rest], ["2", "x" * 9000 + "@b.c", *rest], ["3", "a@b.c", *rest]
        )
        self.assertEqual((result["created"], result["rejected"]), (1, {"invalid_email": 2}))

    @override_settings(DEBUG=True)
    def test_debug_mode_does_not_accumulate_queries(self):
        rest = ["a@b.c", "lamp", "", "web", "2026-01-01T00:00:00Z", "8000", "0"]
        self.import_rows(*([i, *rest] for i in range(20)), batch_size=1)
        self.assertLess(len(connection.queries_log), 5)
