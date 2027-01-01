"""The import from Google Calendar (`services/google_sync.py`) against a fake calendar, and what an imported
series lets you do: Google owns it, so only its priority, draining and colour are yours."""

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any
from unittest.mock import patch

from django.test import TestCase, override_settings

from planner.forms import ImportedSeriesForm, SeriesForm
from planner.google.client import GoogleError, Listing, SyncTokenExpired
from planner.models import GoogleSync, Revision, Series, SeriesRetime, Skip
from planner.services import editing, google_sync, history
from planner.services.editing import PlannerError
from planner.services.scheduler import current, replan
from planner.services.weekview import _editable

from .helpers import NOW, PRESET, FrozenClockMixin, at, make_chain, make_work

CALENDAR = "planner@example.com"


def stamp(moment: datetime) -> str:
    return moment.isoformat()


def invitation(event_id: str, when: datetime, minutes: int = 60, **fields: Any) -> dict[str, Any]:
    """An event the planner's account is invited to, as the API lists it."""
    return {
        "id": event_id,
        "iCalUID": f"{event_id}@google.com",
        "status": "confirmed",
        "summary": event_id.title(),
        "htmlLink": f"https://calendar.google.com/event?eid={event_id}",
        "organizer": {"email": "me@example.com"},
        "attendees": [{"email": CALENDAR, "self": True, "responseStatus": "needsAction"}],
        "start": {"dateTime": stamp(when), "timeZone": "Europe/Amsterdam"},
        "end": {"dateTime": stamp(when + timedelta(minutes=minutes)), "timeZone": "Europe/Amsterdam"},
        **fields,
    }


def changed_occurrence(master: dict[str, Any], original: datetime, **fields: Any) -> dict[str, Any]:
    """Google's copy of one occurrence of the recurring `master`."""
    return {
        **invitation(f"{master['id']}_{original:%Y%m%dT%H%M}", original),
        "iCalUID": master["iCalUID"],
        "recurringEventId": master["id"],
        "originalStartTime": {"dateTime": stamp(original), "timeZone": "Europe/Amsterdam"},
        **fields,
    }


class FakeGoogle:
    """A calendar: `put` and `remove` change it like Google would, and record the change for the next
    incremental list."""

    email = "babylon@project.iam.gserviceaccount.com"

    def __init__(self) -> None:
        self.items: dict[str, dict[str, Any]] = {}
        self.changes: list[dict[str, Any]] = []
        self.tokens = 0
        self.calls: list[dict[str, Any]] = []
        self.expired = False
        self.failure: GoogleError | None = None

    def put(self, *items: dict[str, Any]) -> None:
        for item in items:
            self.items[item["id"]] = item
            self.changes.append(item)

    def remove(self, event_id: str) -> None:
        del self.items[event_id]
        self.changes.append({"id": event_id, "status": "cancelled"})

    def _token(self) -> str:
        self.tokens += 1
        return f"token{self.tokens}"

    def events(
        self, calendar: str, *, sync_token: str = "", time_min: datetime | None = None, ical_uid: str = ""
    ) -> Listing:
        self.calls.append({"calendar": calendar, "sync_token": sync_token, "time_min": time_min, "uid": ical_uid})
        if self.failure is not None:
            raise self.failure
        if ical_uid:
            return Listing([item for item in self.items.values() if item.get("iCalUID") == ical_uid])
        if sync_token:
            if self.expired:
                self.expired = False
                raise SyncTokenExpired("Sync token is no longer valid, a full sync is required.")
            changes, self.changes = self.changes, []
            return Listing(changes, self._token())
        self.changes = []
        return Listing(list(self.items.values()), self._token())


@override_settings(GOOGLE_SERVICE_ACCOUNT_FILE="/keys/google.json", GOOGLE_CALENDAR_ID=CALENDAR)
class GoogleCase(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.google = FakeGoogle()
        patcher = patch("planner.services.google_sync.client", return_value=self.google)
        patcher.start()
        self.addCleanup(patcher.stop)

    def sync(self) -> google_sync.SyncResult:
        return google_sync.sync(NOW)

    def imported(self, event_id: str) -> Series:
        return Series.objects.get(google_event_id=event_id)

    def changes_of(self, series: Series) -> list[tuple[datetime, datetime | None, int | None]]:
        return [(s.original_start, s.moved_to, s.duration_minutes) for s in series.skips.order_by("original_start")]


class FullSyncTests(GoogleCase):
    def test_invitations_become_read_only_series_with_their_changed_occurrences(self) -> None:
        standup = invitation("standup", at(12, 7, 10), 15, recurrence=["RRULE:FREQ=DAILY;BYDAY=MO,TU,WE,TH,FR"])
        self.google.put(
            invitation("dentist", at(12, 9, 14), 45),
            standup,
            changed_occurrence(standup, at(12, 8, 10), status="cancelled"),
            changed_occurrence(
                standup, at(12, 9, 10), start={"dateTime": stamp(at(12, 9, 11))}, end={"dateTime": stamp(at(12, 9, 12))}
            ),
        )

        result = self.sync()

        self.assertEqual((result.created, result.updated, result.deleted, result.full), (2, 0, 0, True))
        dentist, daily = self.imported("dentist"), self.imported("standup")
        self.assertEqual(
            (dentist.kind, dentist.title, dentist.start, dentist.duration_minutes),
            (Series.Kind.SINGLE, "Dentist", at(12, 9, 14), 45),
        )
        self.assertEqual(dentist.google_url, "https://calendar.google.com/event?eid=dentist")
        self.assertTrue(dentist.imported)
        self.assertEqual((daily.kind, daily.rrule), (Series.Kind.RECURRING, "FREQ=DAILY;BYDAY=MO,TU,WE,TH,FR"))
        self.assertEqual(self.changes_of(daily), [(at(12, 8, 10), None, None), (at(12, 9, 10), at(12, 9, 11), 60)])
        state = GoogleSync.objects.get()
        self.assertEqual(
            (state.calendar_id, state.sync_token, state.synced_at, state.error), (CALENDAR, "token1", NOW, "")
        )
        self.assertEqual(self.google.calls[0]["time_min"], NOW - google_sync.FULL_SYNC_FROM)

    def test_the_plan_works_around_them(self) -> None:
        chain = make_chain(1, title="Reading")  # evenings 18:00-22:00
        replan(NOW)
        self.google.put(invitation("concert", at(12, 7, 18), 240))

        self.sync()

        step = chain.steps.get()
        assert step.start is not None
        self.assertGreaterEqual(step.start, at(12, 8, 18))  # Monday evening is taken

    def test_what_is_not_an_invitation_is_left_out(self) -> None:
        self.google.put(
            invitation("mine", at(12, 9, 9), organizer={"email": CALENDAR, "self": True}),
            invitation("holiday", at(12, 9, 9), start={"date": "2026-12-09"}, end={"date": "2026-12-10"}),
            invitation("declined", at(12, 9, 9), attendees=[{"self": True, "responseStatus": "declined"}]),
        )

        result = self.sync()

        self.assertFalse(result.changed)
        self.assertFalse(Series.objects.exists())

    def test_the_first_imported_series_gets_a_row_of_its_own_on_top_and_later_ones_join_the_latest(self) -> None:
        make_work(priority=7)
        self.google.put(invitation("one", at(12, 9, 9)))
        self.sync()
        self.assertEqual(self.imported("one").priority, 8)

        Series.objects.filter(google_event_id="one").update(priority=3)
        self.google.put(invitation("two", at(12, 10, 9)))
        self.sync()

        self.assertEqual(self.imported("two").priority, 3)

    def test_without_settings_nothing_is_read(self) -> None:
        with override_settings(GOOGLE_CALENDAR_ID=""):
            result = self.sync()

        self.assertIn("not configured", result.error)
        self.assertEqual(self.google.calls, [])
        self.assertFalse(GoogleSync.objects.exists())


class IncrementalSyncTests(GoogleCase):
    def setUp(self) -> None:
        super().setUp()
        self.weekly = invitation("weekly", at(12, 7, 10), recurrence=["RRULE:FREQ=WEEKLY"])
        self.google.put(invitation("lunch", at(12, 8, 12)), self.weekly)
        self.sync()

    def test_only_what_changed_is_read(self) -> None:
        self.google.put(invitation("lunch", at(12, 8, 13), 90, summary="Long lunch"))

        result = self.sync()

        self.assertEqual((result.created, result.updated, result.deleted, result.full), (0, 1, 0, False))
        lunch = self.imported("lunch")
        self.assertEqual((lunch.title, lunch.start, lunch.duration_minutes), ("Long lunch", at(12, 8, 13), 90))
        self.assertEqual(self.google.calls[-1]["sync_token"], "token1")
        self.assertEqual(GoogleSync.objects.get().sync_token, "token2")

    def test_nothing_changed(self) -> None:
        result = self.sync()

        self.assertFalse(result.changed)
        self.assertEqual(str(result), "Google Calendar: nothing changed.")

    def test_a_removed_guest_or_a_deleted_event_removes_the_series(self) -> None:
        self.google.remove("lunch")

        result = self.sync()

        self.assertEqual(result.deleted, 1)
        self.assertFalse(Series.objects.filter(google_event_id="lunch").exists())

    def test_a_declined_invitation_is_removed(self) -> None:
        self.google.put(invitation("lunch", at(12, 8, 12), attendees=[{"self": True, "responseStatus": "declined"}]))

        self.assertEqual(self.sync().deleted, 1)

    def test_a_changed_occurrence_reads_its_recurring_event_again_whole(self) -> None:
        self.google.put(changed_occurrence(self.weekly, at(12, 14, 10), status="cancelled"))
        self.sync()
        self.google.put(
            changed_occurrence(
                self.weekly,
                at(12, 21, 10),
                start={"dateTime": stamp(at(12, 21, 10))},
                end={"dateTime": stamp(at(12, 21, 10, 30))},
            )
        )

        result = self.sync()

        self.assertEqual(result.updated, 1)
        self.assertEqual(self.google.calls[-1]["uid"], "weekly@google.com")
        self.assertEqual(
            self.changes_of(self.imported("weekly")),
            [(at(12, 14, 10), None, None), (at(12, 21, 10), at(12, 21, 10), 30)],
        )

    def test_an_occurrence_put_back_drops_its_change(self) -> None:
        cancelled = changed_occurrence(self.weekly, at(12, 14, 10), status="cancelled")
        self.google.put(cancelled)
        self.sync()
        self.google.put({**cancelled, "status": "confirmed"})

        self.sync()

        self.assertEqual(self.changes_of(self.imported("weekly")), [])

    def test_a_forgotten_sync_token_reads_everything_and_drops_what_is_gone(self) -> None:
        del self.google.items["lunch"]  # removed without the change being listed
        self.google.expired = True

        result = self.sync()

        self.assertTrue(result.full)
        self.assertEqual(result.deleted, 1)
        self.assertEqual(set(Series.objects.values_list("google_event_id", flat=True)), {"weekly"})

    def test_another_calendar_starts_over(self) -> None:
        with override_settings(GOOGLE_CALENDAR_ID="other@example.com"):
            self.google.items.clear()
            result = self.sync()

        self.assertTrue(result.full)
        self.assertEqual(self.google.calls[-1]["sync_token"], "")
        self.assertEqual(GoogleSync.objects.get().calendar_id, "other@example.com")
        self.assertFalse(Series.objects.exists())

    def test_what_ended_over_a_week_ago_is_not_imported(self) -> None:
        for days in (60, 8):  # or the nightly clean-up and a sync would take turns
            self.google.put(invitation(f"{days} days ago", NOW - timedelta(days=days)))

        self.assertFalse(self.sync().changed)

        old = NOW - timedelta(days=60)
        self.google.put(changed_occurrence(self.weekly, old, status="cancelled"))
        self.sync()
        self.assertEqual(self.changes_of(self.imported("weekly")), [])

    def test_a_failure_is_kept_and_nothing_changes(self) -> None:
        self.google.failure = GoogleError("The calendar isn't shared with babylon@project.")
        self.google.put(invitation("lunch", at(12, 8, 15)))

        result = self.sync()

        self.assertIn("isn't shared", str(result))
        state = GoogleSync.objects.get()
        self.assertEqual((state.error, state.tried_at, state.sync_token), (result.error, NOW, "token1"))
        self.assertEqual(self.imported("lunch").start, at(12, 8, 12))

        self.google.failure = None
        self.sync()
        self.assertEqual((GoogleSync.objects.get().error, self.imported("lunch").start), ("", at(12, 8, 15)))


class ReadOnlyTests(GoogleCase):
    def setUp(self) -> None:
        super().setUp()
        self.google.put(invitation("weekly", at(12, 7, 10), recurrence=["RRULE:FREQ=WEEKLY"]))
        self.sync()
        self.series = self.imported("weekly")
        self.skip = Skip.objects.create(series=self.series, original_start=at(12, 14, 10))

    def test_the_editing_services_refuse_to_change_its_time_or_occurrences(self) -> None:
        key = at(12, 14, 10)
        changes: dict[str, Callable[[], object]] = {
            "delete": lambda: editing.delete_series(self.series),
            "skip": lambda: editing.skip_occurrence(self.series, key),
            "move": lambda: editing.place_occurrence(self.series, key, at(12, 14, 12)),
            "resize": lambda: editing.place_occurrence(self.series, key, minutes=30),
            "place": lambda: editing.place_occurrence(self.series, key, at(12, 14, 12), 60),
            "retime": lambda: editing.place_occurrence(self.series, key, at(12, 14, 12), 60, "all"),
            "retime start": lambda: editing.place_occurrence(self.series, key, at(12, 14, 12), scope="following"),
            "retime length": lambda: editing.place_occurrence(self.series, key, minutes=30, scope="following"),
            "restore": lambda: editing.restore_occurrence(self.skip),
            "remove retime": lambda: editing.remove_retime(
                SeriesRetime(series=self.series, effective_from=key, duration_minutes=60)
            ),
        }
        for name, change in changes.items():
            with self.subTest(name), self.assertRaisesMessage(PlannerError, "comes from Google Calendar"):
                change()
        self.assertTrue(Series.objects.filter(pk=self.series.pk).exists())

    def test_only_priority_draining_and_colour_are_yours(self) -> None:
        form = ImportedSeriesForm({"priority": 42, "draining": "on", "color": PRESET}, instance=self.series)
        self.assertTrue(form.is_valid(), form.errors)

        editing.save_series(form)

        self.series.refresh_from_db()
        self.assertEqual((self.series.priority, self.series.draining, self.series.color), (42, True, PRESET))

    def test_the_full_form_cannot_change_what_google_owns(self) -> None:
        data = {
            "title": "Renamed",
            "kind": "recurring",
            "priority": self.series.priority,
            "color": self.series.color,
            "start_0": "2026-12-07",
            "start_1": "10:00",
            "duration_minutes": 60,
            "rrule": "FREQ=WEEKLY",
            "weekdays": ["0"],
        }
        form = SeriesForm(data, instance=self.series)
        self.assertTrue(form.is_valid(), form.errors)

        with self.assertRaisesMessage(PlannerError, "Only its priority, draining and colour are yours"):
            editing.save_series(form)

    def test_the_week_does_not_let_you_drag_it(self) -> None:
        occurrence = next(o for o in current(NOW)[1].occurrences if o.series.pk == self.series.pk)

        self.assertFalse(_editable(occurrence, NOW, set()))


class UndoTests(GoogleCase):
    def test_undo_puts_back_only_what_is_yours_on_an_imported_series(self) -> None:
        self.google.put(invitation("lunch", at(12, 8, 12)))
        self.sync()
        lunch = self.imported("lunch")
        chain = make_chain(1, title="Reading")
        before = history.capture()
        Series.objects.filter(pk=lunch.pk).update(priority=99)
        chain.delete()
        history.record_if_changed("changed things", before)
        self.google.put(invitation("lunch", at(12, 8, 13), summary="Late lunch"))
        self.sync()  # Google moved it after the change you are about to undo

        history.undo()

        lunch.refresh_from_db()
        self.assertEqual((lunch.title, lunch.start, lunch.priority), ("Late lunch", at(12, 8, 13), 1))
        self.assertTrue(Series.objects.filter(title="Reading").exists())
        self.assertFalse(Revision.objects.exists())

    def test_undo_keeps_googles_changed_occurrences_and_the_series_imported_since(self) -> None:
        weekly = invitation("weekly", at(12, 7, 10), recurrence=["RRULE:FREQ=WEEKLY"])
        self.google.put(weekly)
        self.sync()
        before = history.capture()
        make_chain(1, title="Reading")
        history.record_if_changed("added a chain", before)
        self.google.put(changed_occurrence(weekly, at(12, 14, 10), status="cancelled"), invitation("new", at(12, 9, 9)))
        self.sync()

        history.undo()

        self.assertEqual(self.changes_of(self.imported("weekly")), [(at(12, 14, 10), None, None)])
        self.assertTrue(Series.objects.filter(google_event_id="new").exists())
        self.assertFalse(Series.objects.filter(title="Reading").exists())

    def test_a_sync_is_not_undoable(self) -> None:
        self.google.put(invitation("lunch", at(12, 8, 12)))

        self.sync()

        self.assertFalse(Revision.objects.exists())
