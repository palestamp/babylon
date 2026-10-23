from __future__ import annotations

from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser

from library.services import database_backup


class Command(BaseCommand):
    help = "Restore the SQLite database from a backup file (stop the app first)"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("backup", help="Backup file to restore")
        parser.add_argument("--yes", action="store_true", help="Confirm replacing the current database")

    def handle(self, *args: Any, **options: Any) -> None:
        target = settings.DATABASE_PATH
        if not options["yes"]:
            raise CommandError(f"This replaces {target} with {options['backup']}; pass --yes to confirm")
        try:
            moved = database_backup.restore_backup(options["backup"], target)
        except database_backup.BackupError as exc:
            raise CommandError(str(exc)) from exc
        if moved:
            self.stdout.write(f"Previous database kept as {moved}")
        self.stdout.write(self.style.SUCCESS(f"Restored {target}"))
