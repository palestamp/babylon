from datetime import datetime
from typing import Any
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from planner.models import Series, Skip, Step, StepPart
from planner.services import editing, scheduler
from planner.services.editing import PlannerError
from planner.services.scheduler import replan

from .helpers import NOW, FrozenClockMixin, at, make_chain, make_work


def therapy() -> Series:
    return Series.objects.create(
        title="Therapy",
        kind=Series.Kind.RECURRING,
        priority=20,
        start=at(12, 8, 17),
        duration_minutes=50,
        rrule="FREQ=WEEKLY;BYDAY=TU",
    )


class NextPartTests(FrozenClockMixin, TestCase):
    def test_it_is_the_first_unfinished_part_of_the_first_open_step_of_each_chain(self) -> None:
        first = make_chain(2, title="One")
        second = make_chain(1, title="Two")
        replan(NOW)
        done = first.steps.get(position=1)
        editing.set_done(done, True, at(12, 7, 18, 30))

        found = scheduler.next_part_pks(scheduler.load())

        self.assertEqual(found[first.pk], first.steps.get(position=2).parts.get().pk)
        self.assertEqual(found[second.pk], second.steps.get().parts.get().pk)
        self.assertEqual(len(found), 2)


class StartAndPostponeTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.chain = make_chain(2)
        replan(NOW)
        self.first, self.second = self.chain.steps.order_by("position")

    def test_start_now_brings_a_future_part_to_now_and_commits_it(self) -> None:
        editing.start_part(self.first.parts.get(), at(12, 7, 9, 10))

        part = self.first.parts.get()
        self.assertEqual((part.start, part.committed), (at(12, 7, 9, 10), True))
        self.assertEqual(Step.objects.get(pk=self.second.pk).start, at(12, 7, 18))  # the tail follows

    def test_start_on_a_part_that_has_started_just_commits_it(self) -> None:
        editing.start_part(self.first.parts.get(), at(12, 7, 18, 20))

        part = self.first.parts.get()
        self.assertEqual((part.start, part.committed), (at(12, 7, 18), True))

    def test_postpone_a_step(self) -> None:
        now = at(12, 7, 9, 15)
        for how, expected in (
            ("hour", at(12, 7, 10, 15)),
            ("tomorrow", at(12, 8)),
            ("week", at(12, 14)),
        ):
            with self.subTest(how):
                editing.postpone_step(self.first, how, now)
                self.assertEqual(Step.objects.get(pk=self.first.pk).pinned_not_before, expected)

    def test_a_postponed_step_is_released_and_placed_after_the_time(self) -> None:
        editing.set_part_committed(self.first.parts.get(), True)

        editing.postpone_step(self.first, "tomorrow", at(12, 7, 9))

        self.assertFalse(self.first.parts.get().committed)
        self.assertEqual(Step.objects.get(pk=self.first.pk).start, at(12, 8, 18))

    def test_postponing_by_nonsense_is_refused(self) -> None:
        with self.assertRaisesMessage(PlannerError, "hour, to tomorrow"):
            editing.postpone_step(self.first, "never", NOW)

    def test_postpone_one_occurrence(self) -> None:
        series = therapy()

        editing.postpone_occurrence(series, at(12, 8, 17), "tomorrow")
        editing.postpone_occurrence(series, at(12, 8, 17), "week")  # from where it is shown: a day later again

        self.assertEqual(Skip.objects.get().moved_to, at(12, 16, 17))  # +1 day, then +7 on top
        with self.assertRaisesMessage(PlannerError, "hour, to tomorrow"):
            editing.postpone_occurrence(series, at(12, 8, 17), "soon")


class PageActionTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_user("u", password="p"))
        self.chain = make_chain(2, title="Reading")
        replan(NOW)
        self.first, self.second = self.chain.steps.order_by("position")

    def post(self, name: str, *args: Any, **data: Any) -> Any:
        return self.client.post(reverse(f"planner:{name}", args=args), data)

    def test_an_action_returns_to_the_page_it_was_made_on(self) -> None:
        part = self.first.parts.get()

        week = self.post("part_commit", part.pk, commit="1", next="/planner/week/?start=2026-12-07")
        agenda = self.post("part_commit", part.pk, commit="0", next="/planner/")

        self.assertEqual(week["Location"], "/planner/week/?start=2026-12-07")
        self.assertEqual(agenda["Location"], "/planner/")

    def test_it_never_returns_anywhere_else(self) -> None:
        part = self.first.parts.get()
        for target in ("https://evil.example/planner/", "//evil.example/planner/", "/library/", "planner/", ""):
            with self.subTest(target):
                response = self.post("part_commit", part.pk, commit="1", next=target)
                self.assertEqual(response["Location"], reverse("planner:series_detail", args=[self.chain.pk]))

    def test_start_and_postpone_views(self) -> None:
        self.post("part_start", self.first.parts.get().pk, next="/planner/")
        self.post("postpone", kind="step", id=self.second.pk, how="tomorrow", next="/planner/")
        bad = self.post("postpone", kind="step", id=self.second.pk, how="never", next="/planner/")

        self.assertTrue(self.first.parts.get().committed)
        self.assertEqual(Step.objects.get(pk=self.second.pk).pinned_not_before, at(12, 8))
        self.assertEqual(bad["Location"], "/planner/")
        garbage = self.post("postpone", kind="occurrence", id=therapy().pk, start="soon", how="hour", next="/planner/")
        self.assertEqual(garbage["Location"], "/planner/")
        moved = self.post(
            "postpone",
            kind="occurrence",
            id=Series.objects.get(title="Therapy").pk,
            start=at(12, 8, 17).isoformat(),
            how="hour",
            next="/planner/",
        )
        self.assertEqual(moved["Location"], "/planner/")
        self.assertEqual(Skip.objects.get().moved_to, at(12, 8, 18))

    def test_the_agenda_has_a_menu_only_where_you_can_act(self) -> None:
        therapy()
        Series.objects.create(
            title="Gym", kind=Series.Kind.SINGLE, priority=30, start=at(12, 8, 7), duration_minutes=60
        )

        page = self.client.get(reverse("planner:agenda"))

        # every movable item has one: both of Reading's parts, Therapy's two occurrences and the single event
        self.assertContains(page, 'class="planner-menu"', count=5)
        self.assertContains(page, "start now")
        self.assertContains(page, "postpone this one")

    def test_a_committed_part_offers_release_not_start(self) -> None:
        editing.set_part_committed(self.first.parts.get(), True)

        page = self.client.get(reverse("planner:agenda"))

        self.assertContains(page, ">unmark manually moved<")
        self.assertNotContains(page, "start now")

    def test_the_today_card_shows_what_is_next_and_the_energy_left(self) -> None:
        Series.objects.filter(pk=self.chain.pk).update(draining=True)
        replan(NOW)

        page = self.client.get(reverse("planner:agenda"))

        self.assertContains(page, "next-up")
        self.assertContains(page, "Reading")
        self.assertContains(page, "2 h of 5 h used today, 3 h left")

    def test_the_today_card_shows_a_part_under_way_with_a_done_button(self) -> None:
        with patch("django.utils.timezone.now", return_value=at(12, 7, 18, 30)):
            page = self.client.get(reverse("planner:agenda"))

        self.assertContains(page, "in progress")
        self.assertContains(page, reverse("planner:part_done", args=[self.first.parts.get().pk]))
        self.assertNotContains(page, "Nothing more planned today")

    def test_a_committed_part_that_is_overdue_stays_in_progress(self) -> None:
        editing.set_part_committed(self.first.parts.get(), True)

        with patch("django.utils.timezone.now", return_value=at(12, 7, 21)):
            page = self.client.get(reverse("planner:agenda"))

        self.assertContains(page, "in progress")

    def test_the_week_opens_a_panel_with_the_same_actions(self) -> None:
        make_work()

        page = self.client.get(reverse("planner:week"))

        self.assertContains(page, "week-detail")
        self.assertContains(page, "<h4>When</h4>")
        self.assertContains(page, "<h4>Length</h4>")
        self.assertContains(page, "open series")
        self.assertContains(page, "start now")  # for the chain's next part
        self.assertContains(page, "postpone this one")  # for Work
        self.assertContains(page, 'name="next" value="/planner/week/"')

    def test_a_menu_is_not_shown_for_something_that_is_over_or_done(self) -> None:
        editing.set_done(self.first, True, at(12, 7, 18, 30))

        page = self.client.get(reverse("planner:agenda"))

        self.assertNotContains(page, reverse("planner:part_done", args=[self.first.parts.get().pk]))
        self.assertTrue(StepPart.objects.filter(step=self.first, done_at__isnull=False).exists())
        self.assertIsInstance(NOW, datetime)


class WhyOnThePagesTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_user("u", password="p"))
        self.chain = make_chain(2, title="Reading", min_gap_minutes=30)
        replan(NOW)

    def test_the_series_page_says_why_each_step_is_where_it_is(self) -> None:
        page = self.client.get(reverse("planner:series_detail", args=[self.chain.pk]))

        self.assertContains(page, "why here: this chain&#x27;s window opens at 18:00")
        self.assertContains(page, "why here: right after step 1 + 30 min break")

    def test_the_agenda_and_week_carry_the_reason(self) -> None:
        agenda = self.client.get(reverse("planner:agenda"))
        week = self.client.get(reverse("planner:week"))

        self.assertContains(agenda, 'title="right after step 1 + 30 min break"')
        self.assertContains(agenda, "why here: this chain&#x27;s window opens at 18:00")  # in the item's menu
        self.assertContains(week, "right after step 1 + 30 min break")
