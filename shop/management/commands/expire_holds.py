from django.core.management.base import BaseCommand
from django.utils import timezone

from shop.services import expire_holds


class Command(BaseCommand):
    help = "Expire every hold that is due and return its stock. Run it every minute."

    def handle(self, **options):
        self.stdout.write(f"expired {expire_holds(timezone.now())}")
