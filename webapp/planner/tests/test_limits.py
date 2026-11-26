import random
from collections import defaultdict
from datetime import date, time, timedelta
from typing import Any

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from planner.models import Series, Step, StepPart
from planner.services import scheduler as sch
from planner.services import solver
from planner.services.scheduler import Limits, effective_recovery_minutes, plan, replan

from .helpers import NOW, at, make_chain, make_work

RECOVERY = timedelta(minutes=30)
LIMITS = Limits(block=timedelta(hours=2), daily=timedelta(hours=5))


def run(optimizer: Any = None, limits: Limits = LIMITS, recovery: timedelta = RECOVERY, **kwargs: Any) -> sch.Plan:
    return plan(
        list(Series.objects.all()),
        list(Step.objects.all()),
        [],
        NOW,
        parts=list(StepPart.objects.all()),
        recovery=recovery,
        optimizer=optimizer,
        limits=limits,
        **kwargs,
    )


def learning(steps: int = 0, **fields: Any) -> Series:
    """A draining chain that may use the whole day."""
    values: dict[str, Any] = {"draining": True, "window_start": time(8), "window_end": time(22), **fields}
    return make_chain(steps, **values)


def add_step(chain: Series, minutes: int, **fields: Any) -> Step:
    position = chain.steps.count() + 1
    return Step.objects.create(
        series=chain, position=position, title=f"Step {position}", duration_minutes=minutes, **fields
    )


def parts_of(result: sch.Plan, step: Step) -> list[tuple[Any, Any]]:
    return [(p.start, p.end) for p in result.placements[step.pk].parts]


def daily_totals(result: sch.Plan, series: Series) -> dict[date, timedelta]:
    totals: dict[date, timedelta] = defaultdict(timedelta)
    for occurrence in result.occurrences:
        if occurrence.series == series and not occurrence.suppressed:
            totals[occurrence.start.astimezone(at(1, 1).tzinfo).date()] += occurrence.end - occurrence.start
    return totals


class BothPlanners(TestCase):
    """Each rule must hold for the greedy planner and for the solver."""

    optimizers = (None, solver.optimize_band)

    def setUp(self) -> None:
        solver._cache.clear()

    def each(self) -> Any:
        for optimizer in self.optimizers:
            with self.subTest(planner="greedy" if optimizer is None else "cp-sat"):
                yield optimizer


class BlockLimitTests(BothPlanners):
    def test_a_long_step_that_may_be_split_is_cut_into_blocks_within_the_limit(self) -> None:
        chain = learning()
        step = add_step(chain, 300, splittable=True, min_part_minutes=30)
        for optimizer in self.each():
            result = run(optimizer)

            parts = parts_of(result, step)
            self.assertGreaterEqual(len(parts), 3)
            self.assertTrue(all(end - start <= timedelta(hours=2) for start, end in parts))
            self.assertEqual(sum((e - s for s, e in parts), timedelta()), timedelta(minutes=300))
            for (_, end), (start, _) in zip(parts, parts[1:], strict=False):
                self.assertGreaterEqual(start - end, RECOVERY)

    def test_a_long_step_that_may_not_be_split_is_flagged_with_the_reason(self) -> None:
        chain = learning()
        step = add_step(chain, 300)
        after = add_step(chain, 60)
        for optimizer in self.each():
            result = run(optimizer)

            placement = result.placements[step.pk]
            self.assertTrue(placement.unplaceable)
            self.assertIn("120-minute limit", placement.reason)
            self.assertTrue(result.placements[after.pk].unplaceable)  # nothing runs ahead of it
            self.assertEqual(result.placements[after.pk].reason, "")

    def test_only_draining_chains_are_limited(self) -> None:
        chain = make_chain(0, window_start=time(8), window_end=time(22))  # not draining
        step = add_step(chain, 300)

        self.assertEqual(len(parts_of(run(), step)), 1)

    def test_without_a_block_limit_nothing_changes(self) -> None:
        chain = learning()
        step = add_step(chain, 300)

        result = run(limits=Limits(daily=timedelta(hours=8)))

        self.assertEqual(len(parts_of(result, step)), 1)


class DailyLimitTests(BothPlanners):
    def test_the_day_is_full_after_five_hours_and_the_rest_moves_on(self) -> None:
        chain = learning()
        steps = [add_step(chain, 120) for _ in range(4)]
        for optimizer in self.each():
            result = run(optimizer)

            totals = daily_totals(result, chain)
            self.assertTrue(all(total <= timedelta(hours=5) for total in totals.values()))
            self.assertEqual(parts_of(result, steps[2])[0][0], at(12, 8, 8))  # the third 2-hour step waits for Tuesday

    def test_work_does_not_use_up_the_budget(self) -> None:
        make_work(draining=True)  # 09:00-18:00, draining, fixed
        chain = learning(window_start=time(18))
        step = add_step(chain, 120)

        for optimizer in self.each():
            self.assertEqual(
                parts_of(run(optimizer, limits=Limits(daily=timedelta(hours=2))), step)[0][0], at(12, 7, 18, 30)
            )

    def test_finished_work_counts_towards_the_day(self) -> None:
        chain = learning()
        first, second, third = (add_step(chain, 120) for _ in range(3))
        for number, step in enumerate((first, second)):
            start = at(12, 7, 8 + 2 * number, 30 * number)
            Step.objects.filter(pk=step.pk).update(done_at=start, start=start, end=start + timedelta(hours=2))
            StepPart.objects.create(step=step, index=0, start=start, end=start + timedelta(hours=2), done_at=start)

        for optimizer in self.each():
            result = run(optimizer)

            self.assertEqual(parts_of(result, third)[0][0], at(12, 8, 8))  # 4 h done on Monday, 2 more would be 6

    def test_a_splittable_step_fills_the_day_and_continues_the_next(self) -> None:
        chain = learning()
        step = add_step(chain, 420, splittable=True, min_part_minutes=30)  # 7 h
        for optimizer in self.each():
            totals = daily_totals(run(optimizer), chain)

            self.assertEqual(totals[date(2026, 12, 7)], timedelta(hours=5))
            self.assertEqual(totals[date(2026, 12, 8)], timedelta(hours=2))
        self.assertTrue(step.splittable)


class SettingsTests(TestCase):
    def test_a_full_block_earns_rest_at_the_configured_rate(self) -> None:
        self.assertEqual(effective_recovery_minutes(), 30)  # 15 min per hour of a 2 h block
        with override_settings(PLANNER_REST_MINUTES_PER_HOUR=30):
            self.assertEqual(effective_recovery_minutes(), 60)
        with override_settings(PLANNER_MAX_BLOCK_MINUTES=0, PLANNER_REST_MINUTES_PER_HOUR=30):
            self.assertEqual(effective_recovery_minutes(), 30)  # no block limit: only the minimum

    def test_the_limits_come_from_the_settings(self) -> None:
        chain = learning()
        step = add_step(chain, 120, splittable=True, min_part_minutes=30)
        with override_settings(PLANNER_MAX_BLOCK_MINUTES=60, PLANNER_REST_MINUTES_PER_HOUR=0):
            replan(NOW)
            self.assertEqual(sch.current(NOW)[1].placements[step.pk].parts[0].end - at(12, 7, 8), timedelta(hours=1))
            self.assertEqual(StepPart.objects.filter(step=step).count(), 2)
        with override_settings(PLANNER_MAX_BLOCK_MINUTES=0, PLANNER_MAX_DAILY_MINUTES=0):
            replan(NOW)
            self.assertEqual(StepPart.objects.filter(step=step).count(), 1)


class ValidatorLimitTests(TestCase):
    def setUp(self) -> None:
        solver._cache.clear()
        self.chain = learning()
        self.step = add_step(self.chain, 120, splittable=True)
        captured: list[sch.BandProblem] = []
        run(captured.append)
        self.problem = captured[0]
        proposal = solver.optimize_band(self.problem)
        assert proposal is not None
        self.good = proposal

    def test_the_solver_answer_is_valid(self) -> None:
        self.assertEqual(sch._violations(self.problem, self.good), [])

    def test_a_block_over_the_limit_is_caught(self) -> None:
        start = self.good[self.step.pk][0][0]
        bad = {self.step.pk: [(start, start + timedelta(minutes=125))]}

        self.assertTrue(any("longer than the limit" in e for e in sch._violations(self.problem, bad)))

    def test_a_day_over_the_limit_is_caught(self) -> None:
        longer = add_step(self.chain, 240, splittable=True)
        captured: list[sch.BandProblem] = []
        run(captured.append)
        problem = captured[0]
        proposal = {
            self.step.pk: [(at(12, 7, 8), at(12, 7, 10))],
            longer.pk: [(at(12, 7, 10, 30), at(12, 7, 12, 30)), (at(12, 7, 13), at(12, 7, 15))],
        }  # 2 h + 4 h = 6 h on one day

        self.assertTrue(any("daily limit" in e for e in sch._violations(problem, proposal)))


class RandomLimitTests(TestCase):
    def scenario(self, seed: int) -> None:
        rng = random.Random(seed)
        if rng.random() < 0.5:
            make_work(draining=True)
        for number in range(rng.randint(1, 3)):
            chain = learning(
                title=f"Chain {number}",
                priority=rng.choice([1, 5, 10]),
                allowed_weekdays=rng.choice(["0123456", "135", "0123456"]),
                window_start=time(rng.choice([8, 12, 18])),
            )
            for _ in range(rng.randint(1, 4)):
                add_step(
                    chain,
                    rng.choice([30, 60, 90, 120, 180, 240]),
                    splittable=rng.random() < 0.6,
                    min_part_minutes=rng.choice([30, 45]),
                    deadline=at(12, 7 + rng.randint(0, 10), 22) if rng.random() < 0.4 else None,
                )

    def test_limits_always_hold_and_the_solver_is_never_worse(self) -> None:
        for seed in range(20):
            with self.subTest(seed=seed):
                Series.objects.all().delete()
                solver._cache.clear()
                self.scenario(seed)
                greedy = run(None)
                better = run(solver.optimize_band)

                for result in (greedy, better):
                    for chain in Series.objects.filter(kind=Series.Kind.CHAIN):
                        for total in daily_totals(result, chain).values():
                            self.assertLessEqual(total, timedelta(hours=5))
                        for occurrence in result.occurrences:
                            if occurrence.series == chain:
                                self.assertLessEqual(occurrence.end - occurrence.start, timedelta(hours=2))
                band = sorted(
                    Series.objects.filter(kind=Series.Kind.CHAIN), key=lambda s: (-s.priority, s.created_at, s.pk)
                )
                by_series = {s.pk: list(Step.objects.filter(series=s).order_by("position")) for s in band}
                self.assertLessEqual(sch._objective(band, by_series, better), sch._objective(band, by_series, greedy))


class LimitPageTests(TestCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_user("u", password="p"))

    def test_the_pages_say_why_a_step_cannot_be_placed(self) -> None:
        chain = learning(title="Driving")
        step = add_step(chain, 600)  # 10 hours, may not be split
        replan()

        agenda = self.client.get(reverse("planner:agenda"))
        detail = self.client.get(reverse("planner:series_detail", args=[chain.pk]))

        self.assertContains(agenda, "cannot be placed")
        self.assertContains(agenda, "120-minute limit")
        self.assertContains(detail, "120-minute limit")
        step.refresh_from_db()
        self.assertTrue(step.unplaceable)
