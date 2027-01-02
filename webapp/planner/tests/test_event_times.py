"""An event with several times: gym on Tue and Thu at 20:00, and on Sat at 17:00."""

from datetime import datetime, timedelta
from typing import Any

from django.contrib.auth import get_user_model
from django.forms import MultiWidget
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from planner.event_page import TimeLine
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
    def setUp(self) -> None:
        super().setUp()
        self.detail, self.edit = (self.url(name, self.gym.pk) for name in ("series_detail", "series_edit"))
        self.second = f"time-{self.saturday.pk}"

    def url(self, name: str, pk: int) -> str:
        return reverse(f"planner:{name}", args=[pk])

    def lines(self, series: Series) -> list[TimeLine]:
        lines: list[TimeLine] = self.client.get(self.url("series_edit", series.pk)).context["times"]
        return lines

    def filled(self, series: Series) -> dict[str, Any]:
        """What Edit event posts when nothing was changed in it."""
        page = self.client.get(self.url("series_edit", series.pk))
        data: dict[str, Any] = {}
        for form in (page.context["form"], *(line.form for line in page.context["times"])):
            for shown in form:
                widget, value = shown.field.widget, shown.value()
                if isinstance(widget, MultiWidget):
                    data |= {
                        f"{shown.html_name}_{n}": each or "" for n, each in enumerate(widget.decompress(value) or [])
                    }
                elif value is not None and value is not False:
                    data[shown.html_name] = value
        return data

    def save(self, series: Series, changes: dict[str, Any] | None = None) -> Any:
        """Save Edit event with these `changes`, by the names of its fields."""
        return self.client.post(self.url("series_edit", series.pk), self.filled(series) | (changes or {}))

    def new(self, number: int, day: str, clock: str, rule: str = "FREQ=WEEKLY") -> dict[str, object]:
        name = f"time-new-{number}"
        return {
            "time-added": name,
            f"{name}-start_0": day,
            f"{name}-start_1": clock,
            f"{name}-duration_minutes": 60,
            f"{name}-rrule": rule,
        }

    def test_every_time_is_a_line_of_edit_event_and_a_link_on_its_page(self) -> None:
        detail, page = self.client.get(self.detail), self.client.get(self.edit)
        self.assertContains(detail, "All events at this time")
        self.assertContains(page, "Add time")
        self.assertContains(page, "Save changes</button>", count=1)
        for line in self.lines(self.gym):
            self.assertContains(detail, f'href="{self.edit}#{line.id}" title="Edit time">{line.said}</a>')
            self.assertContains(page, f'id="{line.id}"')
            self.assertFalse(line.unsaved)
        self.assertContains(self.client.get(reverse("planner:series_list")), "Tue, Thu; Sat")

    def test_saving_without_a_change_changes_nothing(self) -> None:
        editing.skip_occurrence(self.gym, at(12, 8, 20))
        editing.place_occurrence(self.saturday, at(12, 19, 17), at(12, 19, 18), scope="following")
        before, revisions = starts(self.gym), Revision.objects.count()
        self.assertRedirects(self.save(self.gym), self.detail)
        self.assertEqual((starts(self.gym), Revision.objects.count()), (before, revisions))
        self.assertEqual((self.gym.skips.count(), self.saturday.retimes.count()), (1, 1))

    def test_the_event_and_all_its_times_are_saved_as_one_change(self) -> None:
        sunday = self.new(1, "2026-12-13", "10:00")
        answer = self.save(
            self.gym,
            {"title": "Gym with Ann", "time-first-start_1": "19:00", f"{self.second}-duration_minutes": 90, **sunday},
        )
        self.assertRedirects(answer, self.detail)
        self.gym.refresh_from_db()
        self.saturday.refresh_from_db()
        self.assertEqual((self.gym.title, self.gym.start), ("Gym with Ann", at(12, 8, 19)))
        self.assertEqual((self.saturday.duration_minutes, self.gym.times.count()), (90, 2))
        self.assertTrue(self.gym.times.filter(start=at(12, 13, 10), duration_minutes=60).exists())

        self.client.post(reverse("planner:undo"), {"revision": Revision.objects.latest("pk").pk})
        self.gym.refresh_from_db()
        self.assertEqual((self.gym.title, starts(self.gym)), ("Gym", BOTH))

    def test_several_new_times_at_once(self) -> None:
        new = self.new(1, "2026-12-13", "10:00") | self.new(3, "2026-12-14", "11:00")
        self.save(self.gym, new | {"time-added": ["time-new-1", "time-new-3", "elsewhere"]})
        self.assertEqual(self.gym.times.count(), 3)

    def test_a_time_is_deleted_with_the_rest(self) -> None:
        self.save(self.gym, {"title": "Runs", f"{self.second}-delete": "1", f"{self.second}-start_0": ""})
        self.gym.refresh_from_db()
        self.assertEqual((self.gym.title, self.gym.times.count()), ("Runs", 0))
        self.assertNotContains(self.client.get(self.edit), "Delete this time")
        self.assertNotContains(self.client.get(self.detail), "at this time")

    def test_the_next_time_takes_the_place_of_the_first(self) -> None:
        editing.skip_occurrence(self.saturday, at(12, 12, 17))
        editing.place_occurrence(self.saturday, at(12, 19, 17), at(12, 19, 18), scope="following")
        editing.skip_occurrence(self.gym, at(12, 8, 20))

        self.save(self.gym, {"title": "Gym on Saturdays", "time-first-delete": "1"})

        self.gym.refresh_from_db()
        self.assertEqual((self.gym.title, self.gym.start), ("Gym on Saturdays", at(12, 12, 17)))
        self.assertFalse(EventTime.objects.exists())
        self.assertEqual(starts(self.gym, at(12, 27)), [at(12, 19, 18), at(12, 26, 18)])

    def test_an_event_keeps_at_least_one_time(self) -> None:
        both = {"time-first-delete": "1", f"{self.second}-delete": "1"}
        self.assertContains(self.save(self.gym, both), "An event needs at least one time.")
        self.assertEqual(starts(self.gym), BOTH)
        self.save(self.gym, {**both, **self.new(1, "2026-12-13", "10:00")})  # a new one will do
        self.assertEqual(starts(self.gym), [at(12, 13, 10)])

    def test_what_you_changed_of_a_time_is_in_its_own_line(self) -> None:
        editing.skip_occurrence(self.saturday, at(12, 12, 17))
        editing.place_occurrence(self.saturday, at(12, 19, 17), at(12, 19, 18), scope="following")
        editing.skip_occurrence(self.gym, at(12, 10, 20))
        editing.skip_occurrence(self.gym, at(12, 15, 20))

        first, second = self.lines(self.gym)
        self.assertEqual((first.facts, second.facts), (["2 skipped dates"], ["1 changed time", "1 skipped date"]))
        self.assertEqual([when for _, when in first.skips], [at(12, 10, 20), at(12, 15, 20)])
        self.assertContains(self.client.get(self.edit), "replaces previous changes", count=1)

        other = self.gym.skips.get(original_start=at(12, 15, 20)).pk
        self.save(
            self.gym,
            {
                "time-first-restore": [first.skips[0][0], 999],
                f"{self.second}-remove": second.retimes[0][0],
                f"{self.second}-restore": other,
            },
        )
        self.assertEqual([skip.pk for skip in self.gym.skips.all()], [other])  # (of another time: not by this one)
        self.assertEqual((self.saturday.skips.count(), self.saturday.retimes.count()), (1, 0))

    def test_restoring_a_date_and_another_start_go_together(self) -> None:
        for day in (8, 10):
            editing.skip_occurrence(self.gym, at(12, day, 20))
        self.save(
            self.gym,
            {"time-first-start_1": "19:00", "time-first-restore": self.gym.skips.earliest("original_start").pk},
        )
        self.assertEqual([skip.original_start for skip in self.gym.skips.all()], [at(12, 10, 19)])
        self.assertEqual(starts(self.gym, at(12, 16)), [at(12, 8, 19), at(12, 12, 17), at(12, 15, 19)])

    def test_another_start_replaces_what_was_changed_from_a_date_on(self) -> None:
        editing.skip_occurrence(self.gym, at(12, 8, 20))
        editing.place_occurrence(self.gym, at(12, 15, 20), at(12, 15, 21), scope="following")
        self.save(self.gym, {"time-first-start_1": "19:00"})
        self.assertFalse(self.gym.retimes.exists())
        self.assertEqual([skip.original_start for skip in self.gym.skips.all()], [at(12, 8, 19)])

    def test_when_something_is_wrong_nothing_is_saved_and_all_of_it_is_kept(self) -> None:
        overlap = "This overlaps another time of this event on Tuesday at 20:30."
        for what, changes, said, opened in (
            ("a new one runs into the first", self.new(1, "2026-12-08", "20:30"), overlap, ["time-new-1"]),
            (
                "a new one without a rule",
                self.new(1, "2026-12-13", "10:00", rule=""),
                "Enter a recurrence rule or select another repeat option.",
                ["time-new-1"],
            ),
            (
                "the first without a date",
                {"time-first-start_0": "", "time-first-start_1": ""},
                "Enter the event start date.",
                ["time-first"],
            ),
            ("the title", {"title": "", f"{self.second}-start_1": "18:00"}, "Enter a title.", []),
        ):
            with self.subTest(what):
                page = self.save(self.gym, {"title": "Other"} | changes)
                self.assertContains(page, said)
                lines: list[TimeLine] = page.context["times"]
                self.assertEqual([line.id for line in lines if line.wrong or line.new], opened)
                self.assertTrue([line.id for line in lines if line.unsaved])
                self.gym.refresh_from_db()
                self.assertEqual((self.gym.title, starts(self.gym)), ("Gym", BOTH))

    def test_a_time_to_be_deleted_shows_what_it_has_when_something_else_is_wrong(self) -> None:
        page = self.save(self.gym, {"title": "", f"{self.second}-delete": "1", f"{self.second}-start_0": ""})
        line = page.context["times"][1]
        self.assertEqual((line.deleted, line.wrong), (True, False))
        self.assertContains(page, 'value="2026-12-12"')

    def test_a_single_event_has_one_line_and_no_more_times(self) -> None:
        once = Series.objects.create(title="Dentist", kind=Series.Kind.SINGLE, start=at(12, 9, 9), duration_minutes=30)
        page = self.client.get(self.url("series_edit", once.pk))
        self.assertContains(page, "Wed 9 Dec, 09:00–09:30")
        for other in ("Add time", "rrule", "Delete this time"):
            self.assertNotContains(page, other)

        editing.place_occurrence(once, at(12, 9, 9), at(12, 10, 9), 45)
        self.assertEqual(self.lines(once)[0].facts, ["Moved"])
        self.save(once, {"time-first-duration_minutes": 60})
        once.refresh_from_db()
        [shown] = scheduler.occurrences_of(once)
        self.assertEqual((shown.start, shown.minutes), (at(12, 10, 9), 60))  # another length, still moved

        self.save(
            once,
            {"time-first-start_0": "2026-12-11", "time-first-start_1": "10:00", **self.new(1, "2026-12-13", "10:00")},
        )
        once.refresh_from_db()
        self.assertEqual([o.start for o in scheduler.occurrences_of(once)], [at(12, 11, 10)])
        self.assertEqual((self.lines(once)[0].facts, once.times.count()), ([], 0))

    def test_the_times_of_a_synced_event_are_googles(self) -> None:
        synced = make_work(google_event_id="x")
        self.assertEqual(self.lines(synced), [])
        self.save(synced, {"time-first-start_0": "2026-12-20", "draining": "on"})
        before = synced.start
        synced.refresh_from_db()
        self.assertEqual((synced.draining, synced.start), (True, before))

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
        self.assertEqual(
            [item["edit_time"] for item in items], [f"{self.edit}#time-first"] * 2 + [f"{self.edit}#{self.second}"]
        )

        place = {"kind": "time", "id": self.saturday.pk, "start": at(12, 12, 17).isoformat(), "scope": "one"}
        self.client.post(reverse("planner:place"), place | {"when_0": "2026-12-12", "when_1": "18:00"})
        skip = self.saturday.skips.get()
        self.assertEqual(skip.moved_to, at(12, 12, 18))
        self.client.post(self.url("event_time_restore", skip.pk))
        self.client.post(self.url("event_time_skip", self.saturday.pk), {"start": at(12, 12, 17).isoformat()})
        self.assertNotIn(at(12, 12, 17), starts(self.gym))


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
