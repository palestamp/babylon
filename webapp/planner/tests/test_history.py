from datetime import datetime, timedelta
from typing import Any

from django.test import TestCase

from planner.models import Series, Step, StepPart
from planner.services import scheduler as sch
from planner.services.scheduler import Limits, plan, replan

from .helpers import NOW, at, make_chain

LIMITS = Limits(block=timedelta(hours=2), daily=timedelta(hours=5), rest_per_hour=15)


def run(now: datetime = NOW, limits: Limits = sch.NO_LIMITS) -> sch.Plan:
    return plan(
        list(Series.objects.all()),
        list(Step.objects.all()),
        [],
        now,
        parts=list(StepPart.objects.all()),
        dependencies=list(Series.depends_on.through.objects.values_list("from_series_id", "to_series_id")),
        limits=limits,
    )


def open_day_chain(**fields: Any) -> Series:
    """A chain that may use the whole day."""
    return make_chain(0, window_start=None, window_end=None, **fields)


def add_step(chain: Series, minutes: int = 60, **fields: Any) -> Step:
    position = chain.steps.count() + 1
    return Step.objects.create(
        series=chain, position=position, title=f"Step {position}", duration_minutes=minutes, **fields
    )


def add_part(step: Step, index: int, start: datetime, end: datetime, done: bool = False) -> StepPart:
    return StepPart.objects.create(step=step, index=index, start=start, end=end, done_at=end if done else None)


def finish(step: Step, start: datetime, end: datetime) -> Step:
    """A step that was done at `end`, having taken `start` to `end`."""
    Step.objects.filter(pk=step.pk).update(done_at=end, start=start, end=end)
    add_part(step, 0, start, end, done=True)
    return step


def spans(result: sch.Plan, step: Step) -> list[tuple[datetime, datetime]]:
    return [(part.start, part.end) for part in result.placements[step.pk].parts]


class FinishedWorkIsHistoryTests(TestCase):
    def blocked_chain_with_a_finished_step(self) -> tuple[Step, Step]:
        blocker = make_chain(0, title="Blocker", priority=10, draining=True)
        add_step(blocker, 180)  # longer than a block and not splittable: it fits nowhere
        chain = make_chain(0, title="Waiting", priority=1)
        chain.depends_on.add(blocker)
        done = finish(add_step(chain), at(12, 6, 18), at(12, 6, 19))
        return done, add_step(chain)

    def test_a_chain_that_waits_for_a_blocked_one_keeps_its_finished_step(self) -> None:
        done, still_open = self.blocked_chain_with_a_finished_step()

        replan(NOW)

        done.refresh_from_db()
        still_open.refresh_from_db()
        self.assertFalse(done.unplaceable)
        self.assertEqual((done.start, done.end), (at(12, 6, 18), at(12, 6, 19)))
        self.assertEqual(StepPart.objects.filter(step=done).count(), 1)
        self.assertTrue(still_open.unplaceable)

    def test_finished_parts_of_an_open_step_stay_when_its_chain_is_blocked(self) -> None:
        done, still_open = self.blocked_chain_with_a_finished_step()
        Step.objects.filter(pk=done.pk).update(done_at=None)  # the first step is half done instead
        add_part(done, 1, at(12, 8, 18), at(12, 8, 19))

        replan(NOW)

        self.assertEqual(list(StepPart.objects.filter(step=done).values_list("index", flat=True)), [0])
        self.assertTrue(Step.objects.get(pk=done.pk).unplaceable)

    def test_a_finished_part_is_never_deleted_by_a_replan(self) -> None:
        chain = open_day_chain()
        step = add_step(chain, 120, splittable=True)
        add_part(step, 0, at(12, 7, 8), at(12, 7, 9), done=True)
        add_part(step, 1, at(12, 7, 9), at(12, 7, 10), done=True)
        add_part(step, 2, at(12, 7, 11), at(12, 7, 12))  # more rows than the plan now needs

        replan(NOW)

        self.assertEqual(list(StepPart.objects.filter(step=step).values_list("index", flat=True)), [0, 1])

    def test_finished_work_under_a_higher_priority_event_still_counts_for_the_day(self) -> None:
        Series.objects.create(
            title="Reading", kind=Series.Kind.SINGLE, priority=90, start=at(12, 7, 8), duration_minutes=240
        )
        chain = open_day_chain(draining=True)
        finish(add_step(chain, 120), at(12, 7, 8), at(12, 7, 10))
        finish(add_step(chain, 120), at(12, 7, 10), at(12, 7, 12))  # 4 h done on Monday, both inside the reading
        third = add_step(chain, 120)

        result = run(limits=LIMITS)

        self.assertEqual(spans(result, third)[0][0], at(12, 8, 0))  # 2 more would be 6 h: it waits for Tuesday
        self.assertFalse(any(o.suppressed for o in result.occurrences if o.series.title == "Reading"))

    def test_finished_work_that_ends_in_free_time_earns_its_rest(self) -> None:
        Series.objects.create(
            title="Reading", kind=Series.Kind.SINGLE, priority=90, start=at(12, 7, 8), duration_minutes=60
        )
        chain = open_day_chain(draining=True)
        finish(add_step(chain), at(12, 7, 8, 30), at(12, 7, 9, 30))  # half of it under the reading
        other = open_day_chain(title="Other", draining=True, priority=1, not_before=at(12, 7, 9))
        later = add_step(other)

        result = run(limits=LIMITS)

        self.assertEqual(spans(result, later), [(at(12, 7, 9, 45), at(12, 7, 10, 45))])  # 15 minutes of rest


class StepInProgressTests(TestCase):
    def setUp(self) -> None:
        self.chain = open_day_chain()
        self.first = add_step(self.chain)
        self.second = add_step(self.chain)
        add_part(self.first, 0, at(12, 7, 9), at(12, 7, 10))  # planned 09:00-10:00, not ticked yet

    def test_a_step_that_has_started_keeps_its_time(self) -> None:
        result = run(at(12, 7, 9, 30))

        self.assertEqual(spans(result, self.first), [(at(12, 7, 9), at(12, 7, 10))])
        self.assertEqual(spans(result, self.second), [(at(12, 7, 10), at(12, 7, 11))])  # the tail does not slide

    def test_a_stored_plan_stays_put_while_you_work(self) -> None:
        Step.objects.filter(pk=self.first.pk).update(start=at(12, 7, 9), end=at(12, 7, 10))

        replan(at(12, 7, 9, 30))
        replan(at(12, 7, 9, 45))

        self.assertEqual(Step.objects.get(pk=self.first.pk).start, at(12, 7, 9))
        self.assertEqual(Step.objects.get(pk=self.second.pk).start, at(12, 7, 10))

    def test_when_its_time_is_over_it_is_missed_and_placed_again_from_now(self) -> None:
        result = run(at(12, 7, 10, 30))

        self.assertEqual(spans(result, self.first), [(at(12, 7, 10, 30), at(12, 7, 11, 30))])
        self.assertEqual(spans(result, self.second), [(at(12, 7, 11, 30), at(12, 7, 12, 30))])

    def test_a_step_that_has_not_started_is_still_placed_from_now(self) -> None:
        result = run(at(12, 7, 8, 30))

        self.assertEqual(spans(result, self.first), [(at(12, 7, 8, 30), at(12, 7, 9, 30))])

    def test_moving_the_step_releases_it(self) -> None:
        Step.objects.filter(pk=self.first.pk).update(pinned_not_before=at(12, 7, 14))

        result = run(at(12, 7, 9, 30))

        self.assertEqual(spans(result, self.first), [(at(12, 7, 14), at(12, 7, 15))])

    def test_a_step_that_was_shortened_is_not_held_to_its_old_part(self) -> None:
        Step.objects.filter(pk=self.first.pk).update(duration_minutes=30)

        result = run(at(12, 7, 9, 30))

        self.assertEqual(spans(result, self.first), [(at(12, 7, 9, 30), at(12, 7, 10))])

    def test_only_the_step_being_worked_on_can_be_running(self) -> None:
        add_part(self.second, 0, at(12, 7, 9, 30), at(12, 7, 10, 30))  # planned in parallel: it cannot be running
        Step.objects.filter(pk=self.first.pk).update(done_at=None)

        result = run(at(12, 7, 9, 45))

        self.assertEqual(spans(result, self.second), [(at(12, 7, 10), at(12, 7, 11))])

    def test_a_split_step_keeps_its_running_part_and_places_the_rest_after_it(self) -> None:
        Step.objects.filter(pk=self.first.pk).update(duration_minutes=180, splittable=True)
        StepPart.objects.filter(step=self.first).update(start=at(12, 7, 9), end=at(12, 7, 10))
        add_part(self.first, 1, at(12, 7, 14), at(12, 7, 16))

        result = run(at(12, 7, 9, 30))

        self.assertEqual(spans(result, self.first), [(at(12, 7, 9), at(12, 7, 10)), (at(12, 7, 10), at(12, 7, 12))])

    def test_a_running_step_past_its_deadline_is_late(self) -> None:
        Step.objects.filter(pk=self.first.pk).update(deadline=at(12, 7, 9, 45))

        result = run(at(12, 7, 9, 30))

        self.assertTrue(result.placements[self.first.pk].late)
        self.assertEqual([step.pk for step in result.late], [self.first.pk])


class CommittedStepTests(TestCase):
    def setUp(self) -> None:
        self.chain = open_day_chain()
        self.first = add_step(self.chain)
        self.second = add_step(self.chain)
        add_part(self.first, 0, at(12, 7, 9), at(12, 7, 10))
        StepPart.objects.filter(step=self.first).update(committed=True)

    def test_a_committed_step_stays_put_before_its_time(self) -> None:
        result = run(at(12, 7, 8))

        self.assertEqual(spans(result, self.first), [(at(12, 7, 9), at(12, 7, 10))])  # not pulled up to 08:00

    def test_it_stays_put_after_its_time_is_over_until_it_is_finished(self) -> None:
        result = run(at(12, 7, 11, 30))

        self.assertEqual(spans(result, self.first), [(at(12, 7, 9), at(12, 7, 10))])
        self.assertEqual(spans(result, self.second), [(at(12, 7, 11, 30), at(12, 7, 12, 30))])  # the rest goes on

    def test_without_the_commitment_it_is_missed_and_moved(self) -> None:
        StepPart.objects.filter(step=self.first).update(committed=False)

        self.assertEqual(spans(run(at(12, 7, 11, 30)), self.first), [(at(12, 7, 11, 30), at(12, 7, 12, 30))])

    def test_only_the_committed_part_of_a_split_step_is_held(self) -> None:
        Step.objects.filter(pk=self.first.pk).update(duration_minutes=120, splittable=True)
        add_part(self.first, 1, at(12, 7, 14), at(12, 7, 15))

        result = run(at(12, 7, 8))

        self.assertEqual(spans(result, self.first)[0], (at(12, 7, 9), at(12, 7, 10)))  # the committed one stays
        self.assertEqual(spans(result, self.first)[1], (at(12, 7, 10), at(12, 7, 11)))  # the other is placed after it
