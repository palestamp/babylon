from typing import Any

from django.core.management.base import BaseCommand

from library.services.jobs import purge_jobs


class Command(BaseCommand):
    help = "Fail interrupted background jobs and delete finished ones past JOB_RETENTION_HOURS."

    def handle(self, *args: Any, **options: Any) -> None:
        self.stdout.write(f"Deleted {purge_jobs()} job(s).")
