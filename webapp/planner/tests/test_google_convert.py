"""What the planner makes of a Google Calendar event (`planner/google/convert.py`): pure, no database."""

import ast
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from django.test import SimpleTestCase

from planner.google import convert
from planner.google.convert import BUSY, Change, Imported, ended_before

from .helpers import AMS, at

CONVERT = Path(convert.__file__)


def utc(month: int, day: int, hour: int, minute: int = 0, second: int = 0) -> datetime:
    return datetime(2026, month, day, hour, minute, second, tzinfo=UTC)


def event(**fields: Any) -> dict[str, Any]:
    """An invitation as the API returns it: Monday 14 December 2026, 10:00-11:00 in Amsterdam."""
    values: dict[str, Any] = {
        "id": "abc123",
        "iCalUID": "abc123@google.com",
        "status": "confirmed",
        "htmlLink": "https://www.google.com/calendar/event?eid=abc",
        "summary": "Dentist",
        "description": "Bring the card",
        "organizer": {"email": "me@example.com"},
        "attendees": [
            {"email": "me@example.com", "organizer": True, "responseStatus": "accepted"},
            {"email": "planner@example.com", "self": True, "responseStatus": "needsAction"},
        ],
        "start": {"dateTime": "2026-12-14T10:00:00+01:00", "timeZone": "Europe/Amsterdam"},
        "end": {"dateTime": "2026-12-14T11:00:00+01:00", "timeZone": "Europe/Amsterdam"},
        "eventType": "default",
    }
    return {**values, **fields}


def weekly(*lines: str, **fields: Any) -> dict[str, Any]:
    return event(summary="Standup", recurrence=["RRULE:FREQ=WEEKLY;BYDAY=MO", *lines], **fields)


def occurrence(original: str, start: str | None = None, end: str | None = None, **fields: Any) -> dict[str, Any]:
    """Google's copy of one occurrence of `weekly()` (an "exception"), first planned at `original` (local)."""
    begin = start or original
    finish = end or (datetime.fromisoformat(begin) + timedelta(hours=1)).isoformat()
    return event(
        id=f"abc123_{original}",
        recurringEventId="abc123",
        originalStartTime={"dateTime": f"{original}+01:00", "timeZone": "Europe/Amsterdam"},
        start={"dateTime": f"{begin}+01:00"},
        end={"dateTime": f"{finish}+01:00"},
        **fields,
    )


class ConvertIsPureTests(SimpleTestCase):
    def test_it_imports_neither_django_nor_the_models(self) -> None:
        names: list[str] = []
        for node in ast.walk(ast.parse(CONVERT.read_text())):
            if isinstance(node, ast.Import):
                names += [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names.append(("." * node.level) + (node.module or ""))
        self.assertEqual([n for n in names if n.startswith(("django", "..")) or "models" in n], [])


class SingleEventTests(SimpleTestCase):
    def test_a_timed_invitation_becomes_a_single_event(self) -> None:
        imported = convert.convert(event(), tz=AMS)

        self.assertEqual(
            imported,
            Imported(
                google_id="abc123",
                title="Dentist",
                description="Bring the card",
                url="https://www.google.com/calendar/event?eid=abc",
                start=utc(12, 14, 9),
                minutes=60,
            ),
        )
        assert imported is not None
        self.assertFalse(imported.recurring)

    def test_what_is_not_imported(self) -> None:
        cases = {
            "all day": event(start={"date": "2026-12-14"}, end={"date": "2026-12-15"}),
            "organized by the planner's account": event(organizer={"email": "planner@example.com", "self": True}),
            "declined": event(attendees=[{"email": "planner@example.com", "self": True, "responseStatus": "declined"}]),
            "cancelled": event(status="cancelled"),
            "out of office": event(eventType="outOfOffice"),
            "no length": event(end={"dateTime": "2026-12-14T10:00:00+01:00"}),
        }
        for name, item in cases.items():
            with self.subTest(name):
                self.assertIsNone(convert.convert(item, tz=AMS))

    def test_tentative_and_accepted_invitations_are_imported(self) -> None:
        for status in ("tentative", "accepted", "needsAction"):
            with self.subTest(status):
                attendees = [{"email": "planner@example.com", "self": True, "responseStatus": status}]
                self.assertIsNotNone(convert.convert(event(attendees=attendees), tz=AMS))

    def test_an_event_whose_details_are_hidden_is_busy(self) -> None:
        item = event(visibility="private")
        del item["summary"], item["description"]

        imported = convert.convert(item, tz=AMS)

        assert imported is not None
        self.assertEqual((imported.title, imported.description), (BUSY, ""))

    def test_an_event_in_another_time_zone_keeps_its_moment(self) -> None:
        item = event(
            start={"dateTime": "2026-12-14T09:00:00-05:00", "timeZone": "America/New_York"},
            end={"dateTime": "2026-12-14T09:30:00-05:00", "timeZone": "America/New_York"},
        )

        imported = convert.convert(item, tz=AMS)

        assert imported is not None
        self.assertEqual((imported.start, imported.minutes), (utc(12, 14, 14), 30))


class RecurringEventTests(SimpleTestCase):
    def test_the_rule_is_kept_without_its_end(self) -> None:
        imported = convert.convert(weekly(), tz=AMS)

        assert imported is not None
        self.assertEqual((imported.rrule, imported.until, imported.changes), ("FREQ=WEEKLY;BYDAY=MO", None, ()))
        self.assertTrue(imported.recurring)

    def test_until_in_utc_becomes_the_last_start(self) -> None:
        item = event(recurrence=["RRULE:FREQ=WEEKLY;BYDAY=MO;UNTIL=20261228T085959Z"])

        imported = convert.convert(item, tz=AMS)

        assert imported is not None
        self.assertEqual((imported.rrule, imported.until), ("FREQ=WEEKLY;BYDAY=MO", utc(12, 28, 8, 59, 59)))

    def test_until_as_a_date_lets_occurrences_start_until_that_day_ends(self) -> None:
        imported = convert.convert(event(recurrence=["RRULE:FREQ=WEEKLY;UNTIL=20261228"]), tz=AMS)

        assert imported is not None
        self.assertEqual(imported.until, utc(12, 28, 22, 59, 59))

    def test_a_count_becomes_the_start_of_the_last_occurrence(self) -> None:
        imported = convert.convert(event(recurrence=["RRULE:FREQ=WEEKLY;COUNT=3"]), tz=AMS)

        assert imported is not None
        self.assertEqual((imported.rrule, imported.until), ("FREQ=WEEKLY", at(12, 28, 10).astimezone(UTC)))

    def test_excluded_dates_are_cancelled_occurrences(self) -> None:
        item = weekly("EXDATE;TZID=Europe/Amsterdam:20261221T100000,20261228T100000", "EXDATE:20270104T090000Z")

        imported = convert.convert(item, tz=AMS)

        assert imported is not None
        self.assertEqual(
            imported.changes,
            (Change(utc(12, 21, 9)), Change(utc(12, 28, 9)), Change(datetime(2027, 1, 4, 9, tzinfo=UTC))),
        )

    def test_changed_occurrences(self) -> None:
        exceptions = [
            occurrence("2026-12-21T10:00:00", start="2026-12-21T14:00:00"),  # moved
            occurrence("2026-12-28T10:00:00", end="2026-12-28T11:30:00"),  # longer
            occurrence("2027-01-04T10:00:00", status="cancelled"),
            occurrence("2027-01-11T10:00:00", summary="Standup (retro)"),  # only its text changed
            occurrence(
                "2027-01-18T10:00:00",
                attendees=[{"email": "planner@example.com", "self": True, "responseStatus": "declined"}],
            ),
        ]

        imported = convert.convert(weekly(), exceptions, tz=AMS)

        assert imported is not None
        self.assertEqual(
            imported.changes,
            (
                Change(utc(12, 21, 9), moved_to=utc(12, 21, 13)),
                Change(utc(12, 28, 9), moved_to=utc(12, 28, 9), minutes=90),
                Change(datetime(2027, 1, 4, 9, tzinfo=UTC)),
                Change(datetime(2027, 1, 18, 9, tzinfo=UTC)),
            ),
        )

    def test_an_excluded_date_that_cannot_be_read_is_ignored(self) -> None:
        imported = convert.convert(weekly("EXDATE:2026-12-21", "EXDATE:20261228T090000Z"), tz=AMS)

        assert imported is not None
        self.assertEqual(imported.changes, (Change(utc(12, 28, 9)),))

    def test_a_changed_occurrence_wins_over_the_excluded_date(self) -> None:
        item = weekly("EXDATE;TZID=Europe/Amsterdam:20261221T100000")

        imported = convert.convert(item, [occurrence("2026-12-21T10:00:00", start="2026-12-21T12:00:00")], tz=AMS)

        assert imported is not None
        self.assertEqual(imported.changes, (Change(utc(12, 21, 9), moved_to=utc(12, 21, 11)),))

    def test_a_rule_the_planner_cannot_read_is_not_imported(self) -> None:
        self.assertIsNone(convert.convert(event(recurrence=["RRULE:FREQ=SOMETIMES"]), tz=AMS))

    def test_only_the_first_rule_is_kept_and_extra_dates_are_ignored(self) -> None:
        item = weekly("RRULE:FREQ=DAILY", "RDATE;TZID=Europe/Amsterdam:20261216T100000")

        imported = convert.convert(item, tz=AMS)

        assert imported is not None
        self.assertEqual((imported.rrule, imported.changes), ("FREQ=WEEKLY;BYDAY=MO", ()))


class EndedTests(SimpleTestCase):
    def test_a_single_event_has_ended_after_its_end(self) -> None:
        imported = convert.convert(event(), tz=AMS)
        assert imported is not None

        self.assertFalse(ended_before(imported, utc(12, 14, 10)))
        self.assertTrue(ended_before(imported, utc(12, 14, 10, 1)))

    def test_a_recurring_event_ends_with_its_last_occurrence(self) -> None:
        unbound = convert.convert(weekly(), tz=AMS)
        bound = convert.convert(event(recurrence=["RRULE:FREQ=WEEKLY;COUNT=2"]), tz=AMS)
        assert unbound is not None and bound is not None

        self.assertFalse(ended_before(unbound, datetime(2030, 1, 1, tzinfo=UTC)))
        self.assertFalse(ended_before(bound, utc(12, 21, 9, 30)))
        self.assertTrue(ended_before(bound, utc(12, 21, 10, 1)))
