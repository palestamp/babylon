"""A day's own daily budget: set from the week page, planned with, undone, and forgotten once it is past."""

from datetime import date, time, timedelta

from django.contrib.auth import get_user_model
from django.http import HttpResponseBase
from django.test import TestCase, override_settings
from django.urls import reverse

from planner.models import DayBudget, Series, Step, StepPart
from planner.services import history
from planner.services.editing import PlannerError, set_day_budget
from planner.services.retention import purge

from .helpers import NOW, FrozenClockMixin, at, make_chain

MONDAY = date(2026, 12, 7)


def draining_chain(steps: int, minutes: int) -> list[Step]:
    chain = make_chain(0, draining=True, opens=time(8), closes=time(22), deadline=at(12, 9))
    return [
        Step.objects.create(series=chain, position=n, title=f"Step {n}", duration_minutes=minutes)
        for n in range(1, steps + 1)
    ]


@override_settings(PLANNER_MAX_DAILY_MINUTES=300)
class SetDayBudgetTests(FrozenClockMixin, TestCase):
    def test_a_day_gets_its_own_budget_and_the_plan_follows(self) -> None:
        steps = draining_chain(2, 60)

        set_day_budget(MONDAY, 0)

        self.assertEqual(DayBudget.objects.get().minutes, 0)
        self.assertFalse(StepPart.objects.filter(step__in=steps, start__lt=at(12, 8)).exists())

    def test_the_usual_budget_back_forgets_the_day(self) -> None:
        DayBudget.objects.create(date=MONDAY, minutes=60)

        set_day_budget(MONDAY, None)

        self.assertFalse(DayBudget.objects.exists())

    def test_a_budget_equal_to_the_usual_one_is_the_usual_one(self) -> None:
        DayBudget.objects.create(date=MONDAY, minutes=60)

        set_day_budget(MONDAY, 300)

        self.assertFalse(DayBudget.objects.exists())

    def test_a_changed_budget_replaces_the_old_one(self) -> None:
        set_day_budget(MONDAY, 60)
        set_day_budget(MONDAY, 480)

        self.assertEqual(list(DayBudget.objects.values_list("date", "minutes")), [(MONDAY, 480)])

    def test_impossible_budgets_are_refused(self) -> None:
        for minutes in (-5, 1441):
            with self.subTest(minutes=minutes), self.assertRaises(PlannerError):
                set_day_budget(MONDAY, minutes)
        with self.assertRaises(PlannerError):
            set_day_budget(MONDAY, None)  # it already has the usual one
        self.assertFalse(DayBudget.objects.exists())

    def test_it_can_be_undone(self) -> None:
        before = history.capture()
        set_day_budget(MONDAY, 120)
        history.record_if_changed("changed a day's budget", before)

        history.undo()

        self.assertFalse(DayBudget.objects.exists())

    def test_past_days_are_forgotten_with_the_history(self) -> None:
        DayBudget.objects.create(date=MONDAY - timedelta(days=40), minutes=60)
        kept = DayBudget.objects.create(date=MONDAY - timedelta(days=3), minutes=60)

        self.assertEqual(purge(NOW).days, 1)

        self.assertEqual(list(DayBudget.objects.all()), [kept])


@override_settings(PLANNER_MAX_DAILY_MINUTES=300)
class DayBudgetPageTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))

    def post(self, **data: str) -> HttpResponseBase:
        return self.client.post(
            reverse("planner:day_budget"), {"next": "/planner/?start=2026-12-07", **data}, HTTP_HOST="127.0.0.1"
        )

    def test_the_week_shows_each_days_draining_work_against_its_budget(self) -> None:
        draining_chain(1, 90)
        DayBudget.objects.create(date=MONDAY + timedelta(days=1), minutes=120)
        set_day_budget(MONDAY, 200)  # (and re-plans)

        response = self.client.get(reverse("planner:week"), HTTP_HOST="127.0.0.1")

        days = response.context["week"].days
        self.assertEqual(
            [(d.drained, d.budget, d.own_budget) for d in days[:3]], [(90, 200, True), (0, 120, True), (0, 300, False)]
        )
        self.assertContains(response, ">1 h 30 min / 3 h 20 min<")
        self.assertContains(response, reverse("planner:day_budget"))

    def test_a_day_budget_is_posted_and_can_be_undone(self) -> None:
        response = self.post(date="2026-12-07", minutes="60")

        self.assertRedirects(response, "/planner/?start=2026-12-07", fetch_redirect_response=False)
        self.assertEqual(DayBudget.objects.get().minutes, 60)
        self.assertEqual(self.client.post(reverse("planner:undo"), HTTP_HOST="127.0.0.1").status_code, 302)
        self.assertFalse(DayBudget.objects.exists())

    def test_the_usual_budget_is_posted_back(self) -> None:
        DayBudget.objects.create(date=MONDAY, minutes=60)

        self.post(date="2026-12-07", minutes="60", usual="1")

        self.assertFalse(DayBudget.objects.exists())

    def test_a_day_without_a_limit(self) -> None:
        draining_chain(4, 90)  # six hours

        self.post(date="2026-12-07", unlimited="1")

        self.assertIsNone(DayBudget.objects.get().minutes)
        page = self.client.get(reverse("planner:week"), HTTP_HOST="127.0.0.1")
        monday = page.context["week"].days[0]
        self.assertEqual(
            (monday.budget, monday.own_budget, monday.energy_fill, monday.energy_over), (None, True, None, "")
        )
        self.assertContains(page, " · Unlimited")
        self.assertContains(page, "Monday&#x27;s energy budget changed to Unlimited.")

    def test_a_draining_event_over_the_budget_says_by_how_much(self) -> None:
        for start, minutes in ((10, 300), (12, 240)):  # 10:00-15:00 and 12:00-16:00: six hours on the clock
            Series.objects.create(
                title="Course",
                kind="single",
                start=at(12, 7, start),
                duration_minutes=minutes,
                draining=True,
                priority=1,
            )

        page = self.client.get(reverse("planner:week"), HTTP_HOST="127.0.0.1")

        self.assertContains(page, ">6 h / 5 h<")
        self.assertContains(page, "· 1 h over")

    def test_nonsense_is_a_warning_not_an_error(self) -> None:
        for data in ({"date": "someday", "minutes": "60"}, {"date": "2026-12-07", "minutes": "lots"}):
            with self.subTest(data=data):
                response = self.client.post(
                    reverse("planner:day_budget"), {"next": "/planner/", **data}, HTTP_HOST="127.0.0.1", follow=True
                )
                self.assertEqual(response.status_code, 200)
                self.assertFalse(DayBudget.objects.exists())
                self.assertTrue(list(response.context["messages"]))
