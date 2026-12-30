from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from training.models import Meal, MealEstimate
from training.services.meals import STUCK_AFTER, day_start, stuck, used_today

from .factories import lifter

AMSTERDAM = ZoneInfo("Europe/Amsterdam")


@override_settings(TIME_ZONE="Europe/Amsterdam")
class SpendingAdminTests(TestCase):
    def setUp(self) -> None:
        self.me = lifter()
        self.client.force_login(User.objects.create_superuser("owner"))
        self.url = reverse("admin:training_mealestimate_changelist")

    def attempt(self, when: datetime | None = None, cost: str | None = None, **fields: Any) -> MealEstimate:
        return MealEstimate.objects.create(
            requested_at=when or timezone.now(), cost=Decimal(cost) if cost else None, **{"user": self.me, **fields}
        )

    def meal(self, **fields: Any) -> Meal:
        return Meal.objects.create(user=self.me, event=uuid4(), note="secret snack", **fields)

    def test_the_totals_follow_the_filter_over_all_its_pages(self) -> None:
        other = User.objects.create_user("other")
        for _ in range(60):
            self.attempt(cost="0.01")
        self.attempt(user=other, cost="1")

        page = self.client.get(self.url, {"user__id__exact": self.me.pk, "p": 2})

        self.assertEqual(page.context["total"], "$0.6000 known, 60 estimates")
        self.assertEqual([row["estimates"] for row in page.context["by_day"]], [60])

    def test_an_unknown_cost_is_not_zero_and_deleted_meals_are_told_apart(self) -> None:
        self.attempt(meal=self.meal())
        self.attempt()

        page = self.client.get(self.url)

        self.assertEqual(page.context["total"], "– known, 2 estimates, 2 without a cost")
        row = page.context["by_day"][0]
        self.assertEqual((row["spent"], row["meals"], row["unlinked"], row["unknown"]), ("–", 1, 1, 2))

    def test_old_days_show_only_when_picked(self) -> None:
        self.attempt(timezone.now() - timedelta(days=45), cost="1")

        self.assertEqual(self.client.get(self.url).context["by_day"], [])
        old = timezone.localdate() - timedelta(days=45)
        page = self.client.get(self.url, {"requested_at__year": old.year, "requested_at__month": old.month})
        self.assertEqual(page.context["total"], "$1.0000 known, 1 estimate")

    def test_days_are_local_ones_across_clock_changes(self) -> None:
        for day, hours in ((date(2026, 3, 29), 23), (date(2026, 10, 25), 25)):
            with self.subTest(day=day):
                start, end = day_start(day), day_start(day + timedelta(days=1))
                self.assertEqual(end.timestamp() - start.timestamp(), hours * 3600)
                MealEstimate.objects.all().delete()
                second = timedelta(seconds=1)
                for when in (start - second, start, end - second, end):
                    self.attempt(when.astimezone(AMSTERDAM))
                query = {"requested_at__year": day.year, "requested_at__month": day.month}
                rows = self.client.get(self.url, query).context["by_day"]
                self.assertEqual({row["day"]: row["estimates"] for row in rows}[day], 2)

    def test_todays_use_counts_from_local_midnight(self) -> None:
        start = day_start(timezone.localdate())
        self.attempt(start - timedelta(seconds=1))
        self.attempt(start)

        self.assertEqual(used_today(self.me), 1)
        plan = MealEstimate.objects.of(self.me).filter(requested_at__gte=start, requested_at__lt=start).explain()
        self.assertIn("user_id=? AND requested_at>? AND requested_at<?", plan)

    @override_settings(AI_MEAL_DAILY_LIMIT=20)
    def test_the_selected_persons_allowance(self) -> None:
        self.attempt()
        self.attempt(user=User.objects.create_user("other"))

        self.assertNotContains(self.client.get(self.url), "of 20 used")
        page = self.client.get(self.url, {"user__id__exact": self.me.pk})
        self.assertContains(page, f"{self.me.username}, today: 1 of 20 used")

    def test_attempts_that_wait_too_long(self) -> None:
        now = timezone.now()
        old = now - STUCK_AFTER
        waiting = self.meal(status="pending", asked=old)
        cut_off = self.attempt(old, meal=waiting)
        retried = self.meal(status="pending", asked=now)
        replaced = self.attempt(old, meal=retried)
        self.attempt(now, meal=retried)
        self.attempt(old, meal=None, outcome="failed")

        self.assertEqual(list(stuck(now)), [cut_off])
        self.assertEqual(list(stuck(now - timedelta(seconds=1))), [])
        self.assertContains(self.client.get(reverse("admin:index")), "1 waiting over 10 min")
        for value, expected in (("awaited", cut_off), ("replaced", replaced)):
            with self.subTest(value):
                page = self.client.get(self.url, {"stuck": value})
                self.assertEqual(list(page.context["cl"].result_list), [expected])
                self.assertNotContains(page, "secret snack")
        self.assertContains(self.client.get(self.url), "waiting, replaced")
