import csv
from datetime import datetime
from django.core.management.base import BaseCommand, CommandError
from django.utils.dateparse import parse_datetime
from herodotus.models import Event


class Command(BaseCommand):
    help = "Load events from a CSV file with format: event_name, start, end"

    def add_arguments(self, parser):
        parser.add_argument(
            "csv_file", type=str, help="Path to the CSV file containing events"
        )
        parser.add_argument(
            "--skip-header", action="store_true", help="Skip the first row (header row)"
        )
        parser.add_argument(
            "--clear-existing",
            action="store_true",
            help="Clear all existing events before loading new ones",
        )

    def handle(self, *args, **options):
        csv_file_path = options["csv_file"]
        skip_header = options["skip_header"]
        clear_existing = options["clear_existing"]

        try:
            with open(csv_file_path, "r", encoding="utf-8") as csvfile:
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

                    if not event_name:
                        self.stdout.write(
                            self.style.ERROR(f"Row {row_num}: Event name is empty")
                        )
                        error_count += 1
                        continue

                    try:
                        start_timestamp = self.parse_timestamp(start_str)
                        end_timestamp = self.parse_timestamp(end_str)

                        if (
                            start_timestamp
                            and end_timestamp
                            and (start_timestamp >= end_timestamp)
                        ):
                            self.stdout.write(
                                self.style.ERROR(
                                    f"Row {row_num}: Start timestamp must be before end timestamp"
                                )
                            )
                            error_count += 1
                            continue

                        event = Event.objects.create(
                            title=event_name,
                            start_timestamp=start_timestamp,
                            end_timestamp=end_timestamp,
                            event_type=(
                                Event.EVENT_TYPE_CONTINUOUS
                                if end_timestamp
                                else Event.EVENT_TYPE_INSTANT
                            ),
                        )

                        created_count += 1
                        self.stdout.write(
                            self.style.SUCCESS(
                                f"Created event: {event.title} ({start_timestamp} - {end_timestamp})"
                            )
                        )

                    except ValueError as e:
                        self.stdout.write(
                            self.style.ERROR(
                                f"Row {row_num}: Date parsing error - {str(e)}"
                            )
                        )
                        error_count += 1
                        continue
                    except Exception as e:
                        self.stdout.write(
                            self.style.ERROR(
                                f"Row {row_num}: Error creating event - {str(e)}"
                            )
                        )
                        error_count += 1
                        continue

                self.stdout.write(
                    self.style.SUCCESS(
                        f"\nSummary: {created_count} events created, {error_count} errors"
                    )
                )

        except FileNotFoundError:
            raise CommandError(f"CSV file not found: {csv_file_path}")
        except Exception as e:
            raise CommandError(f"Error reading CSV file: {str(e)}")

    def parse_timestamp(self, timestamp_str):
        """
        Parse timestamp string in various formats.
        Supports ISO format, Django's parse_datetime, and common date formats.
        """
        if not timestamp_str:
            return None

        # Try Django's parse_datetime first (handles ISO format)
        parsed = parse_datetime(timestamp_str)
        if parsed:
            return parsed

        # Try common datetime formats
        formats = [
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d %H:%M",
            "%Y-%m-%d",
            "%m/%d/%Y %H:%M:%S",
            "%m/%d/%Y %H:%M",
            "%m/%d/%Y",
            "%d/%m/%Y %H:%M:%S",
            "%d/%m/%Y %H:%M",
            "%d/%m/%Y",
        ]

        for fmt in formats:
            try:
                return datetime.strptime(timestamp_str, fmt)
            except ValueError:
                continue

        raise ValueError(f"Unable to parse timestamp: {timestamp_str}")
