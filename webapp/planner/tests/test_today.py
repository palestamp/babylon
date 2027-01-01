"""What a phone opens on, and what the grid can't show."""

from datetime import date, datetime, timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from planner.models import Series
from planner.services import editing
from planner.services.scheduler import Occurrence, replan
from planner.services.weekview import agenda, build_week

from .dialogs import week_steps
from .helpers import AMS, NOW, FrozenClockMixin, at, make_chain

MONDAY = date(2026, 12, 7)  # NOW is 07:00 that day


def event(title: str, start: datetime, minutes: int) -> Occurrence:
    series = Series(title=title, kind=Series.Kind.SINGLE, color="#000000")
    return Occurrence(series, start, start + timedelta(minutes=minutes))


class AgendaTests(TestCase):
    def test_what_is_on_and_still_to_come_by_start(self) -> None:
        occurrences = [
            event("Later", at(12, 7, 20), 60),
            event("Over", at(12, 7, 5), 30),
            event("On", at(12, 7, 6, 30), 60),
            event("Tomorrow", at(12, 8, 9), 60),
        ]

        week = build_week(occurrences, MONDAY, NOW, AMS)
        entries = agenda(week.days[0], NOW)

        self.assertEqual([(e.block.name, e.current) for e in entries], [("On", True), ("Later", False)])

    def test_what_is_over_by_six_is_not_on_the_grid_but_is_not_lost(self) -> None:
        occurrences = [event("Early", at(12, 8, 4), 60), event("Night", at(12, 8, 23), 240)]

        week = build_week(occurrences, MONDAY, NOW, AMS)
        tuesday, wednesday = week.days[1], week.days[2]

        self.assertEqual([block.name for block in tuesday.early], ["Early"])
        self.assertEqual([block.name for block in tuesday.blocks], ["Night"])
        self.assertEqual([block.name for block in wednesday.early], ["Night"])  # it runs on into the small hours
        self.assertEqual(wednesday.blocks, [])


class TodayPageTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))

    def page(self, **query: str) -> str:
        return self.client.get(reverse("planner:week"), query).content.decode()

    def test_today_comes_first_unless_a_week_was_asked_for(self) -> None:
        self.assertIn("week-page today-view", self.page())
        self.assertNotIn("week-page today-view", self.page(start="2026-12-07"))
        self.assertNotIn('class="week-today"', self.page(start="2026-12-14"))  # another week has no today

    def test_an_empty_day_says_so(self) -> None:
        self.assertIn("Nothing else scheduled today.", self.page())

    def test_a_pinned_part_that_was_not_ticked_off_stays(self) -> None:
        chain = make_chain(1, title="Reading")
        replan(NOW)
        editing.place_part(chain.steps.get().parts.get(), at(12, 7, 6))  # 06:00-07:00, over by NOW

        self.assertIn('<span class="today-flag">Incomplete</span>', self.page())

    def test_a_part_before_six_has_its_dialog(self) -> None:
        chain = make_chain(1, title="Reading")
        replan(NOW)
        part = chain.steps.get().parts.get()
        editing.place_part(part, at(12, 8, 4))

        page = self.page(start="2026-12-08")

        self.assertIn(f'class="week-early" title="Before 06:00" data-part="{part.pk}"', page)
        self.assertEqual([step["planned"]["fix"]["time"] for step in week_steps(page)], ["04:00"])
