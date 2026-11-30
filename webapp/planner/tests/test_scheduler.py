from datetime import time, timedelta

from django.core.exceptions import ValidationError
from django.test import TestCase

from planner.models import Series, Skip, Step
from planner.services.scheduler import plan, replan

from .helpers import at, make_chain, make_plan, make_work, step_starts

NOW = at(12, 7, 7)  # Monday morning, before work


def local_days(plan_result, series, suppressed=None):  # noqa: ANN001, ANN201
    return [
        o.start.astimezone(at(1, 1).tzinfo).date()
        for o in plan_result.occurrences
        if o.series == series and (suppressed is None or o.suppressed == suppressed)
    ]


class OccurrenceTests(TestCase):
    def test_higher_priority_suppresses_lower_where_they_overlap(self) -> None:
        work = make_work()
        Series.objects.create(
            title="Vacation",
            kind=Series.Kind.RECURRING,
            priority=100,
            start=at(12, 9),
            duration_minutes=24 * 60,
            rrule="FREQ=DAILY",
            until=at(12, 10),
        )

        result = make_plan(NOW)

        suppressed = {d.day for d in local_days(result, work, suppressed=True)}
        free = {d.day for d in local_days(result, work, suppressed=False)}
        self.assertEqual(suppressed, {9, 10})
        self.assertTrue({7, 8, 11} <= free)

    def test_an_unbound_stream_runs_through_the_horizon(self) -> None:
        work = make_work()

        days = local_days(make_plan(NOW), work)

        self.assertGreater(len(days), 250)
        self.assertGreater(max(days), (NOW + timedelta(days=360)).date())

    def test_a_bound_stream_stops_at_until(self) -> None:
        series = make_work(until=at(12, 11, 9))

        days = local_days(make_plan(NOW), series)

        self.assertEqual([d.day for d in days], [7, 8, 9, 10, 11])

    def test_a_moved_occurrence_is_held_at_its_new_time_only_once(self) -> None:
        therapy = Series.objects.create(
            title="Therapy",
            kind=Series.Kind.RECURRING,
            priority=20,
            start=at(12, 8, 17),
            duration_minutes=50,
            rrule="FREQ=WEEKLY;BYDAY=TU",
        )
        change = Skip.objects.create(series=therapy, original_start=at(12, 8, 17), moved_to=at(12, 11, 11))

        result = make_plan(NOW)

        mine = [o for o in result.occurrences if o.series == therapy][:3]
        self.assertEqual([o.start for o in mine], [at(12, 11, 11), at(12, 15, 17), at(12, 22, 17)])
        self.assertEqual(mine[0].end, at(12, 11, 11, 50))  # same length
        self.assertEqual((mine[0].moved_from, mine[0].skip_pk), (at(12, 8, 17), change.pk))
        self.assertIsNone(mine[1].moved_from)

    def test_a_moved_occurrence_wins_at_its_new_time_whatever_the_priority(self) -> None:
        therapy = Series.objects.create(
            title="Therapy",
            kind=Series.Kind.RECURRING,
            priority=20,
            start=at(12, 8, 17),
            duration_minutes=50,
            rrule="FREQ=WEEKLY;BYDAY=TU",
        )
        Series.objects.create(
            title="Trip", kind=Series.Kind.SINGLE, priority=90, start=at(12, 11, 10), duration_minutes=180
        )
        Skip.objects.create(series=therapy, original_start=at(12, 8, 17), moved_to=at(12, 11, 11))

        occurrences = make_plan(NOW).occurrences
        first = next(o for o in occurrences if o.series == therapy)
        trip = next(o for o in occurrences if o.series.title == "Trip")

        self.assertFalse(first.suppressed)
        self.assertTrue(first.manual)
        self.assertTrue(trip.suppressed)  # what you placed by hand overrides it
        self.assertEqual(trip.why, "overridden by Therapy")

    def test_a_skipped_occurrence_is_dropped(self) -> None:
        work = make_work(until=at(12, 9, 9))
        Skip.objects.create(series=work, original_start=at(12, 8, 9))

        self.assertEqual([d.day for d in local_days(make_plan(NOW), work)], [7, 9])

    def test_a_tie_goes_to_the_older_series(self) -> None:
        first = Series.objects.create(
            title="A", kind=Series.Kind.SINGLE, priority=5, start=at(12, 8, 10), duration_minutes=60
        )
        second = Series.objects.create(
            title="B", kind=Series.Kind.SINGLE, priority=5, start=at(12, 8, 10), duration_minutes=60
        )

        result = make_plan(NOW)

        outcome = {o.series: o.suppressed for o in result.occurrences}
        self.assertEqual(outcome, {first: False, second: True})

    def test_an_occurrence_keeps_its_wall_clock_hour_across_daylight_saving(self) -> None:
        # Amsterdam moves to summer time on 2026-03-29
        series = Series.objects.create(
            title="Gym",
            kind=Series.Kind.RECURRING,
            start=at(3, 23, 9),
            duration_minutes=60,
            rrule="FREQ=WEEKLY",
        )

        result = plan([series], [], [], at(3, 23, 0), horizon=timedelta(days=14))

        hours = {o.start.astimezone(at(1, 1).tzinfo).hour for o in result.occurrences}
        offsets = {o.start.hour for o in result.occurrences}
        self.assertEqual(hours, {9})
        self.assertEqual(offsets, {8, 7})  # 09:00 is 08:00 UTC before the change, 07:00 after

    def test_an_invalid_rule_gives_no_occurrences(self) -> None:
        series = make_work(rrule="NOT A RULE")

        with self.assertLogs("planner.services.scheduler", "WARNING"):
            self.assertEqual(make_plan(NOW).occurrences, [])
        with self.assertRaises(ValidationError):
            series.full_clean()


class ChainTests(TestCase):
    def test_steps_avoid_busy_time(self) -> None:
        make_work()
        chain = make_chain(2, window_start=time(8), window_end=time(22))

        result = make_plan(NOW)

        starts = [o.start for o in result.occurrences if o.series == chain]
        self.assertEqual(starts, [at(12, 7, 8), at(12, 7, 18)])  # the second waits for work to end

    def test_steps_stay_inside_weekdays_and_window(self) -> None:
        chain = make_chain(3, allowed_weekdays="56", window_start=time(10), window_end=time(12))

        replan(NOW)

        self.assertEqual(step_starts(chain), [at(12, 12, 10), at(12, 12, 11), at(12, 13, 10)])  # Sat, Sat, Sun

    def test_min_gap_is_respected(self) -> None:
        chain = make_chain(3, min_gap_minutes=60)

        replan(NOW)

        self.assertEqual(step_starts(chain), [at(12, 7, 18), at(12, 7, 20), at(12, 8, 18)])

    def test_not_before_delays_the_start(self) -> None:
        chain = make_chain(1, not_before=at(12, 20, 12))

        replan(NOW)

        self.assertEqual(step_starts(chain), [at(12, 20, 18)])

    def test_steps_keep_their_order_around_obstacles(self) -> None:
        make_work()
        Series.objects.create(
            title="Dinner", kind=Series.Kind.SINGLE, priority=80, start=at(12, 7, 19), duration_minutes=90
        )
        chain = make_chain(5, window_start=time(8), window_end=time(23))

        replan(NOW)

        starts = step_starts(chain)
        self.assertEqual(starts, sorted(starts))
        self.assertEqual(len(set(starts)), 5)

    def test_pinning_a_step_moves_it_and_its_tail(self) -> None:
        chain = make_chain(4)
        replan(NOW)
        before = step_starts(chain)

        Step.objects.filter(series=chain, position=2).update(pinned_not_before=at(12, 10, 12))
        replan(NOW)
        after = step_starts(chain)

        self.assertEqual(after[0], before[0])  # the head stays
        self.assertEqual(after[1:], [at(12, 10, 18), at(12, 10, 19), at(12, 10, 20)])

    def test_clearing_the_pin_pulls_the_tail_back(self) -> None:
        chain = make_chain(3)
        replan(NOW)
        original = step_starts(chain)
        Step.objects.filter(series=chain, position=2).update(pinned_not_before=at(12, 10, 12))
        replan(NOW)

        Step.objects.filter(series=chain, position=2).update(pinned_not_before=None)
        replan(NOW)

        self.assertEqual(step_starts(chain), original)

    def test_a_missed_step_is_placed_again_from_now_and_done_steps_stay(self) -> None:
        chain = make_chain(3)
        replan(NOW)
        first, second, third = Step.objects.filter(series=chain).order_by("position")
        Step.objects.filter(pk=first.pk).update(done_at=first.end)
        later = at(12, 8, 12)  # step 2 (Mon 19:00) has passed without being done

        replan(later)

        first.refresh_from_db()
        second.refresh_from_db()
        third.refresh_from_db()
        self.assertEqual(first.start, at(12, 7, 18))
        self.assertEqual((second.start, third.start), (at(12, 8, 18), at(12, 8, 19)))

    def test_replanning_twice_changes_nothing(self) -> None:
        make_chain(3)

        self.assertEqual(len(replan(NOW)), 3)
        self.assertEqual(replan(NOW), [])

    def test_steps_that_fit_nowhere_are_flagged_with_their_tail(self) -> None:
        chain = make_chain(3, minutes=60, window_start=time(18), window_end=time(19))
        Step.objects.filter(series=chain, position=2).update(duration_minutes=120)  # never fits in an hour

        replan(NOW)

        steps = list(Step.objects.filter(series=chain).order_by("position"))
        self.assertEqual([s.unplaceable for s in steps], [False, True, True])
        self.assertEqual([s.start for s in steps[1:]], [None, None])
        self.assertEqual(len(make_plan(NOW).unplaceable), 2)

    def test_a_done_step_without_a_time_is_ignored(self) -> None:
        chain = make_chain(2)
        Step.objects.filter(series=chain, position=1).update(done_at=NOW)

        replan(NOW)

        self.assertEqual(step_starts(chain), [None, at(12, 7, 18)])

    def test_a_higher_priority_event_pushes_the_chain(self) -> None:
        chain = make_chain(1)
        replan(NOW)
        self.assertEqual(step_starts(chain), [at(12, 7, 18)])

        Series.objects.create(
            title="Concert", kind=Series.Kind.SINGLE, priority=90, start=at(12, 7, 18), duration_minutes=120
        )
        replan(NOW)

        self.assertEqual(step_starts(chain), [at(12, 7, 20)])


class ModelTests(TestCase):
    def test_a_recurring_event_needs_a_rule_and_a_start(self) -> None:
        with self.assertRaises(ValidationError):
            Series(title="x", kind=Series.Kind.RECURRING, start=at(12, 7), duration_minutes=60).full_clean()
        with self.assertRaises(ValidationError):
            Series(title="x", kind=Series.Kind.SINGLE).full_clean()

    def test_the_window_must_fit_in_one_day(self) -> None:
        with self.assertRaises(ValidationError):
            Series(title="x", kind=Series.Kind.CHAIN, window_start=time(20), window_end=time(8)).full_clean()

    def test_steps_belong_to_chains(self) -> None:
        work = make_work()

        with self.assertRaises(ValidationError):
            Step(series=work, position=1, title="x").full_clean()

    def test_strings(self) -> None:
        chain = make_chain(1)
        step = chain.steps.get()
        skip = Skip.objects.create(series=chain, original_start=at(12, 7, 18))

        self.assertEqual(str(chain), "Driving theory")
        self.assertEqual(str(step), "Driving theory #1: Step 1")
        self.assertIn("skipped 2026-12-07", str(skip))
