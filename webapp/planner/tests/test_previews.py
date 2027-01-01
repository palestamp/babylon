"""What fixing a block somewhere would run into, said before it is saved."""

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from planner.models import Revision, Series, StepPart
from planner.services import config, editing
from planner.services.scheduler import replan

from .dialogs import week_steps
from .helpers import NOW, FrozenClockMixin, at, make_chain, make_work


class PreviewTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
        config.save({"max_daily_minutes": 120, "rest_minutes_per_hour": 15, "full_block_minutes": 120})
        self.chain = make_chain(2, draining=True, title="Reading")
        replan(NOW)
        self.first, self.second = (step.parts.get() for step in self.chain.steps.order_by("position"))

    def warnings(self, part: StepPart, start: str, minutes: object = 60) -> list[str]:
        url = reverse("planner:part_preview", args=[part.pk])
        found: list[str] = self.client.get(url, {"start": start, "minutes": str(minutes)}).json()["warnings"]
        return found

    def test_a_free_hour_runs_into_nothing(self) -> None:
        make_work()

        self.assertEqual(self.warnings(self.first, "2026-12-08T19:00"), [])

    def test_an_event_under_it_is_named_with_the_time_they_share(self) -> None:
        make_work()

        self.assertEqual(
            self.warnings(self.first, "2026-12-08T17:30"), ["This block will overlap “Work” by 30 minutes."]
        )

    def test_the_days_energy_and_the_rest_around_it(self) -> None:
        Series.objects.create(
            title="Gym", kind="single", start=at(12, 8, 18), duration_minutes=90, draining=True, priority=5
        )

        self.assertEqual(
            self.warnings(self.first, "2026-12-08T19:40"),
            [
                "This will exceed Tuesday's energy budget by 30 minutes.",
                "This leaves 10 minutes of rest after “Gym”. Your settings require 25 minutes.",
            ],
        )
        self.assertEqual(
            self.warnings(self.first, "2026-12-08T17:00")[-1],
            "This leaves no rest before “Gym”. Your settings require 15 minutes.",
        )
        Series.objects.filter(pk=self.chain.pk).update(draining=False)
        self.assertEqual(self.warnings(self.first, "2026-12-08T19:40"), [])  # only draining work is held to these

    def test_what_the_planner_may_still_move_is_no_trouble_but_what_you_fixed_is(self) -> None:
        self.assertEqual(self.warnings(self.first, "2026-12-07T19:00"), [])  # over step 2, which makes room
        editing.place_part(self.second, at(12, 9, 19))

        self.assertIn("This block will overlap “Step 2” by 1 hour.", self.warnings(self.first, "2026-12-09T19:00"))

    def test_finished_work_and_nonsense_say_nothing(self) -> None:
        make_work()
        for start, minutes in (("soon", 60), ("2026-12-08T10:00", "x"), ("2026-12-08T10:00", 9999), ("", 60)):
            with self.subTest(start=start, minutes=minutes):
                self.assertEqual(self.warnings(self.first, start, minutes), [])
        editing.set_part_done(self.first, done=True)

        self.assertEqual(self.warnings(self.first, "2026-12-07T10:00"), [])

    def test_it_saves_nothing_and_the_week_knows_where_to_ask(self) -> None:
        before = list(StepPart.objects.values_list("pk", "start", "pinned"))

        self.warnings(self.first, "2026-12-08T10:00")
        page = self.client.get(reverse("planner:week")).content.decode()

        self.assertEqual(list(StepPart.objects.values_list("pk", "start", "pinned")), before)
        self.assertFalse(Revision.objects.exists())
        asked = [step["planned"]["fix"]["preview"] for step in week_steps(page)]
        self.assertIn(reverse("planner:part_preview", args=[self.first.pk]), asked)
