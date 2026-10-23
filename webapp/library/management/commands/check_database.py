from __future__ import annotations

from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser

from library.services import database_backup


class Command(BaseCommand):
    help = "Run PRAGMA integrity_check and foreign_key_check on the database (or a backup file)"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("path", nargs="?", default=None, help="File to check (default: the database)")

    def handle(self, *args: Any, **options: Any) -> None:
        path = options["path"] or settings.DATABASE_PATH
        problems = database_backup.integrity_check(path)
        if problems:
            raise CommandError(f"{path} has problems:\n" + "\n".join(problems))
        self.stdout.write(self.style.SUCCESS(f"{path}: ok"))
