import random
import sys
from datetime import time, timedelta
from typing import Any
from unittest.mock import patch

from django.test import TestCase, override_settings

from planner.models import Series, Step, StepPart
from planner.services import scheduler as sch
from planner.services import solver
from planner.services.scheduler import plan, replan

from .helpers import NOW, at, make_chain, make_work

LIMITS = sch.Limits(block=timedelta(hours=2), rest_per_hour=15)


def run(optimizer: Any = solver.optimize_band, limits: sch.Limits = sch.NO_LIMITS) -> sch.Plan:
    return plan(
        list(Series.objects.all()),
        list(Step.objects.all()),
        [],
        NOW,
        parts=list(StepPart.objects.all()),
        limits=limits,
        optimizer=optimizer,
    )


def step_at(chain: Series, position: int, result: sch.Plan) -> Any:
    step = Step.objects.get(series=chain, position=position)
    return result.placements[step.pk]


def add_step(chain: Series, minutes: int = 60, **fields: Any) -> Step:
    position = chain.steps.count() + 1
    return Step.objects.create(
        series=chain, position=position, title=f"Step {position}", duration_minutes=minutes, **fields
    )


def one_hour_evenings(**fields: Any) -> Series:
    """An hour a day at 18:00."""
    return make_chain(0, window_start=time(18), window_end=time(19), **fields)


class SolverTests(TestCase):
    def setUp(self) -> None:
        solver._cache.clear()

    def test_a_deadline_beats_priority_when_the_other_chain_has_slack(self) -> None:
        busy = one_hour_evenings(title="Thesis", priority=10)
        add_step(busy)
        add_step(busy)
        urgent = one_hour_evenings(title="Application", priority=1)
        add_step(urgent, deadline=at(12, 8, 19))  # Tuesday 19:00

        greedy = run(None)
        better = run()

        self.assertEqual(len(greedy.late), 1)  # the thesis took Monday and Tuesday
        self.assertEqual(greedy.bands, ["greedy"])
        self.assertEqual(better.late, [])
        self.assertEqual(better.bands, ["cp-sat"])
        # the urgent step fits before its deadline; the thesis, which has slack, ends one day later than before
        self.assertLessEqual(step_at(urgent, 1, better).end, at(12, 8, 19))
        self.assertEqual(step_at(busy, 2, greedy).end, at(12, 8, 19))
        self.assertEqual(step_at(busy, 2, better).end, at(12, 9, 19))

    def test_without_deadlines_the_higher_priority_chain_still_goes_first(self) -> None:
        high = one_hour_evenings(title="High", priority=10)
        low = one_hour_evenings(title="Low", priority=1)
        for chain in (high, low):
            add_step(chain)
            add_step(chain)

        result = run()

        self.assertEqual([step_at(high, n, result).start for n in (1, 2)], [at(12, 7, 18), at(12, 8, 18)])
        self.assertEqual([step_at(low, n, result).start for n in (1, 2)], [at(12, 9, 18), at(12, 10, 18)])

    def test_two_one_hour_gaps_take_a_splittable_two_hour_step(self) -> None:
        chain = make_chain(0, allowed_weekdays="13", window_start=time(19), window_end=time(20))
        step = add_step(chain, 120, splittable=True)

        result = run()

        parts = [(p.start, p.end) for p in result.placements[step.pk].parts]
        self.assertEqual(parts, [(at(12, 8, 19), at(12, 8, 20)), (at(12, 10, 19), at(12, 10, 20))])
        self.assertEqual(result.bands, ["cp-sat"])

    def test_a_step_that_may_not_be_split_stays_unplaceable_and_out_of_the_model(self) -> None:
        chain = make_chain(0, allowed_weekdays="13", window_start=time(19), window_end=time(20))
        step = add_step(chain, 120)

        result = run()

        self.assertTrue(result.placements[step.pk].unplaceable)
        self.assertEqual(result.bands, ["greedy"])  # nothing to optimise

    def test_it_is_split_only_when_that_finishes_sooner(self) -> None:
        chain = make_chain(0, window_start=time(18), window_end=time(22))
        Series.objects.create(
            title="Busy", kind=Series.Kind.SINGLE, priority=90, start=at(12, 7, 19), duration_minutes=60
        )
        sooner = add_step(chain, 120, splittable=True)
        result = run()
        self.assertEqual(len(result.placements[sooner.pk].parts), 2)  # 18-19 and 20-21 beat 20-22

        Series.objects.filter(title="Busy").delete()
        self.assertEqual(len(run().placements[sooner.pk].parts), 1)  # one free slot: no cut

    def test_chains_that_wait_for_each_other_stay_in_order(self) -> None:
        first = one_hour_evenings(title="Theory", priority=1)
        second = one_hour_evenings(title="Practice", priority=10)
        second.depends_on.add(first)
        add_step(first)
        add_step(first)
        add_step(second)

        result = run(dependencies=[(second.pk, first.pk)]) if False else None
        result = plan(
            list(Series.objects.all()),
            list(Step.objects.all()),
            [],
            NOW,
            dependencies=[(second.pk, first.pk)],
            optimizer=solver.optimize_band,
        )

        self.assertEqual([step_at(first, n, result).start for n in (1, 2)], [at(12, 7, 18), at(12, 8, 18)])
        self.assertEqual(step_at(second, 1, result).start, at(12, 9, 18))  # the high-priority chain waits

    def test_rest_after_a_block_is_kept(self) -> None:
        make_work(draining=True)
        chain = make_chain(0, draining=True, window_start=time(18), window_end=time(22))
        add_step(chain)
        add_step(chain)

        result = run(limits=LIMITS)

        self.assertEqual(step_at(chain, 1, result).start, at(12, 7, 18, 30))
        self.assertEqual(step_at(chain, 2, result).start, at(12, 7, 19, 45))  # 19:30 end + 15 minutes
        self.assertEqual(result.bands, ["cp-sat"])

    def test_the_same_input_gives_the_same_plan(self) -> None:
        chain = one_hour_evenings()
        for _ in range(3):
            add_step(chain)

        first = [p.start for p in run().placements.values()]
        solver._cache.clear()
        second = [p.start for p in run().placements.values()]

        self.assertEqual(first, second)

    def test_equal_problems_are_solved_once(self) -> None:
        chain = one_hour_evenings()
        add_step(chain)

        with patch.object(solver, "_Model", wraps=solver._Model) as model:
            run()
            run()

        self.assertEqual(model.call_count, 1)

    def test_a_fixed_event_between_two_priorities_splits_the_bands(self) -> None:
        one_hour_evenings(title="A", priority=50)
        Series.objects.create(
            title="Gym", kind=Series.Kind.SINGLE, priority=30, start=at(12, 7, 18), duration_minutes=60
        )
        one_hour_evenings(title="B", priority=10)
        for chain in Series.objects.filter(kind=Series.Kind.CHAIN):
            add_step(chain)

        self.assertEqual(run().bands, ["cp-sat", "cp-sat"])


class FallbackTests(TestCase):
    def setUp(self) -> None:
        solver._cache.clear()
        self.chain = one_hour_evenings()
        add_step(self.chain)
        add_step(self.chain)

    def greedy_starts(self) -> list[Any]:
        return [p.start for p in run(None).placements.values()]

    def test_a_proposal_that_breaks_a_rule_is_not_used(self) -> None:
        def overlapping(problem: sch.BandProblem) -> sch.Proposal:
            return {m.step.pk: [(at(12, 7, 18), at(12, 7, 19))] for m in problem.steps[self.chain.pk]}

        with self.assertLogs("planner.services.scheduler", "WARNING"):
            result = run(overlapping)

        self.assertEqual(result.bands, ["greedy"])
        self.assertEqual([p.start for p in result.placements.values()], self.greedy_starts())

    def test_an_optimizer_that_raises_is_ignored(self) -> None:
        def broken(problem: sch.BandProblem) -> sch.Proposal:
            raise RuntimeError("boom")

        with self.assertLogs("planner.services.scheduler", "ERROR"):
            result = run(broken)

        self.assertEqual(result.bands, ["greedy"])

    def test_no_answer_keeps_the_greedy_plan(self) -> None:
        self.assertEqual(run(lambda problem: None).bands, ["greedy"])

    def test_a_worse_proposal_is_not_used(self) -> None:
        def later(problem: sch.BandProblem) -> sch.Proposal:
            return {
                m.step.pk: [(at(12, 10 + number, 18), at(12, 10 + number, 19))]
                for number, m in enumerate(problem.steps[self.chain.pk])
            }

        result = run(later)

        self.assertEqual(result.bands, ["greedy"])

    def test_missing_ortools_falls_back(self) -> None:
        with (
            patch.dict(sys.modules, {"ortools.sat.python": None}),
            self.assertLogs("planner.services.solver", "WARNING"),
        ):
            result = run()

        self.assertEqual(result.bands, ["greedy"])

    def test_a_band_that_is_too_large_is_left_to_greedy(self) -> None:
        with patch.object(solver, "MAX_STEPS", 1), self.assertLogs("planner.services.solver", "WARNING"):
            result = run()

        self.assertEqual(result.bands, ["greedy"])

    @override_settings(PLANNER_SOLVER="greedy")
    def test_the_solver_can_be_switched_off(self) -> None:
        replan(NOW)
        snapshot, result = sch.current(NOW)

        self.assertEqual(result.bands, ["greedy"])
        self.assertTrue(all(s.start is not None for s in snapshot.steps))


class ValidatorTests(TestCase):
    def setUp(self) -> None:
        solver._cache.clear()
        self.chain = one_hour_evenings(draining=True)
        self.first, self.second = add_step(self.chain), add_step(self.chain)
        captured: list[sch.BandProblem] = []

        def spy(problem: sch.BandProblem) -> None:
            captured.append(problem)

        run(spy, limits=LIMITS)
        self.problem = captured[0]
        proposal = solver.optimize_band(self.problem)
        assert proposal is not None
        self.good = proposal

    def errors(self, proposal: sch.Proposal) -> list[str]:
        return sch._violations(self.problem, proposal)

    def test_the_solvers_answer_is_valid(self) -> None:
        self.assertEqual(self.errors(self.good), [])
        self.assertEqual(self.good[self.first.pk], [(at(12, 7, 18), at(12, 7, 19))])

    def test_overlaps_are_caught(self) -> None:
        bad = {**self.good, self.second.pk: self.good[self.first.pk]}
        self.assertIn("two steps overlap", self.errors(bad))

    def test_the_rest_after_a_block_is_checked(self) -> None:
        bad = {**self.good, self.second.pk: [(at(12, 7, 19), at(12, 7, 20))]}  # right after, but not far enough
        self.assertTrue(self.errors(bad))

    def test_outside_the_window_is_caught(self) -> None:
        bad = {**self.good, self.first.pk: [(at(12, 7, 10), at(12, 7, 11))]}
        self.assertTrue(any("window" in e for e in self.errors(bad)))

    def test_off_the_grid_and_wrong_length_are_caught(self) -> None:
        start = self.good[self.second.pk][0][0]
        off = {**self.good, self.second.pk: [(start + timedelta(minutes=1), start + timedelta(minutes=61))]}
        short = {**self.good, self.second.pk: [(start, start + timedelta(minutes=30))]}
        self.assertTrue(any("grid" in e for e in self.errors(off)))
        self.assertTrue(any("total length" in e for e in self.errors(short)))

    def test_a_missing_step_is_caught(self) -> None:
        self.assertTrue(any("no parts" in e for e in self.errors({self.first.pk: self.good[self.first.pk]})))

    def test_starting_before_the_previous_step_ends_is_caught(self) -> None:
        swapped = {self.first.pk: self.good[self.second.pk], self.second.pk: self.good[self.first.pk]}
        self.assertTrue(any("previous step" in e for e in self.errors(swapped)))


class RandomScenarioTests(TestCase):
    """The solver may only ever improve on the greedy plan, and what it returns must be valid."""

    def scenario(self, seed: int) -> None:
        rng = random.Random(seed)
        if rng.random() < 0.5:
            make_work(draining=rng.random() < 0.5)
        for number in range(rng.randint(1, 3)):
            chain = make_chain(
                0,
                title=f"Chain {number}",
                priority=rng.choice([1, 5, 10]),
                draining=rng.random() < 0.4,
                allowed_weekdays=rng.choice(["0123456", "02", "1356", "0123456"]),
                window_start=time(rng.choice([8, 12, 18])),
                window_end=time(22),
                min_gap_minutes=rng.choice([0, 0, 30]),
            )
            for _ in range(rng.randint(1, 4)):
                add_step(
                    chain,
                    rng.choice([30, 45, 60, 90, 120]),
                    splittable=rng.random() < 0.4,
                    min_part_minutes=rng.choice([30, 45]),
                    deadline=at(12, 7 + rng.randint(0, 12), 22) if rng.random() < 0.4 else None,
                )

    def test_never_worse_than_greedy_and_always_valid(self) -> None:
        for seed in range(25):
            with self.subTest(seed=seed):
                Series.objects.all().delete()
                solver._cache.clear()
                self.scenario(seed)
                greedy = run(None, LIMITS)
                better = run(solver.optimize_band, LIMITS)

                band = [
                    s
                    for s in sorted(Series.objects.all(), key=lambda s: (-s.priority, s.created_at, s.pk))
                    if s.kind == "chain"
                ]
                by_series = {s.pk: list(Step.objects.filter(series=s).order_by("position")) for s in band}
                self.assertLessEqual(sch._objective(band, by_series, better), sch._objective(band, by_series, greedy))
                taken = sorted((o.start, o.end) for o in better.occurrences if not o.suppressed)
                for (_, end), (start, _) in zip(taken, taken[1:], strict=False):
                    self.assertLessEqual(end, start)
