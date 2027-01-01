from datetime import datetime
from typing import Any

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from planner.models import Step, StepPart
from planner.services import editing, scheduler
from planner.services.scheduler import replan

from .dialogs import dialogs, week_steps
from .helpers import NOW, FrozenClockMixin, at, make_chain, make_work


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


class MoveStepTests(FrozenClockMixin, TestCase):
    def test_a_moved_step_is_unpinned_and_placed_after_the_time(self) -> None:
        step = make_chain(2).steps.get(position=1)
        replan(NOW)
        part = step.parts.get()
        editing.place_part(part, part.start)

        editing.move_step(step, at(12, 8))

        self.assertFalse(step.parts.get().pinned)
        self.assertEqual(Step.objects.get(pk=step.pk).start, at(12, 8, 18))


class PageActionTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
        self.chain = make_chain(2, title="Reading")
        replan(NOW)
        self.first, self.second = self.chain.steps.order_by("position")

    def post(self, name: str, *args: Any, **data: Any) -> Any:
        return self.client.post(reverse(f"planner:{name}", args=args), data)

    def test_an_action_returns_to_the_page_it_was_made_on(self) -> None:
        part = self.first.parts.get()

        week = self.post("part_unpin", part.pk, next="/planner/week/?start=2026-12-07")
        agenda = self.post("part_unpin", part.pk, next="/planner/")

        self.assertEqual(week["Location"], "/planner/week/?start=2026-12-07")
        self.assertEqual(agenda["Location"], "/planner/")

    def test_it_never_returns_anywhere_else(self) -> None:
        part = self.first.parts.get()
        for target in ("https://evil.example/planner/", "//evil.example/planner/", "/accounts/login/", "planner/", ""):
            with self.subTest(target):
                response = self.post("part_unpin", part.pk, next=target)
                self.assertEqual(response["Location"], reverse("planner:series_detail", args=[self.chain.pk]))

    def test_a_pinned_part_offers_unpin(self) -> None:
        part = self.first.parts.get()
        editing.place_part(part, part.start)

        page = self.client.get(reverse("planner:week"))

        (pinned,) = [s["planned"] for s in week_steps(page.content.decode()) if "unpin" in s["planned"]]
        self.assertEqual(pinned["unpin"], reverse("planner:part_unpin", args=[part.pk]))
        self.assertEqual((pinned["label"], pinned["fix"]["offer"]), ("Fixed time", "Change time"))

    def test_the_week_opens_a_panel_with_the_same_actions(self) -> None:
        make_work()

        page = self.client.get(reverse("planner:week"))

        self.assertContains(page, "week-detail")
        self.assertContains(page, "Change hours")
        self.assertContains(page, 'name="end"')  # start and end time
        self.assertContains(page, "Open project")
        self.assertNotContains(page, "start now")  # parts are pinned only by moving them
        self.assertContains(page, 'name="next" value="/planner/"')

    def test_a_menu_is_not_shown_for_something_that_is_over_or_done(self) -> None:
        editing.set_done(self.first, True, at(12, 7, 18, 30))

        page = self.client.get(reverse("planner:week"))

        self.assertNotContains(page, reverse("planner:part_done", args=[self.first.parts.get().pk]))
        self.assertTrue(StepPart.objects.filter(step=self.first, done_at__isnull=False).exists())
        self.assertIsInstance(NOW, datetime)


class WhyOnThePagesTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
        self.chain = make_chain(2, title="Reading")
        replan(NOW)

    def test_the_week_carries_the_reason(self) -> None:
        week = self.client.get(reverse("planner:week"))

        reasons = " | ".join(d.get("why", "") for d in dialogs(week.content.decode()).values())
        self.assertIn("Your 18:00-22:00 schedule begins at 18:00.", reasons)
        self.assertIn("“Step 1” must be completed first.", reasons)

    def test_an_event_under_another_says_what_it_overlaps_and_no_reason(self) -> None:
        make_work(priority=90)
        make_work(title="Dentist", kind="single", rrule="", priority=5, start=at(12, 8, 10), duration_minutes=60)

        shown = dialogs(self.client.get(reverse("planner:week")).content.decode()).values()

        [dentist] = [item for item in shown if item.get("series") == "Dentist"]
        self.assertEqual((dentist.get("overlap"), dentist.get("why")), ("overlaps Work 10:00-11:00", None))

    def test_the_series_page_leaves_the_reasons_to_the_week(self) -> None:
        self.assertNotContains(self.client.get(reverse("planner:series_detail", args=[self.chain.pk])), "why here")
