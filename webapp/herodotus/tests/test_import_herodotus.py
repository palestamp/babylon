"""Moving the data of the separate Herodotus app over: `manage.py import_herodotus`."""

import sqlite3
import tempfile
from contextlib import closing
from io import StringIO
from pathlib import Path

from django.core.management import CommandError, call_command
from django.test import TestCase

from herodotus.models import Canvas, CanvasSavedSearch, Event, EventCanvasOption, SavedSearch

# The old app's tables, with ids that have gaps, a year before 1 and text to quote
OLD_DATABASE = """
CREATE TABLE herodotus_canvas (id integer PRIMARY KEY, name varchar(200), created_at datetime, updated_at datetime);
CREATE TABLE herodotus_event (id integer PRIMARY KEY, title varchar(200), description text, created_at datetime,
    updated_at datetime, start_timestamp_iso text, end_timestamp_iso text, event_type varchar(20),
    start_timestamp bigint, end_timestamp bigint);
CREATE TABLE herodotus_savedsearch (id integer PRIMARY KEY, name varchar(200), query text, created_at datetime,
    updated_at datetime);
CREATE TABLE herodotus_canvassavedsearch (id integer PRIMARY KEY, "order" integer, canvas_id bigint,
    saved_search_id bigint);
CREATE TABLE herodotus_eventcanvasoption (id integer PRIMARY KEY, rendering_type varchar(20), canvas_id bigint,
    event_id bigint);
INSERT INTO herodotus_canvas VALUES (3, 'Antiquity', '2025-08-01 10:00:00', '2025-09-02 11:30:00.123456');
INSERT INTO herodotus_event VALUES
    (7, 'The "Punic" Wars', 'Rome''s', '2025-08-01 10:00:00', '2025-08-02 10:00:00', '-0263-01-01T00:00:00',
     '-0145-01-01T00:00:00', 'continuous', -138000000, -76000000),
    (9, 'Ides of March', '', '2025-08-01 10:00:00', '2025-08-02 10:00:00', '-0043-03-15T00:00:00', '', 'instant',
     -22000000, NULL);
INSERT INTO herodotus_savedsearch VALUES (5, 'Wars', '"title:\\"war\\""', '2025-08-01 10:00:00', '2025-08-01 10:00:00');
INSERT INTO herodotus_canvassavedsearch VALUES (2, 1, 3, 5);
INSERT INTO herodotus_eventcanvasoption VALUES (4, 'marker', 3, 9);
"""


class ImportTests(TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.database = Path(folder.name) / "old #1.sqlite3"  # `#` and the space must survive in the URI
        self.change(OLD_DATABASE)

    def change(self, sql: str) -> None:
        with closing(sqlite3.connect(self.database)) as old:
            old.executescript(sql)

    def run_import(self, *options: str) -> str:
        output = StringIO()
        call_command("import_herodotus", str(self.database), *options, stdout=output)
        return output.getvalue()

    def test_everything_is_copied_as_it_is(self) -> None:
        before = self.database.read_bytes()
        self.assertEqual([int(line.split()[0]) for line in self.run_import().splitlines()], [1, 2, 1, 1, 1])

        war = Event.objects.get(pk=7)
        self.assertEqual((war.title, war.description, war.start_timestamp), ('The "Punic" Wars', "Rome's", -138000000))
        self.assertIsNone(Event.objects.get(pk=9).end_timestamp)
        canvas = Canvas.objects.get(pk=3)
        self.assertEqual(
            canvas.updated_at.isoformat(), "2025-09-02T11:30:00.123456+00:00"
        )  # not the time of the import
        self.assertEqual([search.query for search in canvas.get_saved_searches_ordered()], ['title:"war"'])
        option = EventCanvasOption.objects.get(pk=4)
        self.assertEqual((option.canvas_id, option.event_id, option.rendering_type), (3, 9, "marker"))
        self.assertEqual(self.database.read_bytes(), before)
        self.assertGreater(Event.objects.create(title="New", start_timestamp_iso="1914", event_type="instant").pk, 9)

    def test_it_replaces_what_is_there_only_when_told_to(self) -> None:
        Canvas.objects.create(name="Default Canvas")  # opening the page makes one
        with self.assertRaisesMessage(CommandError, "already holds data here (1 canvas)"):
            self.run_import()
        self.assertFalse(Event.objects.exists())

        self.run_import("--replace")
        self.run_import("--replace")
        self.assertEqual([canvas.name for canvas in Canvas.objects.all()], ["Antiquity"])
        self.assertEqual((Event.objects.count(), CanvasSavedSearch.objects.count()), (2, 1))

    def test_a_database_it_cannot_copy_whole_changes_nothing(self) -> None:
        kept = SavedSearch.objects.create(name="Kept", query="kept")
        for sql, message in (
            ("UPDATE herodotus_event SET event_type = 'background' WHERE id = 7", "unknown event types ['background']"),
            ("DROP TABLE herodotus_savedsearch", "not a Herodotus database"),
        ):
            with self.subTest(message=message), self.assertRaisesMessage(CommandError, message):
                self.change(sql)
                self.run_import("--replace")
        self.assertEqual(list(SavedSearch.objects.all()), [kept])

        self.database.unlink()
        with self.assertRaisesMessage(CommandError, "no such file"):
            self.run_import()
        self.assertFalse(self.database.exists())
