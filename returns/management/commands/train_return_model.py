import json

from django.core.management.base import BaseCommand, CommandError

from config.errors import DomainError
from returns.ml import train


class Command(BaseCommand):
    help = "Train the return-risk model; activate it if its holdout AUC reaches --min-auc."

    def add_arguments(self, parser):
        parser.add_argument("--min-auc", type=float, default=0.60)

    def handle(self, min_auc, **options):
        try:
            version = train(min_auc)
        except DomainError as exc:
            raise CommandError(f"cannot train: {exc}") from exc
        self.stdout.write(json.dumps({"version": version.version, "metrics": version.metrics}))
        if not version.is_active:
            raise CommandError(
                f"{version.version} was saved but not activated: holdoutAuc "
                f"{version.metrics['holdoutAuc']:.3f} is below {min_auc}. "
                "The previously active version, if any, stays active."
            )
        self.stdout.write(f"{version.version} is now active.")
