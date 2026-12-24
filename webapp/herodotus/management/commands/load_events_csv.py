import csv
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from herodotus.datetime_ext import HistoricalDateTime
from herodotus.models import Event


class Command(BaseCommand):
    help = "Load events from a CSV file with format: event_name, start, end"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("csv_file", type=str, help="Path to the CSV file containing events")
        parser.add_argument("--skip-header", action="store_true", help="Skip the first row (header row)")
        parser.add_argument(
            "--clear-existing",
            action="store_true",
            help="Clear all existing events before loading new ones",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        csv_file_path = options["csv_file"]
        skip_header = options["skip_header"]
        clear_existing = options["clear_existing"]

        try:
            with open(csv_file_path, encoding="utf-8") as csvfile:
                reader = csv.reader(csvfile)

                if skip_header:
                    next(reader, None)

                if clear_existing:
                    Event.objects.all().delete()
                    self.stdout.write(self.style.WARNING("Cleared all existing events"))

                created_count = 0
                error_count = 0

                for row_num, row in enumerate(reader, start=1):
                    if len(row) < 2:
                        self.stdout.write(
                            self.style.ERROR(
                                f"Row {row_num}: Insufficient columns (expected at least 2, got {len(row)})"
                            )
                        )
                        error_count += 1
                        continue
                    event_name = row[0].strip()
                    start_str = row[1].strip()
                    end_str = row[2].strip()
                    event_type = row[3].strip()

                    if not event_name:
                        self.stdout.write(self.style.ERROR(f"Row {row_num}: Event name is empty"))
                        error_count += 1
                        continue

                    try:
                        start_timestamp = self.parse_timestamp(start_str)
                        end_timestamp = self.parse_timestamp(end_str)

                        if not start_timestamp:
                            self.stdout.write(self.style.ERROR(f"Row {row_num}: Invalid start timestamp"))
                            error_count += 1
                            continue

                        if start_timestamp and end_timestamp and (start_timestamp >= end_timestamp):
                            self.stdout.write(
                                self.style.ERROR(f"Row {row_num}: Start timestamp must be before end timestamp")
                            )
                            error_count += 1
                            continue

                        event = Event.objects.create(
                            title=event_name,
                            start_timestamp_iso=start_timestamp.to_iso(),
                            end_timestamp_iso=end_timestamp.to_iso() if end_timestamp else "",
                            start_timestamp=start_timestamp.key,
                            end_timestamp=end_timestamp.key if end_timestamp else None,
                            event_type=event_type,
                        )

                        created_count += 1
                        self.stdout.write(
                            self.style.SUCCESS(f"Created event: {event.title} ({start_timestamp} - {end_timestamp})")
                        )

                    except ValueError as e:
                        self.stdout.write(self.style.ERROR(f"Row {row_num}: Date parsing error - {str(e)}"))
                        error_count += 1
                        continue
                    except Exception as e:
                        self.stdout.write(self.style.ERROR(f"Row {row_num}: Error creating event - {str(e)}"))
                        error_count += 1
                        continue

                self.stdout.write(
                    self.style.SUCCESS(f"\nSummary: {created_count} events created, {error_count} errors")
                )

        except FileNotFoundError as e:
            raise CommandError(f"CSV file not found: {csv_file_path}") from e
        except Exception as e:
            raise CommandError(f"Error reading CSV file: {str(e)}") from e

    def parse_timestamp(self, timestamp_str: str) -> HistoricalDateTime | None:
        """
        Parse timestamp string in various formats.
        Supports ISO format, Django's parse_datetime, and common date formats.
        """

        if not timestamp_str:
            return None

        return HistoricalDateTime.from_iso(timestamp_str)
