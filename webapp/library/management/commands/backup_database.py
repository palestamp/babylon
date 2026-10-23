from __future__ import annotations

from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser

from library.services import database_backup


class Command(BaseCommand):
    help = "Back up the SQLite database (online, integrity-checked) and prune old backups"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--dir",
            default=None,
            help="Backup directory (default: BACKUP_DIR or a 'backups' folder next to the database)",
        )
        parser.add_argument("--keep", type=int, default=None, help="Backups to keep (default: BACKUP_KEEP or 14)")

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            path = database_backup.create_backup(
                settings.DATABASE_PATH,
                options["dir"] or settings.BACKUP_DIR,
                options["keep"] or settings.BACKUP_KEEP,
            )
        except database_backup.BackupError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(f"Backup written to {path}"))
