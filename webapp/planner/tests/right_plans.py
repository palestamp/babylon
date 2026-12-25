"""A small planner that follows the golden rules, for calendars like `calendars.student_problem`: all work in parts of
an hour, nothing finished or placed by hand, no chain waiting for another.

It is only here to show that the rules can be kept all at once. It doesn't prove itself right: the rules judge it.
"""

import random
from collections import Counter
from datetime import date, datetime, time, timedelta

from planner.rules import golden
from planner.rules.golden import chain_due, due, meets
from planner.rules.world import Chain, Part, Step, World
from planner.solver import Problem

from .rule_cases import HOUR, plan_with

Hours = dict[int, list[datetime]]  # step -> when each hour of it begins
DAY = timedelta(days=1)
TRIES = 150


def right_plan(problem: Problem) -> Hours:
    """Chain after chain as they compete, each on the lightest days it can have; then better places are taken as long
    as the rules point them out."""
    hours: Hours = {step.id: [] for step in problem.steps}
    chains = World(problem, plan_with(problem, hours)).chains
    for chain in sorted(chains, key=lambda c: (chain_due(c), -c.priority, c.created)):
        _serve(problem, hours, chain)
    seen: set[str] = set()
    rng = random.Random(0)
    for _ in range(TRIES):
        again = repr(hours) in seen  # going round in circles: fix something else first
        seen.add(repr(hours))
        if not _improve(problem, hours, rng if again else None):
            break
    return hours


def _serve(problem: Problem, hours: Hours, chain: Chain) -> None:
    """Choose the days for every hour of a chain; a day that turns out to hold fewer is chosen less often."""
    holds: dict[date, int] = {}
    work = [step for step in chain.steps for _ in range(step.length // HOUR)]
    while True:
        for step in chain.steps:
            hours[step.spec.id] = []
        days = sorted(_days(World(problem, plan_with(problem, hours)), chain, work, holds))
        for done, (step, day) in enumerate(zip(work, days, strict=True)):
            world = World(problem, plan_with(problem, hours))
            midnight = world.at(day, time.min)
            now_step = next(s for s in world.steps if s.spec.id == step.spec.id)
            found = golden.place(world, now_step, max(world.now, midnight), midnight + DAY, HOUR)
            if found is None:
                holds[day] = days[:done].count(day)
                break
            hours[step.spec.id].append(found.start)
        else:
            return


def _days(world: World, chain: Chain, work: list[Step], holds: dict[date, int]) -> list[date]:
    """A day for every hour of work, the most urgent first: as light as possible, then as early as possible."""
    tired = Counter(part.day for part in world.parts if part.draining)
    chosen: Counter[date] = Counter()
    first = world.day(max(world.now, chain.min_start))
    every = [first + DAY * n for n in range((world.day(world.horizon) - first).days)]
    for until in sorted(min(due(later) for later in work[n:]) for n in range(len(work))):
        open_days = [day for day in every if chosen[day] < holds.get(day, 99)]
        in_time = [day for day in open_days if world.at(day, time.min) < until]
        weight = {day: tired[day] + chosen[day] if chain.draining else 0 for day in open_days}
        chosen[min(in_time, key=lambda day: (weight[day], day)) if in_time else min(open_days)] += 1  # late: at once
    return list(chosen.elements())


def _improve(problem: Problem, hours: Hours, rng: random.Random | None) -> bool:
    """Move one part to a place a broken rule found for it: the first one, or any with `rng`."""
    world = World(problem, plan_with(problem, hours))
    rules = [rule for rule in golden.rules if rule.kind is Part and not rule.guard]
    tries = [(rule, part) for rule in rules for part in world.parts]
    if rng is not None:
        rng.shuffle(tries)
    for rule, part in tries:
        for check in rule.body(world, part):
            better = check.about[-1] if check.about else None
            if not check.kept and isinstance(better, Part):
                # The new hour may need another chain's daily energy even if their times don't clash.
                displaced = [q for q in world.parts if q in better.gone and meets(q, better)]
                mine = hours[part.step.spec.id]
                mine.remove(part.start)
                mine.append(better.start)
                _in_order(hours, part.chain)
                for chain in dict.fromkeys(q.chain for q in displaced):
                    _serve(problem, hours, chain)
                return True
    return False


def _in_order(hours: Hours, chain: Chain) -> None:
    """The earliest hour belongs to the first step again."""
    every = sorted(start for step in chain.steps for start in hours[step.spec.id])
    for step in chain.steps:
        count = step.length // HOUR
        hours[step.spec.id], every = every[:count], every[count:]
