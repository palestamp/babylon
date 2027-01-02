"""Query-count budgets of the planner pages and the re-plan: constant however much data there is.

Each test grows the data and asserts the query count does not change (so any per-row lazy load fails),
and asserts a ceiling that is documented next to the test. When a budget fails after a legitimate change,
raise the ceiling and say why.
"""

import json
from collections.abc import Callable
from datetime import timedelta
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.http.response import HttpResponseBase
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from planner.models import GoogleSync, Label, Revision, Series, Skip, Step
from planner.services import history, work_calendar
from planner.services.scheduler import replan
from webapp.harness import MCP_URL, QueryBudgetCase, api_token


class PlannerData(QueryBudgetCase):
    settled = True  # re-plan after growing, like the writes in the app do; a page then only reads
    imported = False  # also a series imported from Google Calendar per round
    busy = False  # also a busy time of the work calendar per round

    def setUp(self) -> None:
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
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
                color="#0666c0",
            )
            further = Series.objects.get(title=f"Stream {self.n}").times.create(
                start=timezone.now() + timedelta(hours=2), duration_minutes=30, rrule="FREQ=DAILY"
            )
            further.skips.create(original_start=timezone.now() + timedelta(days=1, hours=2))
            further.retimes.create(effective_from=timezone.now() + timedelta(days=9), duration_minutes=45)
            label = Label.objects.create(name=f"Evenings {self.n}")
            evenings = label.times.create(start=timezone.now(), duration_minutes=600, rrule="FREQ=DAILY")
            evenings.skips.create(original_start=timezone.now())
            free = Label.objects.create(name=f"Free {self.n}", all_time=True)
            free.outside.set(Label.objects.filter(all_time=False))
            chain = Series.objects.create(title=f"Chain {self.n}", kind=Series.Kind.CHAIN, label=free)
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
            if self.imported:
                Series.objects.create(
                    title=f"Meeting {self.n}",
                    kind=Series.Kind.SINGLE,
                    priority=self.n,
                    start=timezone.now(),
                    duration_minutes=60,
                    google_event_id=f"meeting{self.n}",
                )
            if self.busy:
                start = timezone.now() + timedelta(days=self.n)
                work_calendar.series().busy_times.create(start=start, end=start + timedelta(hours=1))
        if self.settled:
            replan()


class PlannerQueryBudgets(PlannerData):
    def test_agenda(self) -> None:
        self.grow(1)
        # the session and the user, the settings and the days' own budgets, then the series, steps, skips, step parts,
        # chain dependencies and retimes, which labels a label leaves out, and the labels' and the events' further times,
        # each with their skips and retimes
        self.assert_budget(lambda: self.client.get(reverse("planner:series_list")), 17)

    def test_a_stale_plan_is_brought_up_to_date_in_a_constant_number_of_queries(self) -> None:
        self.settled = False  # steps added without a re-plan: the page has to sync the stored plan
        self.grow(1)
        # the usual loads, then the diff, the part and step writes, and the plan read again. Only the ceiling is
        # asserted: which writes happen (update, create, delete) depends on how the clock moved the plan.
        self.count(lambda: self.client.get(reverse("planner:series_list")))
        self.grow(6)
        queries = self.count(lambda: self.client.get(reverse("planner:series_list")))
        self.assertLessEqual(queries, 34)

    def test_week(self) -> None:
        self.grow(1)
        # the same loads as the agenda, and the settings of the look: the grid is laid out in memory
        self.assert_budget(lambda: self.client.get(reverse("planner:week")), 18)

    @override_settings(GOOGLE_SERVICE_ACCOUNT_FILE="/keys/google.json", GOOGLE_WORK_CALENDAR_ID="me@example.com")
    def test_week_with_a_work_calendar(self) -> None:
        self.imported = self.busy = True
        self.grow(1)
        # the same, and of the work calendar: how its last read went, your working hours and the busy times
        for name, age in (("read", 0), ("overdue", 5)):
            GoogleSync.objects.update_or_create(
                busy=True,
                defaults={"calendar_id": "me@example.com", "synced_at": timezone.now() - timedelta(hours=age)},
            )
            replan()
            with self.subTest(name):
                self.assert_budget(lambda: self.client.get(reverse("planner:week")), 21)

    def test_year(self) -> None:
        self.grow(1)
        # the same loads as the week: the timeline is laid out in memory
        self.assert_budget(lambda: self.client.get(reverse("planner:year")), 17)

    def test_series_detail(self) -> None:
        self.grow(1)
        chain = Series.objects.get(title="Chain 1")
        # the same loads: the page picks its series from them
        self.assert_budget(lambda: self.client.get(reverse("planner:series_detail", args=(chain.pk,))), 17)

    def test_an_events_page(self) -> None:
        self.grow(1)
        event = Series.objects.filter(kind=Series.Kind.RECURRING).first()
        assert event is not None
        # the same loads as a project's
        self.assert_budget(lambda: self.client.get(reverse("planner:series_detail", args=(event.pk,))), 17)
        # and in a transaction (2), with the event and what it is asked before it is deleted: nothing for each of its times
        self.assert_budget(lambda: self.client.get(reverse("planner:series_edit", args=(event.pk,))), 20)

    def test_a_schedule(self) -> None:
        self.grow(1)
        label = Label.objects.get(name="Evenings 1")
        # the week beside the form takes the same loads as the week itself
        self.assert_budget(lambda: self.client.get(reverse("planner:label_edit", args=(label.pk,))), 26)

    def test_a_projects_form(self) -> None:
        self.grow(1)
        chain = Series.objects.get(title="Chain 1")
        # the week beside it, with the hours of every schedule it can choose, takes the same loads as the week itself
        self.assert_budget(lambda: self.client.get(reverse("planner:series_edit", args=(chain.pk,))), 26)

    @override_settings(GOOGLE_SERVICE_ACCOUNT_FILE="/keys/google.json", GOOGLE_CALENDAR_ID="planner@example.com")
    def test_settings(self) -> None:
        self.imported = True
        self.grow(1)
        GoogleSync.objects.create(calendar_id="planner@example.com", synced_at=timezone.now())
        # the session and the user, the stored settings, the labels with what they leave out, their times (and
        # those's retimes) and chains, the series as priority rows, then the Google
        # Calendar block: its sync state and the number of imported series (the key file is read once per process)
        with patch("planner.services.google_sync.client", return_value=MagicMock(email="sa@example.com")):
            self.assert_budget(lambda: self.client.get(reverse("planner:settings")), 11)
            self.busy = True
            with override_settings(GOOGLE_WORK_CALENDAR_ID="me@example.com"):
                # and of the work calendar: its series (in a savepoint, 3), how its last read went, your working hours,
                # the busy times, and the labels to pick from
                self.client.get(reverse("planner:settings"))
                self.assert_budget(lambda: self.client.get(reverse("planner:settings")), 18)

    def test_replan(self) -> None:
        def run(rounds: int) -> int:
            self.grow(rounds)
            with CaptureQueriesContext(connection) as ctx:
                replan()
            return len(ctx)

        small, big = run(1), run(6)
        self.assertEqual(small, big)
        # the savepoint, the loads, the new parts, the steps' summary and the release; moved or removed
        # parts add one update and one delete, never one per row
        self.assertLessEqual(big, 17)


class PlannerWriteQueryBudgets(PlannerData):
    def test_an_undoable_change(self) -> None:
        day = (timezone.localdate() + timedelta(days=3)).isoformat()

        def change(minutes: int) -> int:
            with CaptureQueriesContext(connection) as ctx:
                response = self.client.post(reverse("planner:day_budget"), {"date": day, "minutes": minutes})
            self.assertEqual(response.status_code, 302)
            return len(ctx)

        def measure() -> int:
            change(30)  # so that the measured request changes a budget that is there
            revisions = Revision.objects.count()
            queries = change(60)
            self.assertEqual(Revision.objects.count(), revisions + 1)
            return queries

        self.grow(1)
        small = measure()
        self.grow(6)
        self.assertEqual(small, measure(), "query count grows with the amount of data (N+1)")
        # the session and the user, two snapshots (each model once, and once what series wait for and labels leave
        # out), the steps before and after for the message, the budget as it was, the budget's write, the re-plan, the
        # revision and the old ones, and the savepoints
        self.assertLessEqual(small, 66)

    def test_a_snapshot_without_links(self) -> None:
        # one query for each model, and one for each of the two links however empty
        for rounds in (0, 3):
            self.grow(rounds)
            Series.depends_on.through.objects.all().delete()
            Label.outside.through.objects.all().delete()
            with CaptureQueriesContext(connection) as ctx:
                saved = json.loads(history.capture())
            self.assertTrue(all(row["fields"]["depends_on"] == [] for row in saved["Series"]))
            self.assertLessEqual(len(ctx), len(history.MODELS) + 2)


class PlannerMcpQueryBudgets(PlannerData):
    """The read tools: the token check, then the same loads as the pages (what-if solves twice in memory)."""

    def setUp(self) -> None:
        super().setUp()
        self.key = api_token(get_user_model().objects.get(username="u"))

    def tool(self, name: str, **arguments: object) -> Callable[[], HttpResponseBase]:
        def post() -> HttpResponseBase:
            body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
            response = self.client.post(
                MCP_URL, json.dumps(body), content_type="application/json", HTTP_AUTHORIZATION=f"Token {self.key}"
            )
            self.assertFalse(response.json()["result"]["isError"], response.json())
            return response

        return post

    def test_plan(self) -> None:
        self.grow(1)
        self.assert_budget(
            self.tool("planner_plan"), 16
        )  # the token and its user, the settings, the days' own budgets, the loads

    def test_series(self) -> None:
        self.grow(1)
        self.assert_budget(self.tool("planner_series"), 16)  # the same

    def test_steps(self) -> None:
        self.grow(1)
        chain = Series.objects.get(title="Chain 1")
        self.assert_budget(
            self.tool("planner_steps", series=f"s{chain.pk}"), 17
        )  # the same, and the chain looked up by its id

    def test_free_time(self) -> None:
        self.grow(1)
        self.assert_budget(self.tool("planner_free_time"), 16)  # the same: the gaps are found in memory

    def test_what_if(self) -> None:
        self.grow(1)
        concert = {"title": "Concert", "kind": "single", "priority": 90, "start": "2030-01-07 18:00", "minutes": 60}
        self.assert_budget(
            self.tool("planner_what_if", add=[concert]), 17
        )  # the same: both plans are solved in memory, nothing is written; and the colours in use, for the new one's
