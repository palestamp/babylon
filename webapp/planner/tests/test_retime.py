from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from planner.models import Series, SeriesRetime, Skip
from planner.services import editing, history
from planner.services.editing import PlannerError
from planner.services.overview import retime_rows
from planner.services.scheduler import replan

from .helpers import AMS, NOW, FrozenClockMixin, at, fresh, make_plan, make_work


def starts(series: Series) -> str:
    """The occurrences of the next two weeks as planned: "7@9 9@10/90" is the 7th at 9:00, the 9th at 10:00 for 90
    minutes (60 isn't written)."""
    mine = [o for o in make_plan(NOW).occurrences if o.series.pk == series.pk and o.start < at(12, 22)]
    local = [(o.start.astimezone(AMS), o.minutes) for o in mine]
    return " ".join(f"{start.day}@{start.hour}" + (f"/{minutes}" if minutes != 60 else "") for start, minutes in local)


Change = tuple[str, int, int, int]  # the scope, the day of the occurrence, its new hour and minutes

# what it shows, the day skipped first, the changes, the occurrences then (written as `starts` does)
RETIMES: list[tuple[str, int | None, list[Change], str]] = [
    ("one: only that one", None, [("one", 9, 11, 60)], "7@9 9@11 14@9 16@9 21@9"),
    ("following: not the earlier ones", None, [("following", 14, 10, 90)], "7@9 9@9 14@10/90 16@10/90 21@10/90"),
    ("all: the earlier ones too", None, [("all", 9, 10, 120)], "7@10/120 9@10/120 14@10/120 16@10/120 21@10/120"),
    (
        "a later change replaces an earlier one from its start",
        None,
        [("following", 9, 10, 60), ("following", 16, 12, 60)],
        "7@9 9@10 14@10 16@12 21@12",
    ),
    (
        "putting the time back from a later event ends the change",
        None,
        [("following", 9, 10, 60), ("following", 16, 9, 60)],
        "7@9 9@10 14@10 16@9 21@9",
    ),
    ("what you skipped stays skipped", 16, [("following", 14, 10, 60)], "7@9 9@9 14@10 21@10"),
]


class RetimeTests(FrozenClockMixin, TestCase):
    """Changing the time of a recurring event for this one, this and the following, or all of them."""

    def setUp(self) -> None:
        super().setUp()
        # Mondays and Wednesdays at 09:00 for 60 minutes: 7, 9, 14, 16, 21 December
        self.series = make_work(rrule="FREQ=WEEKLY;BYDAY=MO,WE", duration_minutes=60)
        replan(NOW)

    def test_which_occurrences_change(self) -> None:
        for name, skipped, changes, expected in RETIMES:
            with fresh(self, name):
                series = Series.objects.get(pk=self.series.pk)
                if skipped:
                    editing.skip_occurrence(series, at(12, skipped, 9))
                for scope, day, hour, minutes in changes:
                    editing.place_occurrence(series, at(12, day, 9), at(12, day, hour), minutes, scope)

                self.assertEqual(starts(series), expected)
                # only "following" is stored as a change from an occurrence on
                following = [at(12, day, 9) for scope, day, _, _ in changes if scope == "following"]
                self.assertEqual(
                    list(SeriesRetime.objects.order_by("effective_from").values_list("effective_from", flat=True)),
                    following,
                )

    def test_following_can_move_the_day(self) -> None:
        # Monday 14 December to Tuesday: the series keeps one rule, the later ones move a day
        editing.place_occurrence(self.series, at(12, 14, 9), at(12, 15, 9), 60, "following")

        plan = make_plan(NOW)
        mine = [o.start for o in plan.occurrences if o.series.pk == self.series.pk and o.start < at(12, 23)]
        self.assertEqual(mine, [at(12, 7, 9), at(12, 9, 9), at(12, 15, 9), at(12, 17, 9), at(12, 22, 9)])

    def test_an_earlier_change_absorbs_the_later_ones(self) -> None:
        editing.place_occurrence(self.series, at(12, 16, 9), at(12, 16, 10), 60, "following")
        editing.place_occurrence(self.series, at(12, 9, 9), at(12, 9, 10), 60, "following")

        self.assertEqual(SeriesRetime.objects.get().effective_from, at(12, 9, 9))

    def test_all_on_another_day_moves_the_weekdays_of_the_rule(self) -> None:
        editing.place_occurrence(self.series, at(12, 9, 9), at(12, 10, 9), 60, "all")  # Wednesday to Thursday

        series = Series.objects.get(pk=self.series.pk)
        self.assertEqual(series.rrule, "FREQ=WEEKLY;BYDAY=TU,TH")
        self.assertEqual(series.start, at(12, 8, 9))

    def test_following_on_the_first_event_is_all(self) -> None:
        editing.place_occurrence(self.series, at(12, 7, 9), at(12, 7, 10), 60, "following")

        self.assertFalse(SeriesRetime.objects.exists())
        self.assertEqual(Series.objects.get(pk=self.series.pk).start, at(12, 7, 10))

    def test_all_keeps_a_skipped_event_skipped(self) -> None:
        editing.skip_occurrence(self.series, at(12, 16, 9))
        editing.place_occurrence(self.series, at(12, 14, 9), at(12, 14, 10), 60, "all")

        self.assertEqual(starts(self.series), "7@10 9@10 14@10 21@10")
        self.assertEqual(Skip.objects.get().original_start, at(12, 16, 10))

    def test_a_held_event_stays_where_you_put_it(self) -> None:
        editing.place_occurrence(self.series, at(12, 16, 9), at(12, 17, 15))
        editing.place_occurrence(self.series, at(12, 14, 9), at(12, 14, 10), 60, "all")

        plan = make_plan(NOW)
        held = next(o for o in plan.occurrences if o.series.pk == self.series.pk and o.pinned)
        self.assertEqual(held.start, at(12, 17, 15))
        self.assertEqual(held.moved_from, at(12, 16, 10))

    def test_a_changed_event_can_still_be_moved_and_put_back(self) -> None:
        editing.place_occurrence(self.series, at(12, 9, 9), at(12, 9, 10), 60, "following")
        key = at(12, 14, 9)

        editing.place_occurrence(self.series, key, at(12, 14, 16))
        self.assertTrue(next(o for o in make_plan(NOW).occurrences if o.key == key).pinned)

        editing.place_occurrence(self.series, key, at(12, 14, 10))  # its own (changed) time again
        self.assertFalse(Skip.objects.exists())
        self.assertFalse(next(o for o in make_plan(NOW).occurrences if o.key == key).pinned)

    def test_resizing_one_back_to_the_changed_length_clears_it(self) -> None:
        editing.place_occurrence(self.series, at(12, 9, 9), at(12, 9, 9), 90, "following")
        key = at(12, 14, 9)

        editing.place_occurrence(self.series, key, minutes=30)
        self.assertEqual(Skip.objects.get().duration_minutes, 30)
        editing.place_occurrence(self.series, key, minutes=90)
        self.assertFalse(Skip.objects.exists())

    def test_nothing_changed_is_refused(self) -> None:
        with self.assertRaisesMessage(PlannerError, "Nothing changed"):
            editing.place_occurrence(self.series, at(12, 9, 9), at(12, 9, 9), 60, "all")

    def test_a_scope_that_does_not_exist_is_refused(self) -> None:
        with self.assertRaisesMessage(PlannerError, "this and following events"):
            editing.place_occurrence(self.series, at(12, 9, 9), at(12, 9, 10), 60, "everything")

    def test_a_shift_of_a_week_or_more_is_refused(self) -> None:
        with self.assertRaisesMessage(PlannerError, "less than a week"):
            editing.place_occurrence(self.series, at(12, 9, 9), at(12, 16, 9), 60, "following")

    def test_a_rule_with_fixed_days_of_the_month_is_not_guessed_at(self) -> None:
        monthly = make_work(title="Rent", rrule="FREQ=MONTHLY;BYMONTHDAY=15", start=at(12, 15, 9))
        replan(NOW)

        with self.assertRaisesMessage(PlannerError, "sets specific days"):
            editing.place_occurrence(monthly, at(12, 15, 9), at(12, 16, 9), 60, "all")

    def test_the_time_of_day_keeps_across_daylight_saving(self) -> None:
        # Saturdays; the clocks change on Sunday 28 March 2027, between the second and third one
        series = make_work(
            title="Run", rrule="FREQ=WEEKLY;BYDAY=SA", start=at(3, 20, 9, year=2027), duration_minutes=60
        )
        replan(NOW)

        editing.place_occurrence(series, at(4, 3, 9, year=2027), at(4, 3, 10, year=2027), 60, "following")

        self.assertEqual(SeriesRetime.objects.get(series=series).shift_minutes, 60)
        mine = {o.key: o.start for o in make_plan(NOW).occurrences if o.series.pk == series.pk}
        self.assertEqual(mine[at(3, 27, 9, year=2027)], at(3, 27, 9, year=2027))
        self.assertEqual(mine[at(4, 10, 9, year=2027)], at(4, 10, 10, year=2027))

    def test_removing_a_change_puts_the_later_events_back(self) -> None:
        editing.place_occurrence(self.series, at(12, 9, 9), at(12, 9, 10), 60, "following")

        editing.remove_retime(SeriesRetime.objects.get())

        self.assertEqual(starts(self.series), "7@9 9@9 14@9 16@9 21@9")

    def test_a_single_event_has_nothing_to_follow(self) -> None:
        single = make_work(title="Dentist", kind=Series.Kind.SINGLE, rrule="", start=at(12, 8, 14))
        replan(NOW)

        editing.place_occurrence(single, at(12, 8, 14), at(12, 8, 15), 60, "all")

        self.assertFalse(SeriesRetime.objects.exists())
        self.assertEqual(Skip.objects.get().moved_to, at(12, 8, 15))

    def test_undo_brings_the_change_back_and_forth(self) -> None:
        before = history.capture()
        editing.place_occurrence(self.series, at(12, 14, 9), at(12, 14, 10), 60, "following")
        revision = history.record_if_changed("changed the time", before)
        assert revision is not None

        history.undo(revision.pk)

        self.assertFalse(SeriesRetime.objects.exists())

    def test_a_revision_saved_before_retimes_still_restores(self) -> None:
        import json

        data = list(json.loads(history.capture()).values())  # one list per model, as it was then
        revision = history.Revision.objects.create(label="old", data=json.dumps(data[:5]))
        editing.place_occurrence(self.series, at(12, 14, 9), at(12, 14, 10), 60, "following")

        history.restore(revision)

        self.assertFalse(SeriesRetime.objects.exists())


class RetimeViewTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_superuser("me", "me@example.com", "p"))
        self.series = make_work(rrule="FREQ=WEEKLY;BYDAY=MO,WE", duration_minutes=60)
        replan(NOW)

    def test_the_week_dialog_can_change_the_following_events(self) -> None:
        response = self.client.post(
            reverse("planner:place"),
            {
                "kind": "occurrence",
                "id": self.series.pk,
                "start": at(12, 14, 9).isoformat(),
                "when_0": "2026-12-14",
                "when_1": "10:00",
                "end": "11:00",
                "scope": "following",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(SeriesRetime.objects.get().effective_from, at(12, 14, 9))

    def test_a_drag_can_change_all_events(self) -> None:
        self.client.post(
            reverse("planner:place"),
            {
                "id": self.series.pk,
                "start": at(12, 9, 9).isoformat(),
                "when_0": "2026-12-09",
                "when_1": "10:00",
                "scope": "all",
            },
        )

        self.assertEqual(Series.objects.get(pk=self.series.pk).start, at(12, 7, 10))

    def test_a_resize_can_change_the_following_events(self) -> None:
        self.client.post(
            reverse("planner:place"),
            {
                "kind": "occurrence",
                "id": self.series.pk,
                "start": at(12, 14, 9).isoformat(),
                "minutes": "90",
                "scope": "following",
            },
        )

        self.assertEqual(SeriesRetime.objects.get().duration_minutes, 90)

    def test_an_unknown_scope_changes_nothing(self) -> None:
        self.client.post(
            reverse("planner:place"),
            {
                "id": self.series.pk,
                "start": at(12, 9, 9).isoformat(),
                "when_0": "2026-12-09",
                "when_1": "10:00",
                "scope": "nonsense",
            },
        )

        self.assertFalse(Skip.objects.exists())
        self.assertEqual(Series.objects.get(pk=self.series.pk).start, at(12, 7, 9))

    def test_the_change_that_holds_today_is_marked(self) -> None:
        changes = [
            SeriesRetime(series=self.series, effective_from=at(12, day, 9), duration_minutes=60) for day in (16, 9)
        ]
        for today, until, holds in (
            (8, None, [False, False]),
            (9, None, [True, False]),
            (15, None, [True, False]),
            (16, None, [False, True]),
            (18, at(12, 18, 9), [False, True]),
            (19, at(12, 18, 9), [False, False]),
        ):
            with self.subTest(today=today, until=until):
                rows = retime_rows(changes, until, at(12, today).date())
                self.assertEqual([current for _, _, current in rows], holds)

    def test_a_change_can_be_removed_from_the_series_page(self) -> None:
        editing.place_occurrence(self.series, at(12, 9, 9), at(12, 9, 10), 60, "following")
        page = self.client.get(reverse("planner:series_detail", args=(self.series.pk,)))
        self.assertContains(page, "Changed times")

        self.client.post(reverse("planner:retime_remove", args=(SeriesRetime.objects.get().pk,)))

        self.assertFalse(SeriesRetime.objects.exists())
