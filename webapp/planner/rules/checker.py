"""Making sense of a rulebook, and holding a plan against it.

`compile_rulebook` checks every name and type once and turns each expression into a function of the world and the
names bound so far. `Rulebook.check` runs them over one plan.

What isn't set limits nothing: a value that is missing is `None`, arithmetic with it gives `None`, and comparing
with it gives neither yes nor no. A `when` holds only when it is surely true, a `must` is broken only when it is
surely false and a `never` only when it is surely true.
"""

import math
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from fractions import Fraction
from typing import Any

from planner.solver import Plan, Problem, hm
from planner.solver.problem import SLOT
from planner.solver.timeline import ceil_to_slot

from .language import (
    Binary,
    Binder,
    Call,
    CouldStart,
    Covered,
    Definition,
    Expr,
    Gather,
    IsNone,
    Literal,
    Member,
    Name,
    Not,
    Place,
    RuleError,
    RuleText,
    parse,
)
from .world import ALSO_A, WORDS, Block, Part, Words, World

Env = dict[str, Any]  # the things bound by name
Run = Callable[[World, Env], Any]
Names = dict[str, str]  # a name -> its type
ORDERED = {"time", "duration", "clock", "date", "number"}
ZERO: dict[str, Any] = {"duration": timedelta(), "number": 0}


@dataclass(frozen=True)
class Value:
    """An expression that makes sense: the type of what it gives, and how to work it out."""

    type: str
    run: Run


@dataclass(frozen=True)
class Function:
    """A built-in: what it takes (each a set of types) and gives (None: the type of its first argument)."""

    takes: tuple[set[str], ...]
    gives: str | None
    run: Callable[..., Any]  # the world, then the arguments; none of them None


# --- values


def scale(span: timedelta, by: Fraction | int) -> timedelta:
    """Exact, unlike `timedelta * float`."""
    return timedelta(microseconds=round(Fraction(span // timedelta(microseconds=1)) * by))


def round_up(_: World, value: datetime | timedelta) -> datetime | timedelta:
    return ceil_to_slot(value) if isinstance(value, datetime) else -(-value // SLOT) * SLOT


FUNCTIONS = {
    "day": Function(({"time"},), "date", lambda world, moment: world.day(moment)),
    "weekday": Function(({"time"},), "weekday", lambda world, moment: str(world.day(moment).weekday())),
    "at": Function(({"date"}, {"clock"}), "time", lambda world, day, clock: world.at(day, clock)),
    "midnight_after": Function(({"date"},), "time", lambda world, day: world.at(day + timedelta(days=1), time.min)),
    "time_on": Function(({"block"}, {"date"}), "duration", lambda world, block, day: world.time_on(block, day)),
    "open_days": Function(
        ({"chain"}, {"date"}, {"time"}),
        "number",
        lambda world, chain, first, until: world.open_days(chain, first, until),
    ),
    "round_up": Function(({"time", "duration"},), None, round_up),
    "ceil": Function(({"number"},), "number", lambda _, number: math.ceil(number)),
}


def is_a(given: str, wanted: str) -> bool:
    return given == wanted or ALSO_A.get(given) == wanted


def common(one: str, other: str) -> str | None:
    """The type both are, if there is one."""
    if is_a(one, other):
        return other
    return one if is_a(other, one) else None


# op, left type, right type -> the type of the result
ARITHMETIC = {
    ("+", "duration", "duration"): "duration",
    ("+", "number", "number"): "number",
    ("+", "time", "duration"): "time",
    ("+", "duration", "time"): "time",
    ("-", "duration", "duration"): "duration",
    ("-", "number", "number"): "number",
    ("-", "time", "duration"): "time",
    ("-", "time", "time"): "duration",
    ("*", "number", "number"): "number",
    ("*", "duration", "number"): "duration",
    ("*", "number", "duration"): "duration",
    ("/", "number", "number"): "number",
    ("/", "duration", "duration"): "number",
    ("/", "duration", "number"): "duration",
}


def _times(a: Any, b: Any) -> Any:
    if isinstance(a, timedelta):
        return scale(a, b)
    return scale(b, a) if isinstance(b, timedelta) else a * b


def _over(a: Any, b: Any) -> Any:
    if not b:
        return None  # a share of nothing is not a limit
    if isinstance(a, timedelta) and isinstance(b, timedelta):
        return Fraction(a // timedelta(microseconds=1), b // timedelta(microseconds=1))
    return scale(a, 1 / Fraction(b)) if isinstance(a, timedelta) else Fraction(a) / b


OPERATIONS: dict[str, Callable[[Any, Any], Any]] = {
    "+": lambda a, b: a + b,
    "-": lambda a, b: a - b,
    "*": _times,
    "/": _over,
    "=": lambda a, b: a == b,
    "!=": lambda a, b: a != b,
    "<": lambda a, b: a < b,
    "<=": lambda a, b: a <= b,
    ">": lambda a, b: a > b,
    ">=": lambda a, b: a >= b,
    "in": lambda a, b: a in b,
    "overlaps": lambda a, b: a.overlaps(b),
    "iff": lambda a, b: a == b,
}


def _and(left: Run, right: Run) -> Run:
    def run(world: World, env: Env) -> Any:
        one = left(world, env)
        if one is False:
            return False
        other = right(world, env)
        return False if other is False else None if one is None or other is None else True

    return run


def _or(left: Run, right: Run) -> Run:
    def run(world: World, env: Env) -> Any:
        one = left(world, env)
        if one is True:
            return True
        other = right(world, env)
        return True if other is True else None if one is None or other is None else False

    return run


def _both(operation: Callable[[Any, Any], Any], left: Run, right: Run) -> Run:
    def run(world: World, env: Env) -> Any:
        one = left(world, env)
        other = None if one is None else right(world, env)
        return None if other is None else operation(one, other)

    return run


def union(spans: Iterable[tuple[datetime, datetime]]) -> timedelta:
    """How much time the spans cover together."""
    covered, reached = timedelta(), datetime.min.replace(tzinfo=UTC)
    for start, end in sorted(spans):
        if end > reached:
            covered += end - max(start, reached)
            reached = end
    return covered


# --- rules


@dataclass(frozen=True)
class Over:
    """A binder that makes sense: the name, the type of each thing, and where they come from."""

    name: str
    type: str
    things: Run


@dataclass(frozen=True)
class Condition:
    text: str
    wanted: bool  # `when` and `must` want yes, `unless` and `never` want no
    run: Run
    sides: tuple[tuple[str, Run], ...] = ()  # of a comparison, to show what they were

    def broken(self, world: World, env: Env) -> bool:
        """Surely not as wanted."""
        return self.run(world, env) is (not self.wanted)


@dataclass(frozen=True)
class Rule:
    name: str
    sentences: tuple[str, ...]
    guard: bool
    strict: bool  # not even you can go against it
    question: bool  # about what you entered: the planner asks, and plans with it meanwhile
    since: date | None
    pr: int | None
    over: tuple[Over, ...]
    conditions: tuple[Condition, ...]
    demands: tuple[Condition, ...]
    yields_to: Run | None

    @property
    def sentence(self) -> str:
        return " ".join(self.sentences)

    def applies(self, world: World, env: Env) -> bool:
        """`when` needs a sure yes; `unless` is stopped only by one."""
        return all((condition.run(world, env) is True) is condition.wanted for condition in self.conditions)

    def cases(self, world: World, bound: Env | None = None) -> Iterator[Env]:
        """Every way to fill the rule's names (beyond those already `bound`) for which it says something."""

        def fill(env: Env, left: Sequence[Over]) -> Iterator[Env]:
            if not left:
                if self.applies(world, env):
                    yield env
                return
            for thing in left[0].things(world, env) or ():
                yield from fill({**env, left[0].name: thing}, left[1:])

        yield from fill(bound or {}, self.over[len(bound or {}) :])

    def stops(self, world: World, part: Part) -> bool:
        """A guard: it doesn't let the part be here. (This runs for every time `could_start` tries.)"""
        env = {self.over[0].name: part}
        if len(self.over) == 1:
            return self.applies(world, env) and any(demand.broken(world, env) for demand in self.demands)
        return any(demand.broken(world, case) for case in self.cases(world, env) for demand in self.demands)


@dataclass(frozen=True)
class Breach:
    """One case in which a plan isn't what a rule says."""

    rule: Rule
    about: str  # the things it was broken for
    demand: str  # what was asked
    values: str  # what it was instead

    def __str__(self) -> str:
        return f"{self.rule.name}: {self.about}: {self.demand}{f' ({self.values})' if self.values else ''}"


@dataclass
class Report:
    cases: dict[str, int] = field(default_factory=dict)  # rule -> how often it had something to say
    breaches: list[Breach] = field(default_factory=list)
    gave_way: list[Breach] = field(default_factory=list)  # not as the rule says, for a reason the rule allows
    questions: list[Breach] = field(default_factory=list)  # what you entered that may be a mistake

    @property
    def broken(self) -> set[str]:
        return {breach.rule.name for breach in self.breaches}


@dataclass
class Rulebook:
    rules: list[Rule] = field(default_factory=list)

    def check(self, problem: Problem, plan: Plan) -> Report:
        """Hold a plan against every rule."""
        world = World(problem, plan)
        report = Report()
        for rule in self.rules:
            report.cases[rule.name] = 0
            told: set[frozenset[int]] = set()  # two things that break a rule together do so once, not once each
            for env in rule.cases(world):
                report.cases[rule.name] += 1
                broken = [demand for demand in rule.demands if demand.broken(world, env)]
                about_whom = frozenset(id(thing) for thing in env.values())
                if not broken or about_whom in told:
                    continue
                told.add(about_whom)
                allowed = rule.yields_to is not None and rule.yields_to(world, env) is True
                about = "; ".join(str(thing) for thing in env.values()) or "the plan"
                kept = report.questions if rule.question else report.gave_way if allowed else report.breaches
                kept.extend(Breach(rule, about, _demand(demand), _values(demand, world, env)) for demand in broken)
        return report


def _demand(demand: Condition) -> str:
    return f"{'must' if demand.wanted else 'never'} {demand.text}"


def _values(demand: Condition, world: World, env: Env) -> str:
    """What the two sides of a comparison were, and the place that was found where there should be none."""
    found = [f"{text} is {show(run(world, env), world)}" for text, run in demand.sides]
    world.found = None
    if not demand.wanted and demand.run(world, env) is True and world.found is not None:
        found.append(f"it could be {world.found}")
    return ", ".join(found)


def show(value: Any, world: World) -> str:
    """A value for people."""
    if value is None:
        return "none"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, datetime):
        return world.say(value)
    if isinstance(value, timedelta):
        return f"-{hm(-value)}" if value < timedelta() else hm(value)
    return repr(value) if isinstance(value, str) else str(value)


# --- from the syntax tree to functions


class Compiler:
    def __init__(self, words: Words) -> None:
        self.things, self.globals = words.things, words.globals
        self.defined: dict[str, tuple[Definition, Value]] = {}
        self.guards: list[Rule] = []  # shared with every `could_start`, so it sees those that come later too

    def rulebook(self, source: str) -> Rulebook:
        text = parse(source)
        for definition in text.definitions:
            self._define(definition)
        book = Rulebook()
        for written in text.rules:
            if any(rule.name == written.name for rule in book.rules):
                raise RuleError(written.line, f"there already is a rule {written.name}")
            rule = self._rule(written)
            book.rules.append(rule)
            if rule.guard:
                self.guards.append(rule)
        return book

    def _define(self, definition: Definition) -> None:
        """A definition may use the ones above it, so none can go round in circles."""
        if definition.name in self.defined or definition.name in FUNCTIONS or definition.name in {"min", "max", "pick"}:
            raise RuleError(definition.line, f"{definition.name} already means something")
        names: Names = {}
        for type_, name in definition.params:
            known = self.things.keys() | ORDERED | {"flag", "text"}
            if type_ not in known:
                raise RuleError(definition.line, f"there is no type {type_}")
            names[name] = type_
        self.defined[definition.name] = (definition, self.expr(definition.body, names))

    def _rule(self, written: RuleText) -> Rule:
        names: Names = {}
        over = []
        for binder in written.binders:
            over.append(self._over(binder, names))
            names[binder.name] = over[-1].type
        if written.guard and (not over or over[0].type != "part" or written.binders[0].among is not None):
            raise RuleError(written.line, "a guard is about where a part may go: it begins with 'for part ...'")
        clauses = [
            [
                Condition(clause.text, clause.kind in {"when", "must"}, self._flag(clause.expr, names), sides)
                for clause in group
                for sides in [self._sides(clause.expr, clause.text, names)]
            ]
            for group in (written.conditions, written.demands)
        ]
        return Rule(
            written.name,
            written.sentences,
            written.guard,
            written.strict,
            written.question,
            written.since,
            written.pr,
            tuple(over),
            tuple(clauses[0]),
            tuple(clauses[1]),
            self._flag(written.yields_to, names) if written.yields_to is not None else None,
        )

    def _sides(self, expr: Expr, text: str, names: Names) -> tuple[tuple[str, Run], ...]:
        """The two sides of a comparison with their words, unless one of them already is a plain value."""
        if not isinstance(expr, Binary) or text.count(f" {expr.op} ") != 1:
            return ()
        if expr.op in {"and", "or", "in", "overlaps"}:
            return ()
        words = text.split(f" {expr.op} ")
        sides = zip(words, (expr.left, expr.right), strict=True)
        return tuple((word, self.expr(side, names).run) for word, side in sides if not isinstance(side, Literal))

    def _flag(self, expr: Expr, names: Names) -> Run:
        value = self.expr(expr, names)
        if value.type != "flag":
            raise RuleError(expr.line, f"expected a yes or no here, not a {value.type}")
        return value.run

    def _over(self, binder: Binder, names: Names) -> Over:
        if binder.name in names or binder.name in self.globals:
            raise RuleError(binder.line, f"{binder.name} already is the name of something")
        if binder.among is None:
            kind = binder.type or ""
            if kind not in self.things or kind in {"limits", "plan"}:
                raise RuleError(binder.line, f"there are no things of type {kind}")
            return Over(binder.name, kind, lambda world, env: world.all(kind))
        among = self.expr(binder.among, names)
        if not among.type.startswith("["):
            raise RuleError(binder.line, f"expected a list after 'in', not a {among.type}")
        type_ = among.type[1:-1]
        if binder.type is not None and binder.type != type_:
            raise RuleError(binder.line, f"the list has things of type {type_}, not {binder.type}")
        return Over(binder.name, type_, among.run)

    # --- expressions

    def expr(self, expr: Expr, names: Names) -> Value:
        match expr:
            case Literal(value=value, type=type_):
                return Value(type_, lambda world, env: value)
            case Name():
                return self._name(expr, names)
            case Member():
                return self._member(expr, names)
            case Binary():
                return self._binary(expr, names)
            case Not(of=of):
                inner = self._flag(of, names)

                def negated(world: World, env: Env) -> Any:
                    value = inner(world, env)
                    return None if value is None else not value

                return Value("flag", negated)
            case IsNone(of=of):
                asked = self.expr(of, names).run
                return Value("flag", lambda world, env: asked(world, env) is None)
            case Gather():
                return self._gather(expr, names)
            case Covered():
                return self._covered(expr, names)
            case CouldStart():
                return self._could_start(expr, names)
            case Place():
                return self._place(expr, names)
            case Call():
                return self._call(expr, names)
        raise AssertionError(expr)

    def _name(self, expr: Name, names: Names) -> Value:
        name = expr.name
        if name in names:
            return Value(names[name], lambda world, env: env[name])
        if name in self.globals:
            return Value(self.globals[name], lambda world, env: getattr(world, name))
        raise RuleError(expr.line, f"nothing here is called {name}")

    def _member(self, expr: Member, names: Names) -> Value:
        of, fact = self.expr(expr.of, names), expr.name
        if fact not in self.things.get(of.type, {}):
            raise RuleError(expr.line, f"a {of.type} has no {fact}")
        inner = of.run

        def run(world: World, env: Env) -> Any:
            thing = inner(world, env)
            return None if thing is None else getattr(thing, fact)

        return Value(self.things[of.type][fact], run)

    def _binary(self, expr: Binary, names: Names) -> Value:
        op = expr.op
        if op in {"and", "or", "iff"}:
            left, right = self._flag(expr.left, names), self._flag(expr.right, names)
            joined = {"and": _and, "or": _or}
            return Value("flag", joined[op](left, right) if op in joined else _both(OPERATIONS[op], left, right))
        one, other = self.expr(expr.left, names), self.expr(expr.right, names)
        shared = common(one.type, other.type)
        if op == "else" and shared is not None:

            def fallback(world: World, env: Env) -> Any:
                value = one.run(world, env)
                return other.run(world, env) if value is None else value

            return Value(shared, fallback)
        compares = (
            (op in {"=", "!="} and shared is not None)
            or (op in {"<", "<=", ">", ">="} and shared in ORDERED)
            or (op == "overlaps" and is_a(one.type, "block") and is_a(other.type, "block"))
            or (op == "in" and (one.type, other.type) == ("weekday", "weekdays"))
            or (op == "in" and other.type.startswith("[") and common(one.type, other.type[1:-1]) is not None)
        )
        gives = "flag" if compares else ARITHMETIC.get((op, one.type, other.type))
        if gives is None:
            raise RuleError(expr.line, f"'{op}' makes no sense between a {one.type} and a {other.type}")
        return Value(gives, _both(OPERATIONS[op], one.run, other.run))

    def _call(self, expr: Call, names: Names) -> Value:
        args = [self.expr(arg, names) for arg in expr.args]
        if expr.name in {"min", "max"}:
            return self._least_or_most(expr, args)
        if expr.name == "pick":
            return self._pick(expr, args)
        if expr.name in self.defined:
            return self._defined(expr, args)
        function = FUNCTIONS.get(expr.name)
        if function is None:
            raise RuleError(expr.line, f"there is no function or definition {expr.name}")
        if len(args) != len(function.takes):
            raise RuleError(expr.line, f"{expr.name} takes {len(function.takes)} values, not {len(args)}")
        for arg, takes in zip(args, function.takes, strict=True):
            if not any(is_a(arg.type, wanted) for wanted in takes):
                raise RuleError(expr.line, f"{expr.name} takes a {' or '.join(sorted(takes))}, not a {arg.type}")
        runs = [arg.run for arg in args]
        work_out = function.run

        def run(world: World, env: Env) -> Any:
            values = [each(world, env) for each in runs]
            return None if any(value is None for value in values) else work_out(world, *values)

        return Value(function.gives or args[0].type, run)

    def _least_or_most(self, expr: Call, args: list[Value]) -> Value:
        """`min(a, b)` and `max(a, b)` of those that are set."""
        if args[0].type not in ORDERED or any(arg.type != args[0].type for arg in args):
            raise RuleError(expr.line, f"{expr.name} compares values of one type that has an order")
        runs = [arg.run for arg in args]
        pick = min if expr.name == "min" else max

        def run(world: World, env: Env) -> Any:
            values = [value for value in (each(world, env) for each in runs) if value is not None]
            return pick(values, default=None)

        return Value(args[0].type, run)

    def _pick(self, expr: Call, args: list[Value]) -> Value:
        """`pick(condition, a, b)`: a when the condition surely holds, otherwise b."""
        if len(args) != 3 or args[0].type != "flag" or args[1].type != args[2].type:
            raise RuleError(expr.line, "pick takes a yes or no and two values of one type")
        asked, yes, no = (arg.run for arg in args)
        return Value(args[1].type, lambda world, env: (yes if asked(world, env) is True else no)(world, env))

    def _defined(self, expr: Call, args: list[Value]) -> Value:
        definition, body = self.defined[expr.name]
        if len(args) != len(definition.params):
            raise RuleError(expr.line, f"{expr.name} takes {len(definition.params)} values, not {len(args)}")
        for arg, (wanted, name) in zip(args, definition.params, strict=True):
            if not is_a(arg.type, wanted):
                raise RuleError(expr.line, f"{expr.name} takes a {wanted} as {name}, not a {arg.type}")
        given = [(name, arg.run) for arg, (_, name) in zip(args, definition.params, strict=True)]
        return Value(body.type, lambda world, env: body.run(world, {name: run(world, env) for name, run in given}))

    def _among(self, binder: Binder, where: Expr | None, names: Names) -> tuple[Names, Callable[..., Iterator[Env]]]:
        """The names inside the brackets, and every way to fill the new one that the condition surely allows."""
        over = self._over(binder, names)
        inner = {**names, over.name: over.type}
        allowed = self._flag(where, inner) if where is not None else None

        def each(world: World, env: Env) -> Iterator[Env]:
            for thing in over.things(world, env) or ():
                bound = {**env, over.name: thing}
                if allowed is None or allowed(world, bound) is True:
                    yield bound

        return inner, each

    def _gather(self, expr: Gather, names: Names) -> Value:
        inner, each = self._among(expr.binder, expr.where, names)
        if expr.value is None:
            if expr.kind == "some":
                return Value("flag", lambda world, env: any(True for _ in each(world, env)))
            return Value("number", lambda world, env: sum(1 for _ in each(world, env)))
        value = self.expr(expr.value, inner)
        if value.type not in (ZERO if expr.kind == "sum" else ORDERED):
            raise RuleError(expr.line, f"{expr.kind} makes no sense for a {value.type}")

        def run(world: World, env: Env) -> Any:
            values = [v for v in (value.run(world, bound) for bound in each(world, env)) if v is not None]
            if expr.kind == "sum":
                return sum(values, ZERO[value.type])
            return (min if expr.kind == "min" else max)(values, default=None)

        return Value(value.type, run)

    def _covered(self, expr: Covered, names: Names) -> Value:
        block = self.expr(expr.block, names)
        inner, each = self._among(expr.binder, expr.where, names)
        if not is_a(block.type, "block") or not is_a(inner[expr.binder.name], "block"):
            raise RuleError(expr.line, "covered takes an event or a part, and the blocks that may cover it")

        def run(world: World, env: Env) -> timedelta | None:
            held: Block | None = block.run(world, env)
            if held is None:
                return None
            others: list[Block] = [bound[expr.binder.name] for bound in each(world, env)]
            return union(
                (max(held.start, other.start), min(held.end, other.end)) for other in others if held.overlaps(other)
            )

        return Value("duration", run)

    def _could_start(self, expr: CouldStart, names: Names) -> Value:
        given = self._stretch("could_start", expr, names)
        guards = self.guards

        def run(world: World, env: Env) -> bool | None:
            values = [each(world, env) for each in given]
            if any(value is None for value in values):
                return None
            return any(True for _ in places(world, guards, world.trial(values[0]), *values[1:]))

        return Value("flag", run)

    def _stretch(self, what: str, expr: CouldStart | Place, names: Names) -> list[Run]:
        """The part or step to try, from when, before when, and how long."""
        thing = self.expr(expr.part, names)
        if thing.type not in {"part", "step"}:
            raise RuleError(expr.line, f"{what} takes a part or a step, not a {thing.type}")
        bounds = [self.expr(each, names) for each in (expr.after, expr.before, expr.lasting)]
        if [bound.type for bound in bounds] != ["time", "time", "duration"]:
            raise RuleError(expr.line, f"{what} takes two times and a length")
        return [each.run for each in (thing, *bounds)]

    def _place(self, expr: Place, names: Names) -> Value:
        given = self._stretch("a place", expr, names)
        if expr.name in names or expr.name in self.globals:
            raise RuleError(expr.line, f"{expr.name} already is the name of something")
        wanted = self._flag(expr.where, {**names, expr.name: "part"}) if expr.where is not None else None
        leaving = None
        if expr.without is not None:
            inner, leaving = self._among(expr.without, expr.gone, names)
            if inner[expr.without.name] != "part":
                raise RuleError(expr.line, "only parts make way")
        guards = self.guards

        def run(world: World, env: Env) -> bool | None:
            values = [each(world, env) for each in given]
            if any(value is None for value in values):
                return None
            trial = world.trial(values[0])
            if leaving is not None and expr.without is not None:
                trial.gone = frozenset(id(bound[expr.without.name]) for bound in leaving(world, env))
            for place in places(world, guards, trial, *values[1:]):
                if wanted is None or wanted(world, {**env, expr.name: place}) is True:
                    world.found = place.when()
                    return True
            return False

        return Value("flag", run)


def places(
    world: World, guards: Sequence[Rule], trial: Part, after: datetime, before: datetime, length: timedelta
) -> Iterator[Part]:
    """`trial` at every five minutes of the stretch that no guard objects to. The guard that stopped the last try is
    asked first, since it mostly stops the next one too."""
    trial.start = ceil_to_slot(after)
    order = list(guards)
    while trial.start < before:
        trial.end = trial.start + length
        stopped = next((guard for guard in order if guard.stops(world, trial)), None)
        if stopped is None:
            yield trial
        else:
            order.remove(stopped)
            order.insert(0, stopped)
        trial.start += SLOT


def compile_rulebook(source: str, words: Words = WORDS) -> Rulebook:
    return Compiler(words).rulebook(source)
