"""Query-count budgets of the planner pages and the re-plan: constant however much data there is.

Each test grows the data and asserts the query count does not change (so any per-row lazy load fails),
and asserts a ceiling that is documented next to the test. When a budget fails after a legitimate change,
raise the ceiling and say why.
"""

from datetime import time

from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from planner.models import Series, Skip, Step
from planner.services.scheduler import replan
from webapp.harness import QueryBudgetCase


class PlannerQueryBudgets(QueryBudgetCase):
    settled = True  # re-plan after growing, like the writes in the app do; a page then only reads

    def setUp(self) -> None:
        self.client.force_login(get_user_model().objects.create_user("u", password="p"))
        self.n = 0

    def grow(self, count: int) -> None:
        """A recurring stream and a chain of steps per round."""
        for _ in range(count):
            self.n += 1
            Series.objects.create(
                title=f"Stream {self.n}",
                kind=Series.Kind.RECURRING,
                priority=self.n,
                start=timezone.now(),
                duration_minutes=30,
                rrule="FREQ=DAILY",
                color="#336699",
            )
            chain = Series.objects.create(title=f"Chain {self.n}", kind=Series.Kind.CHAIN, window_start=time(18))
            previous = Series.objects.filter(kind=Series.Kind.CHAIN).exclude(pk=chain.pk).order_by("-pk").first()
            if previous is not None:
                chain.depends_on.add(previous)
            Step.objects.bulk_create(
                Step(
                    series=chain,
                    position=i,
                    title=f"Step {i}",
                    duration_minutes=45,
                    splittable=i == 2,
                    deadline=timezone.now(),
                )
                for i in range(1, 4)
            )
            Skip.objects.create(series=Series.objects.get(title=f"Stream {self.n}"), original_start=timezone.now())
        if self.settled:
            replan()

    def test_agenda(self) -> None:
        self.grow(1)
        # the session and the user, then the series, steps, skips, step parts, chain dependencies and retimes
        self.assert_budget(lambda: self.client.get(reverse("planner:series_list")), 9)

    def test_a_stale_plan_is_brought_up_to_date_in_a_constant_number_of_queries(self) -> None:
        self.settled = False  # steps added without a re-plan: the page has to sync the stored plan
        self.grow(1)
        # the usual loads, then the diff, the part and step writes, and the plan read again. Only the ceiling is
        # asserted: which writes happen (update, create, delete) depends on how the clock moved the plan.
        self.count(lambda: self.client.get(reverse("planner:series_list")))
        self.grow(6)
        queries = self.count(lambda: self.client.get(reverse("planner:series_list")))
        self.assertLessEqual(queries, 25)

    def test_week(self) -> None:
        self.grow(1)
        # the same loads as the agenda: the grid is laid out in memory
        self.assert_budget(lambda: self.client.get(reverse("planner:week")), 9)

    def test_series_detail(self) -> None:
        self.grow(1)
        chain = Series.objects.get(title="Chain 1")
        # the same loads: the page picks its series from them
        self.assert_budget(lambda: self.client.get(reverse("planner:series_detail", args=(chain.pk,))), 9)

    def test_replan(self) -> None:
        def run(rounds: int) -> int:
            self.grow(rounds)
            with CaptureQueriesContext(connection) as ctx:
                replan()
            return len(ctx)

        small, big = run(1), run(6)
        self.assertEqual(small, big)
        # the savepoint, the six loads, the new parts, the steps' summary and the release; moved or removed
        # parts add one update and one delete, never one per row
        self.assertLessEqual(big, 12)
