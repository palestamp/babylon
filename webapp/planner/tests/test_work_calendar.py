"""Your work calendar: read as busy times (`services/work_sync.py`) and planned around (`services/work_calendar.py`)."""

from datetime import datetime, time, timedelta, tzinfo
from typing import Any
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from planner.forms import ImportedSeriesForm, SeriesForm
from planner.google.client import GoogleError, Meeting
from planner.models import BusyTime, GoogleSync, Label, Revision, Series, Skip
from planner.rules import golden
from planner.services import config, editing, google_sync, history, work_calendar, work_sync
from planner.services.editing import PlannerError
from planner.services.retention import purge
from planner.services.scheduler import Occurrence, current, replan, stored_problem
from planner.solver import solve
from webapp.harness import McpCase

from .helpers import NOW, PRESET, FrozenClockMixin, at, hours_label, intervals, make_chain, step_starts

WORK = "me@work.example.com"
LONG_AGO = NOW - timedelta(hours=5)
Span = tuple[datetime, datetime]


class FakeWork:
    """A work calendar that only says when its events are. The first of `times` is always the same event, and so on."""

    email = "babylon@project.iam.gserviceaccount.com"

    def __init__(self) -> None:
        self.times: list[Span] = []
        self.failure: GoogleError | None = None
        self.asked: list[Span] = []

    def meetings(self, calendar: str, begin: datetime, end: datetime, tz: tzinfo) -> list[Meeting]:
        self.asked.append((begin, end))
        if self.failure is not None:
            raise self.failure
        return [
            Meeting(f"m{n}", f"m{n}@google.com", start, stop, f"https://www.google.com/calendar/event?eid=m{n}")
            for n, (start, stop) in enumerate(self.times)
            if stop > begin and start < end
        ]


@override_settings(GOOGLE_SERVICE_ACCOUNT_FILE="/keys/google.json", GOOGLE_WORK_CALENDAR_ID=WORK)
class WorkCase(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.google = FakeWork()
        patcher = patch("planner.services.work_sync.client", return_value=self.google)
        patcher.start()
        self.addCleanup(patcher.stop)

    def sync(self, now: datetime = NOW) -> work_sync.WorkResult:
        result = work_sync.sync(now)
        assert result is not None
        return result

    def read(self, text: str, now: datetime = NOW) -> work_sync.WorkResult:
        """The work calendar is busy at these times of December ("7 10:00-11:00"), and is read."""
        self.google.times = intervals(text)
        return self.sync(now)

    def fail_to_read(self, now: datetime = NOW) -> work_sync.WorkResult:
        self.google.failure = GoogleError("Google is down.")
        with self.assertLogs("planner.services.work_sync", "WARNING"):
            return self.sync(now)

    def stored(self) -> list[Span]:
        return list(BusyTime.objects.values_list("start", "end"))

    def shown(self, day: int = 7, now: datetime = NOW) -> list[Occurrence]:
        """The work calendar's blocks that begin on a day of December."""
        plan = current(now)[1]
        return [
            o
            for o in plan.occurrences
            if o.series.kind == Series.Kind.BUSY and at(12, day) <= o.start < at(12, day + 1)
        ]

    def times(self, day: int = 7, now: datetime = NOW) -> list[Span]:
        return [(o.start, o.end) for o in self.shown(day, now)]

    def invite(self, start: datetime, minutes: int = 60, **fields: Any) -> Series:
        values: dict[str, Any] = {"title": "Design review", "kind": Series.Kind.SINGLE, "google_event_id": "review"}
        return Series.objects.create(**{**values, "start": start, "duration_minutes": minutes, **fields})


class SyncTests(WorkCase):
    def test_busy_times_are_stored_in_one_read_only_series(self) -> None:
        result = self.read("7 10:00-11:00, 8 14:00-15:30")

        self.assertEqual((result.ahead, result.changed), (2, True))
        self.assertEqual(self.stored(), intervals("7 10:00-11:00, 8 14:00-15:30"))
        series = Series.objects.get()
        self.assertEqual((series.kind, series.title, series.draining), ("busy", "Work calendar", False))
        self.assertTrue(series.imported)
        record = GoogleSync.objects.get()
        self.assertEqual((record.busy, record.calendar_id, record.synced_at, record.error), (True, WORK, NOW, ""))

    def test_it_reads_whole_days_from_yesterday_to_past_the_horizon(self) -> None:
        self.sync()

        self.assertEqual(self.google.asked, [(at(12, 6), at(12, 9, year=2027))])

    def test_meetings_added_moved_and_removed(self) -> None:
        self.read("7 10:00-11:00, 8 14:00-15:00, 9 9:00-10:00")
        kept = BusyTime.objects.get(start=at(12, 7, 10)).pk

        result = self.read("7 10:00-11:00, 8 15:00-16:00, 10 9:00-10:00")

        self.assertTrue(result.changed)
        self.assertEqual(self.stored(), intervals("7 10:00-11:00, 8 15:00-16:00, 10 9:00-10:00"))
        self.assertEqual(BusyTime.objects.get(start=at(12, 7, 10)).pk, kept)
        self.assertFalse(self.sync().changed)
        self.assertEqual(str(self.sync()), "Work calendar: 3 meetings ahead, nothing changed.")

    def test_meetings_that_overlap_are_kept_apart_and_take_their_time_once(self) -> None:
        self.read("7 9:00-10:00, 7 10:00-11:00, 7 10:00-11:00, 7 10:30-11:30")

        self.assertEqual(self.stored(), intervals("7 9:00-10:00, 7 10:00-11:00, 7 10:00-11:00, 7 10:30-11:30"))
        self.assertEqual(self.times(), intervals("7 9:00-11:30"))

    def test_a_meeting_that_moves_stays_the_same_one(self) -> None:
        self.read("7 10:00-11:00")
        BusyTime.objects.update(title="Planning", location="Room 1")

        self.read("8 14:00-15:00")

        row = BusyTime.objects.get()
        self.assertEqual((row.start, row.title, row.location), (at(12, 8, 14), "Planning", "Room 1"))

    def test_times_from_before_events_were_told_apart_stay_until_a_read_works(self) -> None:
        old = work_calendar.series().busy_times
        old.create(start=at(12, 4, 9), end=at(12, 4, 12))
        old.create(start=at(12, 7, 9), end=at(12, 7, 12))
        self.fail_to_read()
        self.assertEqual(len(self.stored()), 2)
        self.google.failure = None

        self.read("7 9:00-10:00, 7 11:00-12:00")

        self.assertEqual(self.stored(), intervals("4 9:00-12:00, 7 9:00-10:00, 7 11:00-12:00"))

    def test_what_is_over_stays_as_it_was(self) -> None:
        self.read("7 10:00-11:00")
        self.google.times.append((at(12, 7, 20), at(12, 12)))  # leave, from Monday evening on
        self.sync()

        self.sync(at(12, 10, 9))  # reads from Wednesday on, when the leave had long begun

        self.assertEqual(self.stored(), [(at(12, 7, 10), at(12, 7, 11)), (at(12, 7, 20), at(12, 12))])

    def test_a_failure_keeps_everything_and_says_why(self) -> None:
        self.read("7 10:00-11:00")
        later = NOW + timedelta(minutes=5)

        result = self.fail_to_read(later)

        self.assertEqual(str(result), "Work calendar sync failed: Google is down.")
        self.assertEqual(self.stored(), intervals("7 10:00-11:00"))
        record = GoogleSync.objects.get()
        self.assertEqual((record.synced_at, record.tried_at, record.error), (NOW, later, "Google is down."))

        self.google.failure = None
        self.sync(later)
        self.assertEqual(GoogleSync.objects.get().error, "")

    def test_a_slow_read_does_not_undo_a_newer_one(self) -> None:
        self.read("7 10:00-11:00", NOW + timedelta(minutes=1))

        self.read("7 14:00-15:00", NOW)

        self.assertEqual(self.stored(), intervals("7 10:00-11:00"))

    def test_another_calendar_counts_as_not_read_until_it_is(self) -> None:
        self.read("7 10:00-11:00")
        with override_settings(GOOGLE_WORK_CALENDAR_ID="new@work.example.com"):
            self.assertIn("has not been read yet", current(NOW)[1].warning)
            self.fail_to_read()
            self.assertIn("has not been read yet (Google is down)", current(NOW)[1].warning)

    def test_the_two_syncs_fail_apart(self) -> None:
        self.google.times = intervals("7 10:00-11:00")
        down = google_sync.SyncResult(error="Google is down.")
        with (
            override_settings(GOOGLE_CALENDAR_ID="planner@example.com"),
            patch("planner.services.google_sync.sync", return_value=down),
        ):
            results = google_sync.sync_all()

        self.assertEqual([bool(result.error) for result in results], [True, False])
        self.assertEqual(self.stored(), intervals("7 10:00-11:00"))

    def test_a_missing_key_is_a_failure_not_an_empty_calendar(self) -> None:
        with (
            override_settings(GOOGLE_SERVICE_ACCOUNT_FILE=""),
            patch("planner.services.work_sync.client", side_effect=GoogleError("Can't read the service account key")),
            self.assertLogs("planner.services.work_sync", "WARNING"),
        ):
            self.assertIn("Can't read the service account key", self.sync().error)

    def test_turning_it_off_takes_it_away(self) -> None:
        self.read("7 18:00-22:00")
        chain = make_chain(1)
        replan()
        self.assertEqual(step_starts(chain), [at(12, 8, 18)])

        with override_settings(GOOGLE_WORK_CALENDAR_ID=""):
            self.assertIsNone(work_sync.sync(NOW))

        self.assertEqual(step_starts(chain), [at(12, 7, 18)])
        self.assertFalse(Series.objects.filter(kind=Series.Kind.BUSY).exists() or GoogleSync.objects.exists())

    def test_the_invitations_have_a_record_of_their_own(self) -> None:
        self.sync()

        self.assertIsNone(google_sync.state())


class PlanTests(WorkCase):
    def test_chains_use_the_gaps_between_meetings(self) -> None:
        chain = make_chain(3, opens=time(9), closes=time(17))

        self.read("7 9:00-10:00, 7 11:00-12:30, 7 13:30-17:00")

        self.assertEqual(step_starts(chain), [at(12, 7, 10), at(12, 7, 12, 30), at(12, 8, 9)])

    def test_a_whole_day_takes_the_evening_too(self) -> None:
        chain = make_chain(1)
        self.google.times = [(at(12, 7), at(12, 9))]

        self.sync()

        self.assertEqual(step_starts(chain), [at(12, 9, 18)])

    def test_a_meeting_that_is_also_an_invitation_counts_once(self) -> None:
        cases = {
            "the same": (at(12, 7, 10), 60, ""),
            "longer in the work calendar": (at(12, 7, 10), 30, "7 10:30-11:00"),
            "in the middle of a busy time": (at(12, 7, 10, 15), 30, "7 10:00-10:15, 7 10:45-11:00"),
            "longer as an invitation": (at(12, 7, 9, 30), 120, ""),
            "at another time": (at(12, 7, 14), 60, "7 10:00-11:00"),
        }
        self.read("7 10:00-11:00")
        for name, (start, minutes, left) in cases.items():
            with self.subTest(name):
                invitation = self.invite(start, minutes)
                self.assertEqual(self.times(), intervals(left))
                overlaps = [o for o in current(NOW)[1].occurrences if o.overlaps]
                self.assertEqual(overlaps, [])
                invitation.delete()

    def test_an_invitation_that_goes_leaves_the_time_busy(self) -> None:
        self.read("7 10:00-11:00, 14 10:00-11:00")
        weekly = self.invite(at(12, 7, 10), kind=Series.Kind.RECURRING, rrule="FREQ=WEEKLY")
        self.assertEqual((self.times(7), self.times(14)), ([], []))

        Skip.objects.create(series=weekly, original_start=at(12, 7, 10))  # cancelled this once
        Skip.objects.create(series=weekly, original_start=at(12, 14, 10), moved_to=at(12, 14, 15))
        self.assertEqual((self.times(7), self.times(14)), (intervals("7 10:00-11:00"), intervals("14 10:00-11:00")))

        weekly.delete()
        self.assertEqual(self.times(7), intervals("7 10:00-11:00"))

    def test_your_own_events_are_not_taken_for_meetings(self) -> None:
        self.read("7 10:00-11:00")
        lunch = Series.objects.create(title="Gym", kind="single", start=at(12, 7, 10, 30), duration_minutes=60)

        self.assertEqual(self.times(), intervals("7 10:00-11:00"))
        shown = next(o for o in current(NOW)[1].occurrences if o.series == lunch)
        self.assertEqual(shown.why, "overlaps Work calendar 10:30-11:00")

    def test_draining_is_a_choice(self) -> None:
        chain = make_chain(1, opens=time(9), closes=time(17), draining=True)
        self.read("7 9:00-10:00")
        self.assertEqual(step_starts(chain), [at(12, 7, 10)])

        Series.objects.filter(kind=Series.Kind.BUSY).update(draining=True)
        replan()

        self.assertEqual(step_starts(chain), [at(12, 7, 10, 15)])

    def test_the_plan_keeps_the_golden_rules(self) -> None:
        make_chain(4, opens=time(9), closes=time(17), draining=True, deadline=at(12, 10))
        self.invite(at(12, 8, 10, 15), 30)
        self.read("7 9:00-10:00, 7 11:00-12:30, 8 10:00-11:00, 9 13:00-14:00")

        for name, read_at in (("read", NOW), ("overdue", LONG_AGO)):
            GoogleSync.objects.update(synced_at=read_at)
            problem = stored_problem(NOW)
            with self.subTest(name):
                self.assertEqual([str(b) for b in golden.check(problem, solve(problem)).breaches], [])


class UnreadTests(WorkCase):
    """The work calendar can't be read: its time is never taken for free."""

    def setUp(self) -> None:
        super().setUp()
        self.chain = make_chain(1, opens=time(9), closes=time(20))
        self.read("7 10:00-11:00, 7 19:00-19:30")

    def test_within_the_hour_the_plan_goes_by_what_was_read(self) -> None:
        now = NOW + timedelta(minutes=50)
        self.fail_to_read(now)

        warning = current(now)[1].warning

        self.assertEqual(self.times(now=now), intervals("7 10:00-11:00, 7 19:00-19:30"))
        self.assertIn("can't be read (Google is down). The last time it could was Mon 7 Dec 07:00.", warning)
        self.assertIn("from Mon 7 Dec 08:00 on, all your working hours are taken", warning)

    def test_then_the_working_hours_are_taken_around_the_known_meetings(self) -> None:
        now = NOW + timedelta(minutes=61)  # no failure is stored: the background worker stopped

        shown = self.shown(now=now)

        self.assertEqual(
            [(o.start, o.end, o.assumed) for o in shown],
            [
                (at(12, 7, 8), at(12, 7, 10), True),
                (at(12, 7, 10), at(12, 7, 11), False),
                (at(12, 7, 11), at(12, 7, 18), True),
                (at(12, 7, 19), at(12, 7, 19, 30), False),
            ],
        )
        replan(now)
        self.assertEqual(step_starts(self.chain), [at(12, 7, 18)])
        self.assertEqual(self.times(12, now), [])  # a Saturday
        self.assertEqual(len(self.times(23, now)), 1)  # also further ahead: a new meeting can be anywhere
        self.assertIn(
            "No label says when you work, so these are Monday to Friday, 08:00-18:00", current(now)[1].warning
        )

    def test_they_are_those_of_the_label_you_picked(self) -> None:
        now = NOW + timedelta(hours=2)
        label = hours_label(time(12), time(16))
        config.set_work_hours(label)

        self.assertEqual(self.times(now=now)[1:2], intervals("7 12:00-16:00"))
        self.assertNotIn("No label", current(now)[1].warning)

        label.times.all().delete()  # it says nothing any more: the usual hours, not none
        self.assertEqual(self.times(now=now)[0], (at(12, 7, 8), at(12, 7, 10)))

        for name, given in (("over", {"start": at(12, 1, 9)}), ("gone", None)):
            with self.subTest(name):
                if given is None:
                    label.delete()
                else:
                    label.times.create(duration_minutes=60, **given)
                self.assertEqual(self.times(now=now)[0], (at(12, 7, 8), at(12, 7, 10)))

    def test_your_own_events_and_invitations_are_left_as_they_are(self) -> None:
        self.invite(at(12, 7, 14))
        Series.objects.create(title="Lunch", kind="single", start=at(12, 7, 12), duration_minutes=60)
        now = NOW + timedelta(hours=2)

        self.assertEqual([o for o in current(now)[1].occurrences if o.overlaps], [])
        blocked = [(o.start, o.end) for o in self.shown(now=now) if o.assumed]
        self.assertEqual(blocked, intervals("7 8:00-10:00, 7 11:00-12:00, 7 13:00-14:00, 7 15:00-18:00"))

    def test_the_hours_before_the_last_good_read_are_not_blocked(self) -> None:
        self.sync(at(12, 7, 13))
        now = at(12, 8, 9)

        self.assertEqual([(o.start, o.end) for o in self.shown(now=now) if o.assumed], intervals("7 13:00-18:00"))

    def test_a_good_read_gives_the_hours_back(self) -> None:
        GoogleSync.objects.update(synced_at=LONG_AGO)
        replan()
        self.assertEqual(step_starts(self.chain), [at(12, 7, 18)])

        result = self.sync()

        self.assertFalse(result.changed)
        self.assertEqual(step_starts(self.chain), [at(12, 7, 9)])
        self.assertEqual(current(NOW)[1].warning, "")

    def test_a_calendar_that_was_never_read_is_not_free_either(self) -> None:
        Series.objects.filter(kind=Series.Kind.BUSY).delete()
        GoogleSync.objects.all().delete()

        shown = self.shown()

        self.assertEqual([(o.start, o.end) for o in shown], intervals("7 8:00-18:00"))
        self.assertIn("has not been read yet.", current(NOW)[1].warning)
        self.assertEqual(Series.objects.filter(kind=Series.Kind.BUSY).count(), 1)


class DayOffTests(WorkCase):
    """You skip the time of your working hours on a day: nothing of the work calendar counts then."""

    def setUp(self) -> None:
        super().setUp()
        self.label = hours_label(time(9), time(17))
        self.hours = self.label.times.get()
        config.set_work_hours(self.label)
        self.read("7 10:00-11:00, 7 19:00-20:00, 8 10:00-11:00")

    def skip(self, day: int = 7) -> None:
        editing.skip_occurrence(self.hours, at(12, day, 9))

    def test_the_whole_day_is_free_and_only_that_day(self) -> None:
        chain = make_chain(1, opens=time(10), closes=time(17))
        replan()
        self.assertEqual(step_starts(chain), [at(12, 7, 11)])

        self.skip()

        self.assertEqual((self.times(7), self.times(8)), ([], intervals("8 10:00-11:00")))
        self.assertEqual(step_starts(chain), [at(12, 7, 10)])

    def test_what_comes_in_later_does_not_count_either(self) -> None:
        self.skip()

        self.read("7 12:00-13:00, 7 15:00-16:00")

        self.assertEqual(self.times(), [])

    def test_restoring_the_label_brings_the_meetings_back(self) -> None:
        self.skip()

        editing.restore_occurrence(self.hours.skips.get())

        self.assertEqual(self.times(), intervals("7 10:00-11:00, 7 19:00-20:00"))

    def test_leave_over_several_days_loses_only_the_day_off(self) -> None:
        self.google.times = [(at(12, 7), at(12, 10))]
        self.sync()

        self.skip(8)

        busy = [(o.start, o.end) for o in current(NOW)[1].occurrences if o.series.kind == Series.Kind.BUSY]
        self.assertEqual(busy, [(at(12, 7), at(12, 8)), (at(12, 9), at(12, 10))])

    def test_it_stays_free_when_the_calendar_can_not_be_read(self) -> None:
        self.skip()
        now = NOW + timedelta(hours=2)

        self.assertEqual(self.times(7, now), [])
        self.assertEqual([o.assumed for o in self.shown(8, now)], [True, False, True])

    def test_a_day_with_some_of_the_label_left_is_no_day_off(self) -> None:
        self.label.times.create(start=at(12, 1, 18), duration_minutes=60, rrule="FREQ=DAILY")

        self.skip()

        self.assertEqual(self.times(), intervals("7 10:00-11:00, 7 19:00-20:00"))

    def test_moving_the_label_or_skipping_another_is_no_day_off(self) -> None:
        other = hours_label(time(18), time(20)).times.get()
        editing.skip_occurrence(other, at(12, 7, 18))
        editing.place_occurrence(self.hours, at(12, 7, 9), at(12, 7, 11))

        self.assertEqual(self.times(), intervals("7 10:00-11:00, 7 19:00-20:00"))

    def test_the_time_of_a_changed_label_is_known_by_where_it_lay(self) -> None:
        editing.place_occurrence(self.hours, at(12, 8, 9), at(12, 8, 12), scope="following")

        self.skip(8)

        self.assertEqual((len(self.times(7)), self.times(8)), (2, []))

    def test_invitations_stay(self) -> None:
        invitation = self.invite(at(12, 7, 10))

        self.skip()

        self.assertEqual([o.start for o in current(NOW)[1].occurrences if o.series == invitation], [at(12, 7, 10)])
        self.assertEqual(self.times(), [])

    def test_day_header_skips_both_shifts_with_one_undo(self) -> None:
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
        self.label.times.create(start=at(12, 1, 18), duration_minutes=60, rrule="FREQ=DAILY")
        self.client.post(reverse("planner:day_off"), {"date": "2026-12-07"})
        self.assertEqual(self.times(), [])
        self.assertEqual(self.times(8), intervals("8 10:00-11:00"))
        self.client.post(reverse("planner:undo"))
        self.assertEqual(len(self.times()), 2)

    def test_the_week_says_so_on_that_label_only_and_it_can_be_undone(self) -> None:
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
        week = reverse("planner:week")
        self.assertContains(self.client.get(week), "Take day off")

        url = reverse("planner:label_time_skip", args=[self.hours.pk])
        self.client.post(url, {"start": at(12, 7, 9).isoformat()})
        self.assertEqual(self.times(), [])
        self.client.post(reverse("planner:undo"))
        self.assertEqual(len(self.times()), 2)

        config.set_work_hours(None)
        self.assertNotContains(self.client.get(week), "Take day off")


class YoursAndGooglesTests(WorkCase):
    def setUp(self) -> None:
        super().setUp()
        self.read("7 10:00-11:00")
        self.series = Series.objects.get()

    def test_it_can_not_be_changed_moved_or_deleted(self) -> None:
        key = at(12, 7, 10)
        for name, change in {
            "delete": lambda: editing.delete_series(self.series),
            "skip": lambda: editing.skip_occurrence(self.series, key),
            "move": lambda: editing.place_occurrence(self.series, key, at(12, 7, 12)),
        }.items():
            with self.subTest(name), self.assertRaisesMessage(PlannerError, "comes from Google Calendar"):
                change()

    def test_its_priority_draining_and_colour_are_yours(self) -> None:
        form = ImportedSeriesForm({"priority": 4, "draining": "on", "color": PRESET}, instance=self.series)
        self.assertTrue(form.is_valid(), form.errors)

        editing.save_series(form)

        self.series.refresh_from_db()
        self.assertEqual((self.series.priority, self.series.draining), (4, True))

    def test_you_can_not_make_one(self) -> None:
        form = SeriesForm({"title": "Mine", "kind": "busy", "priority": 1, "color": PRESET})

        self.assertIn("kind", form.errors)

    def test_undo_leaves_the_busy_times_and_brings_back_what_is_yours(self) -> None:
        label = hours_label(time(9), time(17))
        config.set_work_hours(label)
        before = history.capture()
        Series.objects.filter(pk=self.series.pk).update(draining=True)
        label.delete()
        config.set_work_hours(None)
        history.record_if_changed("changed things", before)
        self.read("7 14:00-15:00")  # changed at work since

        history.undo()

        self.series.refresh_from_db()
        self.assertFalse(self.series.draining)
        self.assertEqual(self.stored(), intervals("7 14:00-15:00"))
        self.assertEqual(config.work_hours(), Label.objects.get().pk)

    def test_undoing_a_change_from_before_it_was_set_up_keeps_it(self) -> None:
        with override_settings(GOOGLE_WORK_CALENDAR_ID=""):
            work_sync.sync(NOW)
            before = history.capture()
            make_chain(1)
            history.record_if_changed("added a chain", before)
        self.sync()

        history.undo()

        self.assertEqual(self.stored(), intervals("7 10:00-11:00"))

    def test_a_read_is_not_undoable(self) -> None:
        self.assertFalse(Revision.objects.exists())

    def test_the_import_of_invitations_leaves_it_alone(self) -> None:
        listing = MagicMock(items=[], sync_token="t")
        with (
            override_settings(GOOGLE_CALENDAR_ID="planner@example.com"),
            patch("planner.services.google_sync.client", return_value=MagicMock(events=lambda *_, **__: listing)),
        ):
            result = google_sync.sync(NOW)  # a full one, which deletes what it doesn't see

        self.assertEqual((result.error, result.deleted), ("", 0))
        self.assertEqual(self.stored(), intervals("7 10:00-11:00"))

    def test_the_nightly_clean_up_forgets_what_is_long_over(self) -> None:
        self.series.busy_times.create(start=at(10, 1, 9), end=at(10, 1, 10))

        purge(NOW)

        self.assertEqual(self.stored(), intervals("7 10:00-11:00"))


class PageTests(WorkCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
        self.read("7 10:00-11:00")

    def page(self, name: str, *args: object) -> str:
        with patch("planner.services.google_sync.client", return_value=self.google):
            return self.client.get(reverse(f"planner:{name}", args=args)).content.decode()

    def test_the_week_shows_the_meeting_and_no_warning(self) -> None:
        page = self.page("week")

        self.assertIn("Work calendar", page)
        self.assertNotIn("data-move=", page)
        self.assertNotIn("planner-unread", page)

    def test_the_week_and_the_settings_warn_when_it_can_not_be_read(self) -> None:
        self.fail_to_read()
        GoogleSync.objects.update(synced_at=LONG_AGO)

        for name in ("week", "settings"):
            with self.subTest(name):
                page = self.page(name)
                self.assertIn("planner-unread", page)
                self.assertIn("Google is down", page)
                self.assertIn("Mon 7 Dec 02:00", page)
        self.assertIn("Calendar not read", self.page("week"))

    def test_the_settings_say_what_is_read_and_with_which_access(self) -> None:
        page = self.page("settings")

        for said in (WORK, self.google.email, "See only free/busy (hide details)", "1 ahead", "Mon 7 Dec, 07:00"):
            self.assertIn(said, page)
        self.assertIn(reverse("planner:google_sync"), page)

    def test_off_it_says_how_to_turn_it_on(self) -> None:
        with override_settings(GOOGLE_WORK_CALENDAR_ID=""):
            self.assertIn("GOOGLE_WORK_CALENDAR_ID", self.page("settings"))

    def test_picking_your_working_hours_can_be_undone(self) -> None:
        label = hours_label(time(9), time(17))
        everything = Label.objects.create(name="Any time", all_time=True)
        url = reverse("planner:work_hours")

        response = self.client.post(url, {"label": label.pk})

        self.assertRedirects(response, reverse("planner:settings") + "#google", fetch_redirect_response=False)
        self.assertEqual(config.work_hours(), label.pk)
        self.assertIn(f'<option value="{label.pk}" selected>', self.page("settings"))
        self.client.post(url, {"label": everything.pk})  # refused: it is no hours of work
        self.assertEqual(config.work_hours(), label.pk)
        self.client.post(reverse("planner:undo"))
        self.assertIsNone(config.work_hours())
        self.client.post(url, {"label": label.pk})
        self.client.post(url, {"label": ""})
        self.assertIsNone(config.work_hours())

    def test_its_own_pages_open(self) -> None:
        pk = Series.objects.get().pk

        self.assertIn("each meeting is shown in the week", self.page("series_detail", pk))
        self.assertIn('name="draining"', self.page("series_edit", pk))
        self.assertIn("Work calendar", self.page("series_list"))
        self.page("year")


@override_settings(GOOGLE_SERVICE_ACCOUNT_FILE="/keys/google.json", GOOGLE_WORK_CALENDAR_ID=WORK)
class ToolTests(FrozenClockMixin, McpCase):
    def setUp(self) -> None:
        super().setUp()
        work_calendar.series().busy_times.create(start=at(12, 7, 10), end=at(12, 7, 11))
        self.record = GoogleSync.objects.create(busy=True, calendar_id=WORK, synced_at=NOW, tried_at=NOW)

    def test_the_answers_have_the_busy_times_and_a_warning_when_they_are_old(self) -> None:
        lunch = {"title": "Lunch", "kind": "single", "start": "2026-12-08 12:00", "minutes": 60}
        calls: dict[str, dict[str, Any]] = {
            "planner_plan": {},
            "planner_series": {},
            "planner_free_time": {},
            "planner_what_if": {"add": [lunch]},
        }
        for name, arguments in calls.items():
            with self.subTest(name):
                self.assertNotIn("warning:", self.text(name, **arguments))
        self.assertIn("2026-12-07 10:00\t2026-12-07 11:00", self.text("planner_plan"))
        self.assertIn("2026-12-07 07:00\t2026-12-07 10:00", self.text("planner_free_time"))
        self.assertIn("when the work calendar is busy", self.text("planner_series"))

        GoogleSync.objects.update(synced_at=LONG_AGO, error="Google is down.")

        for name, arguments in calls.items():
            with self.subTest(name, old=True):
                self.assertIn("warning: The work calendar can't be read (Google is down)", self.text(name, **arguments))
        self.assertIn("2026-12-07 07:00\t2026-12-07 08:00", self.text("planner_free_time"))

    def test_a_what_if_without_it_is_a_what_if(self) -> None:
        series = Series.objects.get()

        self.assertIn("Nothing was saved.", self.text("planner_what_if", remove=[f"s{series.pk}"]))
        self.assertTrue(Series.objects.filter(pk=series.pk).exists())
