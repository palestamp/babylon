import logging
import time
from typing import Any

from django.core.management.base import BaseCommand, CommandParser
from django.db import close_old_connections

from scheduler import runner

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Run the scheduled jobs when they are due (see /admin/scheduler/); runs until it is stopped."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--once", action="store_true", help="Run what is due now, then stop")

    def handle(self, *args: Any, **options: Any) -> None:
        runner.register()
        if options["once"]:
            self.stdout.write(f"Ran: {', '.join(runner.tick()) or 'nothing was due'}.")
            return
        logger.info("Scheduler started")
        while True:
            try:
                runner.tick()
            except Exception:  # such as a locked database: the next round tries again
                logger.exception("Scheduler round failed")
            close_old_connections()
            time.sleep(runner.TICK_SECONDS)
