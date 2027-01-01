from typing import Any

from django.core.management.base import BaseCommand

from planner.services.retention import purge


class Command(BaseCommand):
    help = (
        "Delete planner history that ended longer ago than the 'History kept' setting (0 keeps everything), and events "
        "from Google Calendar that ended over a week ago."
    )

    def handle(self, *args: Any, **options: Any) -> None:
        self.stdout.write(str(purge()))
