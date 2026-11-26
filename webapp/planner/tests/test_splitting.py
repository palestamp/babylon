from datetime import time, timedelta
from typing import Any

from django.test import TestCase

from planner.models import Series, Step, StepPart
from planner.services import editing
from planner.services.editing import PlannerError
from planner.services.scheduler import MAX_PARTS, plan, replan

from .helpers import NOW, FrozenClockMixin, at, make_chain, make_plan


def blocker(start: Any, end: Any) -> Series:
    """Something of higher priority that takes the time from `start` to `end`."""
    minutes = int((end - start).total_seconds() // 60)
    return Series.objects.create(
        title="Busy", kind=Series.Kind.SINGLE, priority=90, start=start, duration_minutes=minutes
    )


def evenings(steps: int = 0, **fields: Any) -> Series:
    """Tuesday and Thursday 19:00-20:00: two free hours in a week, never more than one in a row."""
    values: dict[str, Any] = {
        "allowed_weekdays": "13",
        "window_start": time(19),
        "window_end": time(20),
    }
    return make_chain(steps, **{**values, **fields})


def add_step(chain: Series, minutes: int, position: int | None = None, **fields: Any) -> Step:
    position = position or chain.steps.count() + 1
    return Step.objects.create(
        series=chain, position=position, title=f"Step {position}", duration_minutes=minutes, **fields
    )


def parts(step: Step) -> list[tuple[Any, Any]]:
    return [(p.start, p.end) for p in StepPart.objects.filter(step=step).order_by("index")]


class SplitPlacementTests(TestCase):
    def test_a_two_hour_step_fills_two_one_hour_gaps(self) -> None:
        chain = evenings()
        step = add_step(chain, 120, splittable=True)

        replan(NOW)

        step.refresh_from_db()
        self.assertEqual(parts(step), [(at(12, 8, 19), at(12, 8, 20)), (at(12, 10, 19), at(12, 10, 20))])
        self.assertEqual((step.start, step.end, step.unplaceable), (at(12, 8, 19), at(12, 10, 20), False))
        labels = [(o.part, o.parts) for o in make_plan(NOW).occurrences if o.step == step]
        self.assertEqual(labels, [(1, 2), (2, 2)])

    def test_a_step_that_may_not_be_split_has_no_room_there(self) -> None:
        chain = evenings()
        step = add_step(chain, 120)
        after = add_step(chain, 30)

        replan(NOW)

        step.refresh_from_db()
        after.refresh_from_db()
        self.assertEqual((step.unplaceable, step.start, parts(step)), (True, None, []))
        self.assertTrue(after.unplaceable)  # nothing runs ahead of a step that cannot be placed
        self.assertEqual([s.pk for s in make_plan(NOW).unplaceable], [step.pk, after.pk])

    def test_it_stays_in_one_piece_when_one_slot_is_free_right_away(self) -> None:
        chain = make_chain(0, window_start=time(18), window_end=time(22))
        step = add_step(chain, 120, splittable=True)

        replan(NOW)

        self.assertEqual(parts(step), [(at(12, 7, 18), at(12, 7, 20))])

    def test_it_is_split_when_that_finishes_sooner(self) -> None:
        chain = make_chain(0, window_start=time(18), window_end=time(22))
        blocker(at(12, 7, 19), at(12, 7, 20))  # leaves 18-19 and 20-22
        step = add_step(chain, 120, splittable=True)

        replan(NOW)

        self.assertEqual(parts(step), [(at(12, 7, 18), at(12, 7, 19)), (at(12, 7, 20), at(12, 7, 21))])

    def test_a_step_that_may_not_be_split_waits_for_a_whole_slot(self) -> None:
        chain = make_chain(0, window_start=time(18), window_end=time(22))
        blocker(at(12, 7, 19), at(12, 7, 20))
        step = add_step(chain, 120)

        replan(NOW)

        self.assertEqual(parts(step), [(at(12, 7, 20), at(12, 7, 22))])

    def test_no_part_is_shorter_than_the_minimum(self) -> None:
        chain = make_chain(0, window_start=time(18), window_end=time(22))
        blocker(at(12, 7, 18, 20), at(12, 7, 19))  # a 20-minute gap, then 19:00-20:40, then a block
        blocker(at(12, 7, 20, 40), at(12, 7, 22))
        step = add_step(chain, 120, splittable=True, min_part_minutes=30)

        replan(NOW)

        # the 20-minute gap is skipped; 100 minutes are free but 90 are taken so that a 30-minute piece is left
        self.assertEqual(parts(step), [(at(12, 7, 19), at(12, 7, 20, 30)), (at(12, 8, 18), at(12, 8, 18, 30))])

    def test_a_remainder_shorter_than_the_minimum_is_avoided(self) -> None:
        chain = make_chain(0, window_start=time(18), window_end=time(22))
        blocker(at(12, 7, 19, 30), at(12, 7, 20))  # 90 minutes, a block, 60 minutes, a block
        blocker(at(12, 7, 21), at(12, 7, 22))
        step = add_step(chain, 120, splittable=True, min_part_minutes=45)

        replan(NOW)

        self.assertEqual(parts(step), [(at(12, 7, 18), at(12, 7, 19, 15)), (at(12, 7, 20), at(12, 7, 20, 45))])

    def test_the_next_step_follows_the_last_part_after_the_gap(self) -> None:
        chain = evenings(min_gap_minutes=60)
        add_step(chain, 120, splittable=True)
        second = add_step(chain, 30)

        replan(NOW)

        self.assertEqual(parts(second), [(at(12, 15, 19), at(12, 15, 19, 30))])  # Thursday's hour is gone

    def test_parts_never_overlap_what_is_already_taken(self) -> None:
        chain = evenings()
        blocker(at(12, 8, 19), at(12, 8, 19, 30))  # half of Tuesday's hour
        step = add_step(chain, 120, splittable=True, min_part_minutes=30)

        replan(NOW)

        self.assertEqual(
            parts(step),
            [
                (at(12, 8, 19, 30), at(12, 8, 20)),
                (at(12, 10, 19), at(12, 10, 20)),
                (at(12, 15, 19), at(12, 15, 19, 30)),
            ],
        )

    def test_a_step_is_never_cut_into_more_than_the_maximum(self) -> None:
        chain = make_chain(0, window_start=time(19), window_end=time(19, 30))  # a 30-minute gap every day
        fits = add_step(chain, 30 * MAX_PARTS, splittable=True)
        too_many = add_step(chain, 30 * (MAX_PARTS + 1), splittable=True)

        replan(NOW)

        self.assertEqual(len(parts(fits)), MAX_PARTS)
        self.assertEqual(parts(too_many), [])
        too_many.refresh_from_db()
        self.assertTrue(too_many.unplaceable)

    def test_replanning_twice_changes_nothing(self) -> None:
        chain = evenings()
        add_step(chain, 120, splittable=True)

        self.assertEqual(len(replan(NOW)), 1)
        self.assertEqual(replan(NOW), [])

    def test_part_rows_are_reused_so_their_calendar_ids_survive(self) -> None:
        chain = evenings()
        step = add_step(chain, 120, splittable=True)
        replan(NOW)
        first, second = StepPart.objects.filter(step=step).order_by("index")
        StepPart.objects.filter(pk=first.pk).update(google_event_id="evt-1")
        StepPart.objects.filter(pk=second.pk).update(google_event_id="evt-2")

        Step.objects.filter(pk=step.pk).update(pinned_not_before=at(12, 15, 12))  # next week
        replan(NOW)
        self.assertEqual(
            list(StepPart.objects.filter(step=step).order_by("index").values_list("google_event_id", flat=True)),
            ["evt-1", "evt-2"],
        )
        self.assertEqual(parts(step), [(at(12, 15, 19), at(12, 15, 20)), (at(12, 17, 19), at(12, 17, 20))])

        Step.objects.filter(pk=step.pk).update(duration_minutes=60)  # now one part is enough
        replan(NOW)
        self.assertEqual(list(StepPart.objects.filter(step=step).values_list("google_event_id", flat=True)), ["evt-1"])

        Step.objects.filter(pk=step.pk).update(duration_minutes=120)  # and two again
        replan(NOW)
        self.assertEqual(StepPart.objects.filter(step=step).count(), 2)


class SplitProgressTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.chain = evenings()
        self.step = add_step(self.chain, 120, splittable=True)
        self.after = add_step(self.chain, 60)
        replan(NOW)
        self.first, self.second = StepPart.objects.filter(step=self.step).order_by("index")

    def test_finished_parts_stay_and_only_the_rest_is_placed_again(self) -> None:
        editing.set_part_done(self.first, True, at(12, 8, 20))
        # Thursday's part is missed: nobody marks it, and it is Friday
        replan(at(12, 11, 9))

        self.assertEqual(parts(self.step), [(at(12, 8, 19), at(12, 8, 20)), (at(12, 15, 19), at(12, 15, 20))])
        self.assertEqual(parts(self.after), [(at(12, 17, 19), at(12, 17, 20))])

    def test_parts_are_finished_in_order(self) -> None:
        with self.assertRaisesMessage(PlannerError, "earlier parts"):
            editing.set_part_done(self.second, True, at(12, 8, 20))

    def test_the_last_part_finishes_the_step(self) -> None:
        editing.set_part_done(self.first, True, at(12, 8, 20))
        self.step.refresh_from_db()
        self.assertIsNone(self.step.done_at)

        editing.set_part_done(self.second, True, at(12, 10, 20))

        self.step.refresh_from_db()
        self.assertIsNotNone(self.step.done_at)

    def test_a_part_finished_ahead_of_plan_pulls_the_rest_forward(self) -> None:
        before = parts(self.after)

        editing.set_part_done(self.first, True, at(12, 7, 8, 7))  # done on Monday morning instead of Tuesday evening

        self.first.refresh_from_db()
        self.assertEqual((self.first.start, self.first.end), (at(12, 7, 7, 7), at(12, 7, 8, 7)))  # it ended when ticked
        self.assertEqual(parts(self.step)[1], (at(12, 8, 19), at(12, 8, 20)))  # the second part moved up too
        self.assertNotEqual(parts(self.after), before)

    def test_only_the_latest_finished_part_can_be_reopened(self) -> None:
        editing.set_part_done(self.first, True, at(12, 8, 20))
        editing.set_part_done(self.second, True, at(12, 10, 20))

        with self.assertRaisesMessage(PlannerError, "latest finished part"):
            editing.set_part_done(self.first, False)
        editing.set_part_done(self.second, False)

        self.step.refresh_from_db()
        self.assertIsNone(self.step.done_at)
        self.assertIsNone(StepPart.objects.get(pk=self.second.pk).done_at)

    def test_a_part_cannot_be_reopened_once_a_later_step_has_progressed(self) -> None:
        editing.set_part_done(self.first, True, at(12, 8, 20))
        editing.set_part_done(self.second, True, at(12, 10, 20))
        editing.set_done(self.after, True, at(12, 15, 20))

        with self.assertRaisesMessage(PlannerError, "latest finished"):
            editing.set_part_done(self.second, False)

    def test_parts_of_a_later_step_wait_for_the_earlier_steps(self) -> None:
        other = add_step(self.chain, 120, splittable=True)
        replan(NOW)
        part = StepPart.objects.filter(step=other).first()
        assert part is not None

        with self.assertRaisesMessage(PlannerError, "earlier steps"):
            editing.set_part_done(part, True, NOW)

    def test_finishing_the_whole_step_keeps_parts_that_are_over_and_collapses_the_rest(self) -> None:
        editing.set_part_done(self.first, True, at(12, 8, 20))

        editing.set_done(self.step, True, at(12, 9, 8, 3))  # Wednesday: the Thursday part is still ahead

        done = [
            (p.start, p.end, p.done_at is not None) for p in StepPart.objects.filter(step=self.step).order_by("index")
        ]
        self.assertEqual(done, [(at(12, 8, 19), at(12, 8, 20), True), (at(12, 9, 7, 3), at(12, 9, 8, 3), True)])
        self.step.refresh_from_db()
        self.assertIsNotNone(self.step.done_at)

    def test_reopening_a_whole_step_places_its_last_part_again(self) -> None:
        editing.set_done(self.step, True, at(12, 11, 9))  # both parts have passed
        self.assertEqual(self.step.parts.filter(done_at__isnull=False).count(), 2)

        editing.set_done(self.step, False, at(12, 11, 9))

        self.assertEqual(self.step.parts.filter(done_at__isnull=False).count(), 1)
        self.assertEqual(parts(self.step)[1], (at(12, 15, 19), at(12, 15, 20)))


class HorizonTests(FrozenClockMixin, TestCase):
    def test_a_split_step_that_cannot_finish_within_the_horizon_is_unplaceable(self) -> None:
        chain = evenings()  # two free hours in a week
        step = Step.objects.create(series=chain, position=1, title="Big", duration_minutes=300, splittable=True)

        result = plan([chain], [step], [], NOW, horizon=timedelta(days=7))

        self.assertTrue(result.placements[step.pk].unplaceable)
