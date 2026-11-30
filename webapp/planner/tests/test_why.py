from datetime import timedelta

from django.test import TestCase

from planner.models import Series, Step
from planner.services.scheduler import Limits, Plan

from .helpers import at, make_chain, make_work
from .test_history import add_part, add_step, open_day_chain, run

LIMITS = Limits(block=timedelta(hours=2), daily=timedelta(hours=5), rest_per_hour=15)


def why(result: Plan, step: Step, part: int = 0) -> str:
    return str(result.placements[step.pk].parts[part].why)


class BindingBoundTests(TestCase):
    def test_the_first_step_starts_at_the_first_free_time(self) -> None:
        chain = open_day_chain()
        step = add_step(chain)

        self.assertEqual(why(run(at(12, 7, 8)), step), "the first free time from now")

    def test_a_later_step_follows_the_previous_one_with_its_break(self) -> None:
        chain = open_day_chain(min_gap_minutes=30)
        add_step(chain)
        second = add_step(chain)

        self.assertEqual(why(run(at(12, 7, 8)), second), "right after step 1 + 30 min break")

    def test_without_a_break_it_just_follows(self) -> None:
        chain = open_day_chain()
        add_step(chain)
        second = add_step(chain)

        self.assertEqual(why(run(at(12, 7, 8)), second), "right after step 1")

    def test_a_move_a_start_date_and_a_dependency_name_themselves(self) -> None:
        theory = open_day_chain(title="Theory", priority=20)
        add_step(theory)
        chain = open_day_chain(priority=10, not_before=at(12, 8, 9))
        moved = add_step(chain, pinned_not_before=at(12, 9, 9))
        chain.depends_on.add(theory)
        other = open_day_chain(title="Other", priority=5)
        dated = add_step(other, not_before=at(12, 10, 9))
        waiting = open_day_chain(title="Waiting", priority=4)
        waiting.depends_on.add(theory)
        after = add_step(waiting)

        result = run(at(12, 7, 8))

        self.assertEqual(why(result, moved), "you moved it: not before Wed 9 Dec 09:00")
        self.assertEqual(why(result, dated), "the step is not before Thu 10 Dec 09:00")
        self.assertEqual(why(result, after), "it waits for Theory")

    def test_a_chain_start_date_names_itself(self) -> None:
        chain = open_day_chain(not_before=at(12, 8, 9))
        step = add_step(chain)

        self.assertEqual(why(run(at(12, 7, 8)), step), "the chain starts Tue 8 Dec 09:00")


class PushedLaterTests(TestCase):
    def test_something_of_higher_priority_in_the_way_is_named(self) -> None:
        Series.objects.create(
            title="Meeting", kind=Series.Kind.SINGLE, priority=90, start=at(12, 7, 8), duration_minutes=60
        )
        chain = open_day_chain()
        step = add_step(chain)

        self.assertEqual(why(run(at(12, 7, 8)), step), "Meeting until 09:00")

    def test_the_window_that_has_not_opened_is_named(self) -> None:
        chain = make_chain(0)  # 18:00-22:00
        step = add_step(chain)

        self.assertEqual(why(run(at(12, 7, 8)), step), "this chain's window opens at 18:00")

    def test_a_day_that_is_not_allowed_is_named(self) -> None:
        chain = open_day_chain(allowed_weekdays="1")  # Tuesdays only
        step = add_step(chain)

        self.assertEqual(why(run(at(12, 7, 8)), step), "Monday is not one of this chain's days")

    def test_work_and_its_rest_are_named(self) -> None:
        make_work(draining=True)  # 09:00-18:00
        chain = open_day_chain(draining=True)
        step = add_step(chain)

        self.assertEqual(why(run(at(12, 7, 10), LIMITS), step), "Work until 18:00, then 30 min rest")

    def test_rest_after_a_block_is_named(self) -> None:
        chain = open_day_chain(draining=True)
        add_step(chain)
        other = open_day_chain(title="Other", draining=True, priority=1, not_before=at(12, 7, 9))
        later = add_step(other)

        result = run(at(12, 7, 8), LIMITS)

        self.assertEqual(why(result, later), "resting after Driving theory until 09:15")

    def test_a_full_daily_budget_is_named(self) -> None:
        chain = open_day_chain(draining=True)
        steps = [add_step(chain, 120) for _ in range(3)]

        result = run(at(12, 7, 8), LIMITS)

        self.assertEqual(why(result, steps[2]), "Mon has no room left in the 300 min daily budget")

    def test_the_spread_share_is_named(self) -> None:
        chain = open_day_chain(spread=True, deadline=at(12, 17))
        steps = [add_step(chain) for _ in range(3)]

        result = run(at(12, 7, 8))

        self.assertEqual(why(result, steps[1]), "spread evenly: Mon already has its share")

    def test_a_gap_that_is_too_short_falls_back_to_the_first_free_stretch(self) -> None:
        Series.objects.create(
            title="Call", kind=Series.Kind.SINGLE, priority=90, start=at(12, 7, 8, 30), duration_minutes=30
        )
        chain = open_day_chain()
        step = add_step(chain, 60)  # 08:00-08:30 is only half an hour

        self.assertEqual(why(run(at(12, 7, 8)), step), "the first free stretch of 60 min")

    def test_the_later_parts_of_a_split_step_say_nothing_more(self) -> None:
        Series.objects.create(
            title="Call", kind=Series.Kind.SINGLE, priority=90, start=at(12, 7, 9), duration_minutes=60
        )
        chain = open_day_chain()
        step = add_step(chain, 120, splittable=True, min_part_minutes=30)

        result = run(at(12, 7, 8))

        self.assertEqual(len(result.placements[step.pk].parts), 2)
        self.assertEqual(why(result, step, 1), "")  # it just follows the free time after the first part


class HeldTests(TestCase):
    def test_committed_under_way_and_frozen_parts_say_so(self) -> None:
        chain = open_day_chain()
        first, second, third = (add_step(chain) for _ in range(3))
        add_part(first, 0, at(12, 7, 9), at(12, 7, 10)).__class__.objects.filter(step=first).update(committed=True)
        add_part(second, 0, at(12, 7, 10), at(12, 7, 11))
        add_part(third, 0, at(12, 7, 11), at(12, 7, 12))

        committed = run(at(12, 7, 8))
        under_way = run(at(12, 7, 9, 30))
        frozen = run(at(12, 7, 9, 30), Limits(freeze=timedelta(hours=12)))

        self.assertIn("manually moved", why(committed, first))
        self.assertIn("manually moved", why(under_way, first))
        self.assertIn("frozen: it starts within the next 12 h", why(frozen, second))
        self.assertNotIn("frozen", why(under_way, third))
