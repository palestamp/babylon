from collections.abc import Iterator
from contextlib import contextmanager
from datetime import time
from typing import Any
from unittest.mock import patch

from django.test import TestCase

from planner.models import Series, Setting, Step
from planner.services import scheduler as sch
from planner.services.scheduler import replan

from .helpers import AMS, NOW, at, make_chain, make_plan


def evenings(**fields: Any) -> Series:
    """An hour a day at 18:00, so each step takes a whole day."""
    return make_chain(0, window_start=time(18), window_end=time(19), **fields)


def add_step(chain: Series, minutes: int = 60, **fields: Any) -> Step:
    position = chain.steps.count() + 1
    return Step.objects.create(
        series=chain, position=position, title=f"Step {position}", duration_minutes=minutes, **fields
    )


@contextmanager
def tries(count: int) -> Iterator[None]:
    """The deadline search limited to `count` orders (the settings table)."""
    row = Setting.objects.create(key="deadline_search_tries", value=count)
    try:
        yield
    finally:
        row.delete()


def make_plan_late() -> list[Step]:
    return make_plan(NOW).late


def days(chain: Series) -> list[int]:
    moments = [step.start for step in Step.objects.filter(series=chain).order_by("position")]
    return [moment.astimezone(AMS).day for moment in moments if moment is not None]


class DeadlinesFirstTests(TestCase):
    def setUp(self) -> None:
        self.thesis = evenings(title="Thesis", priority=10)
        add_step(self.thesis)
        add_step(self.thesis)
        self.application = evenings(title="Application", priority=1)
        add_step(self.application, deadline=at(12, 8, 19))  # due Tuesday 19:00

    def test_a_deadline_beats_priority_when_the_other_chain_has_slack(self) -> None:
        replan(NOW)

        self.assertEqual(days(self.application), [7])  # it goes first, on Monday
        self.assertEqual(days(self.thesis), [8, 9])  # the thesis has no deadline: it moves one day on
        self.assertEqual(make_plan(NOW).late, [])
        self.assertFalse(Step.objects.filter(late=True).exists())

    def test_without_deadlines_the_higher_priority_chain_goes_first(self) -> None:
        Step.objects.filter(series=self.application).update(deadline=None)

        replan(NOW)

        self.assertEqual(days(self.thesis), [7, 8])
        self.assertEqual(days(self.application), [9])

    def test_a_deadline_that_is_met_changes_nothing(self) -> None:
        Step.objects.filter(series=self.application).update(deadline=at(12, 9, 19))  # Wednesday: the thesis is done

        replan(NOW)

        self.assertEqual(days(self.thesis), [7, 8])
        self.assertEqual(days(self.application), [9])

    def test_the_chain_moves_only_as_far_as_it_has_to(self) -> None:
        second = evenings(title="Second", priority=9)
        add_step(second)
        Step.objects.filter(series=self.thesis).delete()
        add_step(self.thesis)  # one step: Monday

        replan(NOW)

        # the application passes the second chain (Tuesday is enough) but not the thesis
        self.assertEqual(days(self.thesis), [7])
        self.assertEqual(days(self.application), [8])
        self.assertEqual(days(second), [9])

    def test_when_both_cannot_be_on_time_the_higher_priority_one_is(self) -> None:
        Step.objects.filter(series=self.thesis).delete()
        add_step(self.thesis, deadline=at(12, 7, 19))  # both are due Monday evening, and only one fits
        Step.objects.filter(series=self.application).update(deadline=at(12, 7, 19))

        replan(NOW)

        self.assertEqual(days(self.thesis), [7])
        self.assertEqual([s.series for s in make_plan(NOW).late], [self.application])

    def test_a_chain_it_waits_for_moves_with_it(self) -> None:
        theory = evenings(title="Theory", priority=2)
        add_step(theory)
        self.application.depends_on.add(theory)  # the application can only start after the theory

        replan(NOW)

        self.assertEqual(days(theory), [7])
        self.assertEqual(days(self.application), [8])  # still on time, Tuesday evening
        self.assertEqual(make_plan(NOW).late, [])
        self.assertEqual(days(self.thesis), [9, 10])

    def test_a_fixed_event_that_outranks_the_chain_stops_it(self) -> None:
        Series.objects.create(
            title="Retreat", kind=Series.Kind.SINGLE, priority=5, start=at(12, 12, 10), duration_minutes=60
        )  # ranks between the thesis and the application

        replan(NOW)

        self.assertEqual(days(self.application), [9])  # late: it may not pass the retreat, and so not the thesis
        self.assertEqual([s.series for s in make_plan(NOW).late], [self.application])

    def test_no_deadline_missed_means_no_search(self) -> None:
        Step.objects.filter(series=self.application).update(deadline=None)

        with patch.object(sch, "_serve", wraps=sch._serve) as serve:
            replan(NOW)

        self.assertEqual(serve.call_count, 1)  # the priority order was good enough: one plan

    def test_the_search_is_capped(self) -> None:
        with tries(0):
            replan(NOW)
            late = make_plan(NOW).late

        self.assertEqual(days(self.application), [9])  # nothing was tried, so it stays late
        self.assertEqual([s.series for s in late], [self.application])

    def test_the_cap_can_stop_the_search_before_it_finds_the_move_that_works(self) -> None:
        second = evenings(title="Second", priority=9)
        add_step(second)
        Step.objects.filter(series=self.thesis).delete()
        add_step(self.thesis)
        Step.objects.filter(series=self.application).update(deadline=at(12, 7, 19))  # only Monday will do

        with tries(1):  # the first move (past the second chain) is not enough
            late = make_plan_late()
        with tries(2):
            on_time = make_plan_late()

        self.assertEqual(len(late), 1)
        self.assertEqual(on_time, [])  # the second move puts it ahead of the thesis too

    def test_replanning_is_stable(self) -> None:
        replan(NOW)
        before = list(Step.objects.order_by("pk").values_list("start", "end", "late"))

        self.assertEqual(replan(NOW), [])

        self.assertEqual(list(Step.objects.order_by("pk").values_list("start", "end", "late")), before)
