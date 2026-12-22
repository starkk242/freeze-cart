from django.core.management.base import BaseCommand, CommandError

from config.errors import DomainError
from returns.ml import activate_by_name


class Command(BaseCommand):
    help = "Make a saved model version the active one, for example to roll back."

    def add_arguments(self, parser):
        parser.add_argument("version")

    def handle(self, version, **options):
        try:
            activate_by_name(version)
        except DomainError as exc:
            raise CommandError(f"{version} was not activated: {exc.code}") from exc
        self.stdout.write(f"{version} is now active.")
