from typing import Any

from django.core.management.base import BaseCommand, CommandError

from planner.services import google_sync


class Command(BaseCommand):
    help = (
        "Import the events you invited the planner's Google account to (GOOGLE_CALENDAR_ID) and read when your work "
        "calendar is busy (GOOGLE_WORK_CALENDAR_ID); does nothing for one that is off."
    )

    def handle(self, *args: Any, **options: Any) -> None:
        results = google_sync.sync_all()
        said = "\n".join(map(str, results)) or "Google Calendar is not configured."
        if any(result.error for result in results):
            raise CommandError(said)
        self.stdout.write(said)
