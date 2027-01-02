"""An event with several times: gym on Tue and Thu at 20:00, and on Sat at 17:00."""

from datetime import datetime, timedelta
from typing import Any

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from planner.forms import EventTimeForm, with_defaults
from planner.models import EventTime, Revision, Series
from planner.services import editing, scheduler
from planner.services.editing import PlannerError
from planner.services.overview import event_time_said
from planner.services.retention import purge

from .helpers import NOW, FrozenClockMixin, at, make_chain, make_plan, make_work
from .test_mcp import PlannerToolCase, rows


def make_gym(**fields: Any) -> tuple[Series, EventTime]:
    gym = make_work(
        title="Gym", start=at(12, 8, 20), duration_minutes=120, rrule="FREQ=WEEKLY;BYDAY=TU,TH", draining=True, **fields
    )
    return gym, gym.times.create(start=at(12, 12, 17), duration_minutes=120, rrule="FREQ=WEEKLY")


TWO_WEEKS = at(12, 20)


def starts(series: Series, until: datetime = TWO_WEEKS) -> list[datetime]:
    return [o.start for o in make_plan(NOW).occurrences if o.series.pk == series.pk and o.start < until]


BOTH = [at(12, 8, 20), at(12, 10, 20), at(12, 12, 17), at(12, 15, 20), at(12, 17, 20), at(12, 19, 17)]


class EventTimesCase(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.gym, self.saturday = make_gym()
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))

    def save_time(self, given: EventTime, **values: object) -> EventTime:
        form = with_defaults(EventTimeForm, values, given)
        self.assertTrue(form.is_valid(), form.errors)
        return editing.save_event_time(form)


class PlanTests(EventTimesCase):
    def test_every_time_is_in_the_plan_as_the_same_event(self) -> None:
        self.assertEqual(starts(self.gym), BOTH)
        saturday = next(o for o in make_plan(NOW).occurrences if o.start == at(12, 12, 17))
        self.assertEqual((saturday.timed, saturday.series, saturday.several), (self.saturday, self.gym, True))

    def test_work_is_planned_around_every_time(self) -> None:
        chain = make_chain(1, 120, opens=None, closes=None, not_before=at(12, 12, 16), priority=10)
        scheduler.replan()
        parts = [o for o in make_plan(NOW).occurrences if o.series.pk == chain.pk]
        self.assertTrue(parts)
        self.assertFalse([o for o in parts if o.start < at(12, 12, 19) and o.end > at(12, 12, 17)])

    def test_one_event_alone_has_the_same_times(self) -> None:
        self.assertEqual([o.start for o in scheduler.occurrences_of(self.gym) if o.start < at(12, 20)], BOTH)


class ChangeTests(EventTimesCase):
    def test_moving_one_leaves_the_rest(self) -> None:
        editing.place_occurrence(self.saturday, at(12, 12, 17), at(12, 12, 18))

        self.assertEqual(starts(self.gym), [*BOTH[:2], at(12, 12, 18), *BOTH[3:]])
        self.assertEqual((self.gym.skips.count(), self.saturday.skips.count()), (0, 1))

    def test_following_and_all_concern_only_their_own_time(self) -> None:
        editing.place_occurrence(self.saturday, at(12, 19, 17), at(12, 19, 18), scope="following")
        self.assertEqual(starts(self.gym), [*BOTH[:5], at(12, 19, 18)])

        editing.place_occurrence(self.gym, at(12, 8, 20), at(12, 8, 19), scope="all")
        self.assertEqual(
            starts(self.gym),
            [at(12, 8, 19), at(12, 10, 19), at(12, 12, 17), at(12, 15, 19), at(12, 17, 19), at(12, 19, 18)],
        )

    def test_an_occurrence_belongs_to_one_time_only(self) -> None:
        with self.assertRaises(PlannerError):
            editing.skip_occurrence(self.gym, at(12, 12, 17))
        self.assertEqual(editing.time_at(self.gym, at(12, 12, 17)), self.saturday)
        self.assertEqual(editing.time_at(self.gym, at(12, 10, 20)), self.gym)

    def test_another_start_keeps_the_dates_changed_one_by_one(self) -> None:
        editing.skip_occurrence(self.saturday, at(12, 12, 17))
        editing.place_occurrence(self.saturday, at(12, 19, 17), at(12, 19, 18), scope="following")

        self.save_time(self.saturday, start=at(12, 12, 16))

        self.assertFalse(self.saturday.retimes.exists())
        self.assertEqual([skip.original_start for skip in self.saturday.skips.all()], [at(12, 12, 16)])
        self.assertEqual(starts(self.gym), [*BOTH[:2], *BOTH[3:5], at(12, 19, 16)])

    def test_another_end_keeps_every_change(self) -> None:
        editing.place_occurrence(self.saturday, at(12, 19, 17), at(12, 19, 18), scope="following")
        self.save_time(self.saturday, until=at(12, 27))
        self.assertTrue(self.saturday.retimes.exists())


class OverlapTests(EventTimesCase):
    def test_a_time_that_runs_into_another_is_refused(self) -> None:
        for name, start, minutes in (
            ("inside", at(12, 8, 20, 30), 15),
            ("around", at(12, 8, 19), 240),
            ("the same", at(12, 8, 20), 120),
        ):
            with self.subTest(name), self.assertRaisesMessage(PlannerError, "overlaps another time of this event"):
                self.save_time(EventTime(series=self.gym), start=start, duration_minutes=minutes, rrule="FREQ=WEEKLY")
        self.assertEqual(self.gym.times.count(), 1)

    def test_times_that_touch_are_fine(self) -> None:
        self.save_time(
            EventTime(series=self.gym), start=at(12, 8, 22), duration_minutes=30, rrule="FREQ=WEEKLY;BYDAY=TU"
        )
        self.assertEqual(self.gym.times.count(), 2)

    def test_moving_all_onto_another_time_is_refused_and_one_is_not(self) -> None:
        for scope in ("all", "following"):
            with self.subTest(scope), self.assertRaises(PlannerError):
                editing.place_occurrence(self.saturday, at(12, 19, 17), at(12, 17, 21), scope=scope)
        self.assertEqual(starts(self.gym), BOTH)

        editing.place_occurrence(self.saturday, at(12, 19, 17), at(12, 17, 21))
        self.assertIn(at(12, 17, 21), starts(self.gym))

    def test_restoring_a_date_that_another_time_took_is_refused(self) -> None:
        editing.skip_occurrence(self.saturday, at(12, 12, 17))
        self.save_time(
            EventTime(series=self.gym),
            start=at(12, 12, 18),
            duration_minutes=60,
            rrule="FREQ=WEEKLY",
            until=at(12, 12, 18),
        )
        with self.assertRaises(PlannerError):
            editing.restore_occurrence(self.saturday.skips.get())
        self.assertTrue(self.saturday.skips.exists())


class DeleteTests(EventTimesCase):
    def test_the_next_time_takes_the_place_of_the_first(self) -> None:
        editing.skip_occurrence(self.saturday, at(12, 12, 17))
        editing.place_occurrence(self.saturday, at(12, 19, 17), at(12, 19, 18), scope="following")
        editing.skip_occurrence(self.gym, at(12, 8, 20))

        editing.delete_first_time(self.gym)

        self.gym.refresh_from_db()
        self.assertEqual((self.gym.start, self.gym.rrule), (at(12, 12, 17), "FREQ=WEEKLY"))
        self.assertFalse(EventTime.objects.exists())
        self.assertEqual(starts(self.gym, at(12, 27)), [at(12, 19, 18), at(12, 26, 18)])

    def test_the_only_time_stays(self) -> None:
        editing.delete_event_time(self.saturday)
        self.assertEqual(starts(self.gym), [*BOTH[:2], *BOTH[3:5]])
        with self.assertRaisesMessage(PlannerError, "only time"):
            editing.delete_first_time(self.gym)

    def test_old_times_are_cleaned_up_and_the_event_stays_while_one_goes_on(self) -> None:
        over, kept = make_gym(until=at(9, 1))[0], self.saturday
        EventTime.objects.filter(series=over).update(start=at(8, 1, 9), until=at(9, 1))
        kept.skips.create(original_start=at(9, 5, 17))
        recent = kept.skips.create(original_start=at(12, 5, 17))
        ended = self.gym.times.create(start=at(8, 2, 9), duration_minutes=60, rrule="FREQ=WEEKLY", until=at(9, 1))
        Series.objects.filter(pk=self.gym.pk).update(start=at(8, 4, 20), until=at(9, 1))  # only Saturdays go on

        purged = purge(NOW)

        self.assertEqual((purged.series, purged.event_times, purged.occurrences), (1, 1, 1))
        self.assertFalse(EventTime.objects.filter(pk=ended.pk).exists())
        self.assertEqual((list(Series.objects.all()), list(kept.skips.all())), ([self.gym], [recent]))


class WordsTests(EventTimesCase):
    def test_a_time_in_words(self) -> None:
        self.assertEqual(event_time_said(self.gym), "Tue, Thu, 20:00–22:00")
        self.assertEqual(event_time_said(self.saturday), "Sat, 17:00–19:00")
        self.saturday.until = at(12, 27)
        self.assertEqual(event_time_said(self.saturday), "Sat, 17:00–19:00, until 27 Dec 2026")


class PageTests(EventTimesCase):
    def url(self, name: str, pk: int) -> str:
        return reverse(f"planner:{name}", args=[pk])

    def post_time(self, url: str, day: str, clock: str, rule: str = "FREQ=WEEKLY") -> Any:
        values = {"start_0": day, "start_1": clock, "duration_minutes": 60, "rrule": rule, "until_0": "", "until_1": ""}
        return self.client.post(url, values)

    def test_the_event_lists_its_times_and_plan_joins_them(self) -> None:
        page = self.client.get(self.url("series_detail", self.gym.pk))
        for text in ("Tue, Thu, 20:00–22:00", "Sat, 17:00–19:00", "Add time", "All events at this time"):
            self.assertContains(page, text)
        self.assertContains(self.client.get(self.url("series_edit", self.gym.pk)), "Sat, 17:00–19:00")
        self.assertContains(self.client.get(reverse("planner:series_list")), "Tue, Thu; Sat")

    def test_an_event_with_one_time_offers_no_way_to_delete_it(self) -> None:
        self.saturday.delete()
        page = self.client.get(self.url("series_detail", self.gym.pk))
        self.assertContains(page, "Add time")
        self.assertNotContains(page, self.url("first_time_delete", self.gym.pk))
        self.assertNotContains(page, "at this time")

    def test_add_edit_delete_and_undo(self) -> None:
        detail = self.url("series_detail", self.gym.pk)
        self.assertRedirects(self.post_time(self.url("event_time_new", self.gym.pk), "2026-12-13", "10:00"), detail)
        sunday = self.gym.times.get(start=at(12, 13, 10))

        self.assertRedirects(self.post_time(self.url("event_time_edit", sunday.pk), "2026-12-13", "11:00"), detail)
        sunday.refresh_from_db()
        self.assertEqual(sunday.start, at(12, 13, 11))

        self.client.post(self.url("event_time_delete", self.saturday.pk))
        self.assertEqual(list(self.gym.times.all()), [sunday])
        self.client.post(reverse("planner:undo"), {"revision": Revision.objects.latest("pk").pk})
        self.assertEqual(set(EventTime.objects.values_list("pk", flat=True)), {self.saturday.pk, sunday.pk})

        self.client.post(self.url("first_time_delete", self.gym.pk))
        self.gym.refresh_from_db()
        self.assertEqual(self.gym.start, at(12, 12, 17))

    def test_an_overlap_is_said_on_the_form(self) -> None:
        for name, pk in (("event_time_new", self.gym.pk), ("event_time_edit", self.saturday.pk)):
            with self.subTest(name):
                page = self.post_time(self.url(name, pk), "2026-12-08", "20:30")
                self.assertContains(page, "This overlaps another time of this event on Tuesday at 20:30.")
        self.assertEqual(list(self.gym.times.values_list("start", flat=True)), [at(12, 12, 17)])

        values = {"title": "Gym", "kind": "recurring", "start_0": "2026-12-12", "start_1": "18:00"}
        values |= {"duration_minutes": "60", "rrule": "FREQ=WEEKLY", "color": self.gym.color}
        page = self.client.post(self.url("series_edit", self.gym.pk), values)
        self.assertContains(page, "overlaps another time of this event")
        self.gym.refresh_from_db()
        self.assertEqual(self.gym.start, at(12, 8, 20))

    def test_a_time_always_repeats(self) -> None:
        page = self.post_time(self.url("event_time_new", self.gym.pk), "2026-12-13", "10:00", rule="")
        self.assertContains(page, "Enter a recurrence rule or select another repeat option.")

    def test_only_your_own_repeating_events_have_more_times(self) -> None:
        once = Series.objects.create(title="Dentist", start=at(12, 9, 9), duration_minutes=30)
        synced = make_work(google_event_id="x")
        for series in (once, synced, make_chain(1)):
            with self.subTest(series.title):
                self.assertEqual(self.client.get(self.url("event_time_new", series.pk)).status_code, 404)

    def test_the_week_and_the_event_page_change_the_right_time(self) -> None:
        week = self.client.get(reverse("planner:week"), {"start": "2026-12-07"})
        self.assertContains(week, f'data-kind="time" data-id="{self.saturday.pk}"')
        self.assertContains(week, f'data-kind="occurrence" data-id="{self.gym.pk}"')
        items = [item for item in week.context["dialogs"].values() if item.get("series") == "Gym"]
        self.assertEqual(
            [(item["move"]["kind"], item["move"]["several"], item["skip"]["url"]) for item in items],
            [("occurrence", True, self.url("occurrence_skip", self.gym.pk))] * 2
            + [("time", True, self.url("event_time_skip", self.saturday.pk))],
        )

        place = {"kind": "time", "id": self.saturday.pk, "start": at(12, 12, 17).isoformat(), "scope": "one"}
        self.client.post(reverse("planner:place"), place | {"when_0": "2026-12-12", "when_1": "18:00"})
        skip = self.saturday.skips.get()
        self.assertEqual(skip.moved_to, at(12, 12, 18))
        self.client.post(self.url("event_time_restore", skip.pk))
        self.client.post(self.url("event_time_skip", self.saturday.pk), {"start": at(12, 12, 17).isoformat()})
        page = self.client.get(self.url("series_detail", self.gym.pk))
        self.assertContains(page, self.url("event_time_restore", self.saturday.skips.get().pk))
        self.assertNotIn(at(12, 12, 17), starts(self.gym))

        self.client.post(
            reverse("planner:place"),
            {"kind": "time", "id": self.saturday.pk, "start": at(12, 19, 17).isoformat(), "scope": "following"}
            | {"when_0": "2026-12-19", "when_1": "18:00"},
        )
        retime = self.saturday.retimes.get()
        remove = self.url("event_time_retime_remove", retime.pk)
        self.assertContains(self.client.get(self.url("series_detail", self.gym.pk)), remove)
        self.assertContains(self.client.get(self.url("event_time_edit", self.saturday.pk)), "replaces previous changes")
        self.client.post(remove)
        self.assertFalse(self.saturday.retimes.exists())


class ToolTests(PlannerToolCase):
    def setUp(self) -> None:
        super().setUp()
        self.gym, self.saturday = make_gym()
        scheduler.replan()

    def test_add_list_and_update_a_time(self) -> None:
        said = self.text(
            "planner_add_event_time",
            series=f"s{self.gym.pk}",
            start="2026-12-13 10:00",
            minutes=60,
            rrule="RRULE:FREQ=WEEKLY;BYDAY=SU",
        )
        sunday = self.gym.times.get(rrule="FREQ=WEEKLY;BYDAY=SU")
        self.assertIn(f"Added e{sunday.pk} to s{self.gym.pk} Gym: Sun, 10:00–11:00.", said)
        line = next(row for row in rows(self.text("planner_series")) if "Gym" in row)
        self.assertIn(
            f"; e{self.saturday.pk} FREQ=WEEKLY from 2026-12-12 17:00 for 120 min; e{sunday.pk} ", "".join(line)
        )

        self.text("planner_update_event_time", event_time=f"e{sunday.pk}", minutes=90)
        sunday.refresh_from_db()
        self.assertEqual((sunday.duration_minutes, sunday.start), (90, at(12, 13, 10)))

        text, is_error = self.call(
            "planner_update_event_time", event_time=f"e{sunday.pk}", start="2026-12-08 21:00", rrule="FREQ=WEEKLY"
        )
        self.assertTrue(is_error)
        self.assertIn("This overlaps another time of this event", text)
        text, is_error = self.call(
            "planner_add_event_time", series=f"s{self.chain.pk}", start="2026-12-13", minutes=60, rrule="FREQ=WEEKLY"
        )
        self.assertTrue(is_error)
        self.assertIn("Only repeating events", text)

    def test_an_occurrence_is_moved_and_skipped_by_its_event(self) -> None:
        event = f"s{self.gym.pk}"
        self.text("planner_move_occurrence", series=event, occurrence="2026-12-12 17:00", start="2026-12-12 18:00")
        self.text("planner_skip_occurrence", series=event, occurrence="2026-12-19 17:00")
        self.assertEqual(
            list(self.saturday.skips.order_by("original_start").values_list("moved_to", flat=True)),
            [at(12, 12, 18), None],
        )
        self.assertFalse(self.gym.skips.exists())

    def test_what_if_without_the_event_leaves_out_its_times(self) -> None:
        self.assertIn("Nothing was saved.", self.text("planner_what_if", remove=[f"s{self.gym.pk}"]))


class DaylightTests(EventTimesCase):
    def test_times_keep_their_hour_when_the_clocks_change(self) -> None:
        shown = [o for o in scheduler.occurrences_of(self.gym) if o.timed == self.saturday]
        self.assertEqual({timezone.localtime(o.start).hour for o in shown}, {17})
        self.assertEqual({o.end - o.start for o in shown}, {timedelta(hours=2)})
