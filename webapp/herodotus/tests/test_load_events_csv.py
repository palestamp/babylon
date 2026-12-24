"""Loading events from a CSV file: `manage.py load_events_csv`."""

import tempfile
from io import StringIO
from pathlib import Path

from django.core.management import CommandError, call_command
from django.test import TestCase

from herodotus.models import Event


class LoadEventsTests(TestCase):
    def load(self, text: str, *options: str) -> str:
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "events.csv"
            file.write_text(text)
            output = StringIO()
            call_command("load_events_csv", str(file), *options, stdout=output)
            return output.getvalue()

    def test_every_sample_file_loads(self) -> None:
        files = sorted((Path(__file__).parent / "sample_events").glob("*.csv"))
        self.assertTrue(files)
        for file in files:
            with self.subTest(file=file.name):
                output = StringIO()
                call_command("load_events_csv", str(file), "--skip-header", stdout=output)
                self.assertIn(", 0 errors", output.getvalue())

    def test_bad_rows_are_named_and_the_others_loaded(self) -> None:
        Event.objects.create(title="Old", start_timestamp_iso="1900", event_type="instant")
        output = self.load(
            "Punic Wars,-0263-01-01,-0145-01-01,continuous\n"
            "lonely\n"
            ",1914-01-01,1918-01-01,continuous\n"
            "No start,,1918-01-01,continuous\n"
            "Backwards,1918-01-01,1914-01-01,continuous\n"
            "Not a date,long ago,,instant\n"
            "Unknown,1914-01-01,1918-01-01,background\n",
            "--clear-existing",
        )
        self.assertIn("1 events created, 6 errors", output)
        for row in range(2, 8):
            self.assertIn(f"Row {row}:", output)
        self.assertEqual([event.title for event in Event.objects.all()], ["Punic Wars"])

    def test_a_missing_file_is_an_error(self) -> None:
        with self.assertRaisesMessage(CommandError, "CSV file not found"):
            call_command("load_events_csv", "/nowhere/events.csv")
