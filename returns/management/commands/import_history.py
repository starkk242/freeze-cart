import csv
import json

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from returns.importer import import_history


class Command(BaseCommand):
    help = "Import past orders from a CSV file. Safe to run again."

    def add_arguments(self, parser):
        parser.add_argument("path")
        parser.add_argument("--rejects", default="rejects.csv", help="where rejected rows go")

    def handle(self, path, rejects, **options):
        try:
            result = import_history(path, rejects)
        except (OSError, ValueError, csv.Error, DatabaseError) as exc:
            raise CommandError(
                f"import stopped: {exc}\nCompleted batches are saved; fix the cause and rerun."
            ) from exc
        self.stdout.write(json.dumps(result))
