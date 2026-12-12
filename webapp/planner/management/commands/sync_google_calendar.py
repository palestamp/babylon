from typing import Any

from django.core.management.base import BaseCommand, CommandError

from planner.services import google_sync


class Command(BaseCommand):
    help = "Import the events you invited the planner's Google account to (GOOGLE_CALENDAR_ID); does nothing when off."

    def handle(self, *args: Any, **options: Any) -> None:
        if not google_sync.configured():
            self.stdout.write("Google Calendar is not configured.")
            return
        result = google_sync.sync()
        if result.error:
            raise CommandError(str(result))
        self.stdout.write(str(result))
