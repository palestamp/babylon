from typing import Any

from django.core.management.base import BaseCommand, CommandParser

from tasks import worker


class Command(BaseCommand):
    help = "Run background tasks: those enqueued by a page and the scheduled ones (/admin/tasks/). Runs until stopped."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--once", action="store_true", help="Run what is due or waiting now, then stop")

    def handle(self, *args: Any, **options: Any) -> None:
        if options["once"]:
            self.stdout.write(f"Due: {', '.join(worker.run_once()) or 'nothing'}.")
        else:
            worker.run_forever()
