"""A change and what it takes to undo it are saved together or not at all."""

from datetime import date
from typing import Any
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TransactionTestCase
from django.urls import reverse

from planner.models import DayBudget, Revision, Step
from planner.services import history
from planner.services.scheduler import replan
from webapp.harness import McpCase

from .helpers import NOW, FrozenClockMixin, make_chain

DAY = date(2026, 12, 9)
BROKEN = ("planner.services.editing.days.settle", "planner.services.history.Revision.objects.create")


def budgets() -> list[tuple[date, int | None]]:
    return list(DayBudget.objects.order_by("date").values_list("date", "minutes"))


class PageActionTests(FrozenClockMixin, TransactionTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.force_login(get_user_model().objects.create_superuser("me", "me@example.com", "secret"))

    def budget(self, minutes: int, day: date = DAY) -> None:
        self.client.post(reverse("planner:day_budget"), {"date": day.isoformat(), "minutes": minutes})

    def test_a_failure_leaves_neither_the_change_nor_a_revision(self) -> None:
        for existing in (None, 30):
            for broken in BROKEN:
                with self.subTest(existing=existing, broken=broken):
                    DayBudget.objects.all().delete()
                    Revision.objects.all().delete()
                    if existing is not None:
                        DayBudget.objects.create(date=DAY, minutes=existing)

                    with patch(broken, side_effect=RuntimeError), self.assertRaises(RuntimeError):
                        self.budget(60)

                    self.assertEqual(budgets(), [] if existing is None else [(DAY, existing)])
                    self.assertFalse(Revision.objects.exists())

    def test_the_snapshot_is_taken_inside_the_transaction_of_the_change(self) -> None:
        inside: list[bool] = []
        capture = history.capture

        def seen() -> str:
            inside.append(connection.in_atomic_block)
            return capture()

        with patch("planner.services.history.capture", seen):
            self.budget(60)

        self.assertEqual(inside, [True, True])

    def test_undoing_the_later_change_leaves_the_earlier_one(self) -> None:
        other = date(2026, 12, 10)
        self.budget(60)
        self.budget(90, other)

        self.client.post(reverse("planner:undo"))

        self.assertEqual(budgets(), [(DAY, 60)])
        self.assertEqual(Revision.objects.count(), 1)

    def test_a_failed_undo_keeps_the_change_and_its_revision(self) -> None:
        self.budget(60)

        with patch("planner.services.history.replan", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            self.client.post(reverse("planner:undo"))

        self.assertEqual(budgets(), [(DAY, 60)])
        self.assertEqual(Revision.objects.count(), 1)


class AssistantWriteTests(FrozenClockMixin, McpCase, TransactionTestCase):
    def setUp(self) -> None:
        super().setUp()
        chain = make_chain(1, title="Reading")
        replan(NOW)
        self.step = chain.steps.get()
        self.grant("planner:read", "planner:write")

    def rename(self) -> Any:
        return self.call("planner_update_step", step=f"t{self.step.pk}", title="Another")

    def test_a_failure_leaves_neither_the_change_nor_a_revision(self) -> None:
        title = self.step.title
        for broken in ("planner.services.editing.steps.replan", BROKEN[1]):
            with self.subTest(broken=broken):
                with patch(broken, side_effect=RuntimeError):
                    try:
                        _text, is_error = self.rename()
                    except RuntimeError:
                        is_error = True

                self.assertTrue(is_error)
                self.assertEqual(Step.objects.get(pk=self.step.pk).title, title)
                self.assertFalse(Revision.objects.exists())

    def test_a_change_makes_one_revision(self) -> None:
        _text, is_error = self.rename()

        self.assertFalse(is_error)
        self.assertEqual(Revision.objects.count(), 1)
