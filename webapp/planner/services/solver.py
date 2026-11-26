"""Places a band of chains with OR-Tools CP-SAT.

The greedy planner (`scheduler.py`) already placed the band, so the solver knows a feasible plan and how far
in the future it is worth looking. It models the same rules, then improves on that plan with these goals,
each one fixed before the next is optimised:

1. as few late steps as possible (a late step of a higher-priority chain counts more);
2. each chain's end as early as possible, chains in priority order;
3. everything's end as early as possible;
4. as few pieces as possible (a step is split only when that finishes it sooner).

The answer is checked again by `scheduler._violations` before it is used, so a modelling slip can't produce
a broken calendar: the caller falls back to the greedy plan.
"""

import logging
import math
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any

from django.conf import settings

from . import scheduler as sch

logger = logging.getLogger(__name__)

SLOT = 5  # minutes: step starts are multiples of this
EXTRA_DAYS = 14  # how far past the greedy plan the model looks, for a better arrangement
MAX_STEPS = 300  # a bigger band is left to the greedy planner
CACHE_SIZE = 8

_cache: dict[tuple[Any, ...], sch.Proposal | None] = {}


def optimize_band(problem: sch.BandProblem) -> sch.Proposal | None:
    """The optimizer `scheduler.plan` calls; None means "keep the greedy plan"."""
    if sum(len(steps) for steps in problem.steps.values()) > MAX_STEPS:
        logger.warning("planner: band too large for the solver, keeping the greedy plan")
        return None
    key = _fingerprint(problem)
    if key in _cache:
        return _cache[key]
    try:
        from ortools.sat.python import cp_model  # noqa: PLC0415  # loaded on first use: Django starts without it
    except ImportError:
        logger.warning("planner: ortools is not installed, keeping the greedy plan")
        return None
    proposal = _Model(problem, cp_model).solve()
    if len(_cache) >= CACHE_SIZE:
        _cache.pop(next(iter(_cache)))
    _cache[key] = proposal
    return proposal


def _fingerprint(problem: sch.BandProblem) -> tuple[Any, ...]:
    """Everything that decides the answer, so equal inputs are solved once."""
    steps = tuple(
        (
            chain.pk,
            chain.draining,
            chain.allowed_weekdays,
            chain.window_start,
            chain.window_end,
            tuple(
                (
                    m.step.pk,
                    m.remaining,
                    m.earliest,
                    m.deadline,
                    m.gap,
                    m.step.splittable,
                    m.step.min_part_minutes,
                )
                for m in problem.steps[chain.pk]
            ),
        )
        for chain in problem.chains
    )
    busy = tuple(zip(problem.busy.starts, problem.busy.ends, problem.busy.draining, problem.busy.rests, strict=True))
    waits = tuple(sorted((pk, tuple(needs)) for pk, needs in problem.waits_in_band.items()))
    load = tuple(sorted(problem.busy.daily.items()))
    return (steps, busy, waits, problem.base, problem.last, problem.greedy_end, problem.limits, load)


class _Step:
    """The model variables of one step."""

    def __init__(self, model: sch.ModelStep) -> None:
        self.model = model
        self.first_start: Any = None  # expression: start of its first part
        self.end: Any = None  # expression: at or after the end of its last part
        self.late: Any = None  # bool var, when the step has a deadline
        self.counted_parts: list[Any] = []  # bool vars: which optional parts are used
        self.values: list[tuple[Any, Any, Any]] = []  # per part: (start k var, size expression, present or None)


class _Model:
    def __init__(self, problem: sch.BandProblem, cp: Any) -> None:
        self.p = problem
        self.cp = cp
        self.m = cp.CpModel()
        self.base = problem.base
        self.limits = problem.limits
        self.bound = min(problem.last, problem.greedy_end + timedelta(days=EXTRA_DAYS))
        self.intervals: list[Any] = []
        self.padded: list[Any] = []
        self.steps: dict[int, list[_Step]] = {}
        self.decision_vars: list[Any] = []
        self.day_loads: dict[date, list[Any]] = defaultdict(list)  # draining minutes placed on each local day

    # --- time helpers: minutes since the first slot ------------------------------------------------------

    def up(self, moment: datetime) -> int:
        return math.ceil((moment - self.base).total_seconds() / 60)

    def down(self, moment: datetime) -> int:
        return math.floor((moment - self.base).total_seconds() / 60)

    def at(self, minutes: int) -> datetime:
        return self.base + timedelta(minutes=minutes)

    # --- model -------------------------------------------------------------------------------------------

    def gaps(self, chain: Any, earliest: datetime, shortest: int) -> list[tuple[int, int, date]]:
        """Free stretches (minutes, and their local day) of the chain's days and window, `shortest` or longer."""
        found = []
        for start, end, _ in sch._gaps(self.p.busy, chain, max(earliest, self.base), self.bound, self.p.tz):
            low, high = max(self.up(start), 0), self.down(end)
            if high - low >= shortest:
                found.append((low, high, start.astimezone(self.p.tz).date()))
        return found

    def add_step(self, model: sch.ModelStep) -> _Step:
        m, cp = self.m, self.cp
        step = _Step(model)
        duration = max(1, sch._minutes(model.remaining))
        lowest = math.ceil(max(self.up(model.earliest), 0) / SLOT)
        pk = model.step.pk
        draining = model.series.draining
        block = sch._minutes(self.limits.block) if draining and self.limits.block is not None else None
        daily = draining and self.limits.daily is not None
        minimum = max(1, min(model.step.min_part_minutes, duration, block or duration))
        pieces = min(sch.MAX_PARTS, duration // minimum) if model.step.splittable else 1
        if block is not None:
            pieces = max(pieces, math.ceil(duration / block))
            if pieces > sch.MAX_PARTS or (pieces > 1 and not model.step.splittable):
                raise _Infeasible(f"step {pk} is longer than a block")
        gaps = self.gaps(model.series, model.earliest, minimum if pieces > 1 else duration)
        if pieces <= 1 and not daily:
            domain = [
                [max(lowest, math.ceil(low / SLOT)), (high - duration) // SLOT]
                for low, high, _day in gaps
                if high - low >= duration and max(lowest, math.ceil(low / SLOT)) <= (high - duration) // SLOT
            ]
            if not domain:
                raise _Infeasible(f"step {pk} has no room")
            k = m.new_int_var_from_domain(cp.Domain.from_intervals(domain), f"k{pk}")
            self.decision_vars.append(k)
            start = SLOT * k
            self.intervals.append(m.new_fixed_size_interval_var(start, duration, f"i{pk}"))
            if draining and self.limits.rest_per_hour > 0:
                rest = sch._minutes(self.limits.rest_for(timedelta(minutes=duration)))
                self.padded.append(m.new_fixed_size_interval_var(start, duration + rest, f"p{pk}"))
            step.first_start, step.end = start, start + duration
            step.values = [(k, duration, None)]
        else:
            # one piece too when the day's budget has to be told apart: the piece picks its gap (and so its day)
            self.add_pieces(
                step, pieces, duration, duration if pieces == 1 else minimum, lowest, gaps, draining, block, daily
            )
        if model.deadline is not None:
            step.late = m.new_bool_var(f"late{pk}")
            m.add(step.end <= self.down(model.deadline)).only_enforce_if(step.late.negated())
        return step

    def add_pieces(
        self,
        step: _Step,
        pieces: int,
        duration: int,
        minimum: int,
        lowest: int,
        gaps: list[tuple[int, int, date]],
        draining: bool,
        block: int | None,
        daily: bool,
    ) -> None:
        m, cp = self.m, self.cp
        pk = step.model.step.pk
        ends = m.new_int_var(0, self.up(self.bound) + duration + SLOT, f"e{pk}")
        domain = [
            [max(lowest, math.ceil(low / SLOT)), (high - minimum) // SLOT]
            for low, high, _day in gaps
            if max(lowest, math.ceil(low / SLOT)) <= (high - minimum) // SLOT
        ]
        if not domain:
            raise _Infeasible(f"step {pk} has no room")
        previous: tuple[Any, Any, Any] | None = None
        sizes = []
        for index in range(pieces):
            present = m.new_bool_var(f"on{pk}_{index}")
            size = m.new_int_var(0, duration, f"size{pk}_{index}")
            k = m.new_int_var_from_domain(cp.Domain.from_intervals(domain), f"k{pk}_{index}")
            self.decision_vars += [k, size, present]
            m.add(size >= minimum).only_enforce_if(present)
            m.add(size == 0).only_enforce_if(present.negated())
            start = SLOT * k
            choices = []
            if block is not None:
                m.add(size <= block)
            for gi, (low, high, day) in enumerate(gaps):
                inside = m.new_bool_var(f"in{pk}_{index}_{gi}")
                m.add(start >= low).only_enforce_if(inside)
                m.add(start + size <= high).only_enforce_if(inside)
                choices.append(inside)
                if daily:
                    load = m.new_int_var(0, duration, f"load{pk}_{index}_{gi}")
                    m.add(load == size).only_enforce_if(inside)
                    m.add(load == 0).only_enforce_if(inside.negated())
                    self.day_loads[day].append(load)
            m.add(sum(choices) == present)
            # CP-SAT wants the end of an interval as one variable (plus a constant), not as start + size
            stop = m.new_int_var(0, self.up(self.bound) + duration + SLOT, f"stop{pk}_{index}")
            m.add(stop == start + size)
            self.intervals.append(m.new_optional_interval_var(start, size, stop, present, f"i{pk}_{index}"))
            if draining and self.limits.rest_per_hour > 0:
                # a draining block is followed by the rest it earns: ceil(rate * size / 60) rounded up to 5 minutes
                rate = self.limits.rest_per_hour
                rest = m.new_int_var(0, math.ceil(rate * duration / 300), f"rest{pk}_{index}")
                m.add(300 * rest >= rate * size)
                wide = m.new_int_var(0, duration + SLOT * math.ceil(rate * duration / 300), f"wide{pk}_{index}")
                m.add(wide == size + SLOT * rest)
                wide_end = m.new_int_var(0, self.up(self.bound) + 2 * duration + SLOT, f"wend{pk}_{index}")
                m.add(wide_end == stop + SLOT * rest)
                self.padded.append(m.new_optional_interval_var(start, wide, wide_end, present, f"p{pk}_{index}"))
            m.add(ends >= stop).only_enforce_if(present)
            if previous is None:
                m.add(present == 1)
                step.first_start = start
            else:
                m.add_implication(present, previous[2])
                # one slot between two blocks of a step, so they never run together into one long block
                m.add(start >= previous[0] + previous[1] + (SLOT if block is not None else 0)).only_enforce_if(present)
            previous = (start, size, present)
            sizes.append(size)
            step.counted_parts.append(present)
            step.values.append((k, size, present))
        m.add(sum(sizes) == duration)
        step.end = ends

    def build(self) -> None:
        m = self.m
        last_of: dict[int, _Step] = {}
        for chain in self.p.chains:
            before: _Step | None = None
            chain_steps: list[_Step] = []
            for model in self.p.steps[chain.pk]:
                step = self.add_step(model)
                chain_steps.append(step)
                if before is not None:
                    m.add(step.first_start >= before.end + sch._minutes(model.gap))
                else:
                    for need in self.p.waits_in_band.get(chain.pk, []):
                        m.add(step.first_start >= last_of[need].end)
                before = step
            self.steps[chain.pk] = chain_steps
            if before is not None:
                last_of[chain.pk] = before
        for day, loads in self.day_loads.items():
            room = self.p.busy.room(day, self.limits.daily)
            if room is not None:
                m.add(sum(loads) <= sch._minutes(room))
        m.add_no_overlap(self.intervals)
        if self.limits.rest_per_hour > 0:
            self.add_fixed_rest()
            if len(self.padded) > 1:
                m.add_no_overlap(self.padded)

    def add_fixed_rest(self) -> None:
        """Draining time that is already taken (Work, earlier bands), widened by the rest it earns, as fixed
        intervals: a draining block must stay out of them, which also covers the rest *before* them."""
        busy = self.p.busy
        spans = sorted(
            (start, end + rest)
            for start, end, draining, rest in zip(busy.starts, busy.ends, busy.draining, busy.rests, strict=True)
            if draining
        )
        merged: list[list[datetime]] = []
        for start, end in spans:
            if merged and start < merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end])
        horizon = self.up(self.bound)
        for number, (start, end) in enumerate(merged):
            low, high = max(self.down(start), 0), min(self.up(end), horizon + SLOT)
            if high > low:
                self.padded.append(self.m.new_fixed_size_interval_var(low, high - low, f"fixed{number}"))

    # --- objectives --------------------------------------------------------------------------------------

    def stages(self) -> list[Any]:
        weights = {chain.pk: len(self.p.chains) - index for index, chain in enumerate(self.p.chains)}
        stages: list[Any] = []
        late = [weights[pk] * step.late for pk, steps in self.steps.items() for step in steps if step.late is not None]
        if late:
            stages.append(sum(late))
        stages.extend(self.steps[chain.pk][-1].end for chain in self.p.chains[: sch.MAX_RANKED_CHAINS])
        stages.append(sum(step.end for steps in self.steps.values() for step in steps))
        used = [lit for steps in self.steps.values() for step in steps for lit in step.counted_parts]
        if used:
            stages.append(sum(used))
        return stages

    def solve(self) -> sch.Proposal | None:
        cp = self.cp
        try:
            self.build()
        except _Infeasible as error:
            logger.warning("planner: %s, keeping the greedy plan", error)
            return None
        stages = self.stages()
        budget = float(getattr(settings, "PLANNER_SOLVER_SECONDS", 5))
        solver = cp.CpSolver()
        solver.parameters.num_workers = 1
        solver.parameters.random_seed = 0
        solver.parameters.max_deterministic_time = max(0.2, budget / len(stages))
        solver.parameters.max_time_in_seconds = max(1.0, budget * 2)
        best: dict[Any, int] | None = None
        for number, objective in enumerate(stages):
            self.m.clear_objective()
            self.m.minimize(objective)
            if best is not None:
                self.m.clear_hints()
                for var, value in best.items():
                    self.m.add_hint(var, value)
            status = solver.solve(self.m)
            if status not in (cp.OPTIMAL, cp.FEASIBLE):
                if number == 0:
                    logger.warning("planner: the solver found no plan (status %s)", solver.status_name(status))
                    return None
                break
            best = {var: solver.value(var) for var in self.decision_vars}
            self.m.add(objective <= int(solver.objective_value))
        if best is None:
            return None
        return self.extract(solver)

    def extract(self, solver: Any) -> sch.Proposal:
        proposal: sch.Proposal = {}
        for steps in self.steps.values():
            for step in steps:
                parts = []
                for k, size, present in step.values:
                    if present is not None and not solver.value(present):
                        continue
                    start = SLOT * solver.value(k)
                    length = size if isinstance(size, int) else solver.value(size)
                    parts.append((self.at(start), self.at(start + length)))
                proposal[step.model.step.pk] = parts
        return proposal


class _Infeasible(Exception):
    pass
