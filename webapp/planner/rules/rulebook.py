"""How rules are written and held against a plan. The golden rules themselves are in `golden.py`.

A rule is a function about one kind of thing, named by the type of its second argument. It is called for every such
thing in the plan and yields what must be true of it::

    @book.rule("Time Intervals can never overlap.")
    def intervals_never_overlap(world: World, i: Interval) -> Checks:
        if i.end > world.now:
            yield must(i.start >= i.taken_until, "begins before another interval has ended")

The quotes are the points of `planner/how-it-works.md` the rule stands for. There are three kinds:

* `rule`: what a right plan looks like.
* `guard`: a rule about where a part may be. `book.place(...)` only finds places that every guard allows.
* `question`: about what you entered. It doesn't make a plan wrong: it is something the planner should ask you.

`strict=True` says that a rule binds you too; the others are only asked of what the planner placed.
"""

from collections.abc import Callable, Iterable, Iterator
from copy import copy
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, get_type_hints

from planner.solver import Plan, Problem
from planner.solver.problem import SLOT
from planner.solver.timeline import ceil_to_slot

from .world import Part, Step, World


@dataclass(frozen=True)
class Must:
    """One thing that was checked."""

    kept: bool
    wrong: str  # what is wrong when it isn't kept
    about: tuple[object, ...]  # what else it is about, besides the thing the rule was called for


def must(kept: bool, wrong: str, *about: object) -> Must:  # reads as a sentence
    return Must(kept, wrong, about)


Checks = Iterator[Must]
Body = Callable[[World, Any], Checks]


@dataclass(frozen=True)
class Rule:
    name: str
    quotes: tuple[str, ...]
    body: Body
    kind: type  # what it is about
    guard: bool = False
    strict: bool = False
    question: bool = False

    def stops(self, world: World, part: Part) -> bool:
        """A guard: it doesn't let the part be here."""
        return any(not check.kept for check in self.body(world, part))


@dataclass(frozen=True)
class Breach:
    """One case in which a plan isn't what a rule says."""

    rule: Rule
    thing: str
    wrong: str
    about: str

    def __str__(self) -> str:
        return f"{self.rule.name}: {self.thing}: {self.wrong}{f' ({self.about})' if self.about else ''}"


@dataclass
class Report:
    checked: dict[str, int] = field(default_factory=dict)  # rule -> how often it had something to say
    breaches: list[Breach] = field(default_factory=list)
    questions: list[Breach] = field(default_factory=list)  # what you entered that may be a mistake

    @property
    def broken(self) -> set[str]:
        return {breach.rule.name for breach in self.breaches}


class Rulebook:
    def __init__(self) -> None:
        self.rules: list[Rule] = []

    # --- writing rules

    def rule[F: Body](self, *quotes: str) -> Callable[[F], F]:
        return self._add(quotes)

    def guard[F: Body](self, *quotes: str, strict: bool = False) -> Callable[[F], F]:
        return self._add(quotes, guard=True, strict=strict)

    def question[F: Body](self, *quotes: str) -> Callable[[F], F]:
        return self._add(quotes, question=True)

    def _add[F: Body](self, quotes: tuple[str, ...], **kind: bool) -> Callable[[F], F]:
        def add(body: F) -> F:
            name = getattr(body, "__name__", "")
            about = [type_ for argument, type_ in get_type_hints(body).items() if argument != "return"][1]
            if any(rule.name == name for rule in self.rules):
                raise ValueError(f"there already is a rule {name}")
            if kind.get("guard") and about is not Part:
                raise TypeError(f"{name}: a guard is about where a part may be")
            self.rules.append(Rule(name, quotes, body, about, **kind))
            return body

        return add

    def places(
        self,
        world: World,
        thing: Part | Step,
        after: datetime,
        before: datetime,
        lasting: timedelta,
        without: Iterable[Part] = (),
    ) -> Iterator[Part]:
        """Places in the chain's labelled time, starting in [after, before) and finishing within the horizon,
        that every guard allows. The parts in `without` make way for the trial."""
        trial = world.trial(thing)
        trial.gone = frozenset(without)
        guards = [rule for rule in self.rules if rule.guard]
        # Search only the chain's labelled time. Skip entire nights, events and days outside its window.
        for interval in trial.chain.label.intervals:
            if interval.start >= before:
                break
            if interval.end <= after:
                continue
            trial.start = ceil_to_slot(max(after, interval.start))
            last = min(interval.end, world.horizon) - lasting
            while trial.start < before and trial.start <= last:
                trial.end = trial.start + lasting
                stopped = next((guard for guard in guards if guard.stops(world, trial)), None)
                if stopped is None:
                    yield copy(trial)
                else:  # it mostly stops the next time too, so ask it first
                    guards.remove(stopped)
                    guards.insert(0, stopped)
                trial.start += SLOT

    def place(
        self,
        world: World,
        thing: Part | Step,
        after: datetime,
        before: datetime,
        lasting: timedelta,
        *,
        without: Iterable[Part] = (),
        where: Callable[[Part], bool] = lambda place: True,
    ) -> Part | None:
        """The first of these `places` that is as `where` asks."""
        return next(filter(where, self.places(world, thing, after, before, lasting, without)), None)

    # --- holding a plan against them

    def check(self, problem: Problem, plan: Plan) -> Report:
        world = World(problem, plan)
        report = Report()
        for rule in self.rules:
            report.checked[rule.name] = 0
            told: set[tuple[str, frozenset[str]]] = set()  # two things that clash are one breach, not two
            for thing in world.all(rule.kind):
                for check in rule.body(world, thing):
                    report.checked[rule.name] += 1
                    if check.kept:
                        continue
                    about = [_say(other) for other in check.about]
                    key = (check.wrong, frozenset([str(thing), *about]))
                    if key not in told:
                        told.add(key)
                        breach = Breach(rule, str(thing), check.wrong, "; ".join(about))
                        (report.questions if rule.question else report.breaches).append(breach)
        return report


def _say(thing: object) -> str:
    """A place that was found isn't in the plan: only its time matters."""
    tried = isinstance(thing, Part) and all(thing is not part for part in thing.step.parts)
    return f"it could be {thing.when()}" if isinstance(thing, Part) and tried else str(thing)
