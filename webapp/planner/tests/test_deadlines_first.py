from datetime import datetime, time, timedelta
from typing import Any

from django.test import TestCase

from planner.models import Series, Step
from planner.services.scheduler import NO_LIMITS, Plan, load, plan_for, replan

from .helpers import AMS, NOW, at, make_chain, make_plan


def evenings(**fields: Any) -> Series:
    """An hour a day at 18:00, so each step takes a whole day."""
    return make_chain(0, window_start=time(18), window_end=time(19), **fields)


def add_step(chain: Series, minutes: int = 60, **fields: Any) -> Step:
    position = chain.steps.count() + 1
    return Step.objects.create(
        series=chain, position=position, title=f"Step {position}", duration_minutes=minutes, **fields
    )


def days(chain: Series) -> list[int]:
    moments = [step.start for step in Step.objects.filter(series=chain).order_by("position")]
    return [moment.astimezone(AMS).day for moment in moments if moment is not None]


def make_plan_within(now: datetime, days: int) -> Plan:
    return plan_for(load(), now, NO_LIMITS, timedelta(days=days))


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

    def test_a_deadline_goes_first_even_when_it_is_far_away(self) -> None:
        Step.objects.filter(series=self.application).update(deadline=at(12, 9, 19))  # Wednesday would do too

        replan(NOW)

        self.assertEqual(days(self.application), [7])
        self.assertEqual(days(self.thesis), [8, 9])

    def test_the_chains_without_a_deadline_follow_by_priority(self) -> None:
        second = evenings(title="Second", priority=9)
        add_step(second)
        Step.objects.filter(series=self.thesis).delete()
        add_step(self.thesis)  # one step: Monday

        replan(NOW)

        self.assertEqual(days(self.application), [7])
        self.assertEqual(days(self.thesis), [8])
        self.assertEqual(days(second), [9])

    def test_when_both_cannot_be_on_time_the_higher_priority_one_is(self) -> None:
        Step.objects.filter(series=self.thesis).delete()
        add_step(self.thesis, deadline=at(12, 7, 19))  # both are due Monday evening, and only one fits
        Step.objects.filter(series=self.application).update(deadline=at(12, 7, 19))

        replan(NOW)

        self.assertEqual(days(self.thesis), [7])
        self.assertEqual([s.series for s in make_plan(NOW).late], [self.application])

    def test_a_chain_that_is_late_anyway_costs_no_other_chain_its_deadline(self) -> None:
        Step.objects.filter(series=self.application).update(deadline=at(12, 7, 18, 30))  # half an hour too short
        Step.objects.filter(series=self.thesis).delete()
        add_step(self.thesis, deadline=at(12, 7, 19))

        replan(NOW)

        self.assertEqual((days(self.thesis), days(self.application)), ([7], [8]))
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

    def test_the_priority_of_an_event_has_no_say_in_it(self) -> None:
        Series.objects.create(
            title="Retreat", kind=Series.Kind.SINGLE, priority=5, start=at(12, 12, 10), duration_minutes=60
        )  # ranks between the thesis and the application

        replan(NOW)

        self.assertEqual(days(self.application), [7])
        self.assertEqual(make_plan(NOW).late, [])

    def test_work_that_can_go_elsewhere_makes_way_for_a_deadline(self) -> None:
        """The errand is due first, but may go at any hour; the visit is only possible 18:00-19:00."""
        Series.objects.all().delete()
        errand = make_chain(0, title="Errand", window_start=time(18), window_end=None)
        add_step(errand, deadline=at(12, 7, 21))
        visit = evenings(title="Visit")
        add_step(visit, deadline=at(12, 7, 22))

        replan(NOW)

        self.assertEqual((days(errand), days(visit)), ([7], [7]))
        self.assertEqual(make_plan(NOW).late, [])

    def test_work_that_can_go_elsewhere_makes_way_for_work_without_any_other_place(self) -> None:
        Series.objects.all().delete()
        errand = make_chain(0, title="Errand", window_start=time(18), window_end=None)
        add_step(errand, deadline=at(12, 7, 21))
        visit = evenings(title="Visit", allowed_weekdays="0")
        add_step(visit)

        plan = make_plan_within(NOW, days=5)  # the next Monday is too far away

        self.assertEqual((plan.unplaceable, plan.late), ([], []))

    def test_replanning_is_stable(self) -> None:
        replan(NOW)
        before = list(Step.objects.order_by("pk").values_list("start", "end", "late"))

        self.assertEqual(replan(NOW), [])

        self.assertEqual(list(Step.objects.order_by("pk").values_list("start", "end", "late")), before)
