"""Reading a rulebook: text in, a syntax tree out. The package docstring describes the language."""

import re
from dataclasses import dataclass, field
from datetime import date, time, timedelta
from typing import Any, NoReturn

UNITS = {
    "min": timedelta(minutes=1),
    "h": timedelta(hours=1),
    "day": timedelta(days=1),
    "days": timedelta(days=1),
}
COMPARISONS = ("=", "!=", "<", "<=", ">", ">=")
RESERVED = {
    *(
        "rule",
        "guard",
        "question",
        "strict",
        "define",
        "since",
        "for",
        "when",
        "unless",
        "must",
        "never",
        "yields",
        "to",
    ),
    *("and", "or", "not", "iff", "in", "is", "overlaps", "else", "where", "none", "yes", "no"),
    *("by", "from", "before", "lasting"),
}


class RuleError(Exception):
    """Something a rulebook says that makes no sense, and the line it says it on."""

    def __init__(self, line: int, message: str) -> None:
        super().__init__(f"line {line}: {message}")
        self.line = line


# --- the syntax tree


@dataclass(frozen=True)
class Expr:
    line: int


@dataclass(frozen=True)
class Literal(Expr):
    value: Any
    type: str


@dataclass(frozen=True)
class Name(Expr):
    name: str


@dataclass(frozen=True)
class Member(Expr):
    """`of.name`"""

    of: Expr
    name: str


@dataclass(frozen=True)
class Call(Expr):
    name: str
    args: tuple[Expr, ...]


@dataclass(frozen=True)
class Binary(Expr):
    op: str
    left: Expr
    right: Expr


@dataclass(frozen=True)
class Not(Expr):
    of: Expr


@dataclass(frozen=True)
class IsNone(Expr):
    of: Expr


@dataclass(frozen=True)
class Binder:
    """`part p`, `part p in a.later` or `p in a.later`: a name for each thing in turn."""

    line: int
    type: str | None
    name: str
    among: Expr | None


@dataclass(frozen=True)
class Gather(Expr):
    """`sum(value for binder where condition)`, and count, some, min and max likewise."""

    kind: str
    value: Expr | None
    binder: Binder
    where: Expr | None


@dataclass(frozen=True)
class Covered(Expr):
    """`covered(block by binder where condition)`: how much of its time those blocks hold together."""

    block: Expr
    binder: Binder
    where: Expr | None


@dataclass(frozen=True)
class CouldStart(Expr):
    """`could_start(part, from T, before T, lasting D)`: whether some time in between passes every guard."""

    part: Expr
    after: Expr
    before: Expr
    lasting: Expr


@dataclass(frozen=True)
class Place(Expr):
    """`some(place x for part, from T, before T, lasting D, without part q where C, where C)`: whether the part could
    be somewhere else: a time that passes every guard, once the parts after `without` have made way."""

    name: str
    part: Expr
    after: Expr
    before: Expr
    lasting: Expr
    without: Binder | None
    gone: Expr | None  # which of those make way
    where: Expr | None


@dataclass(frozen=True)
class Clause:
    """One `when`, `unless`, `must` or `never` line. `text` is how the rulebook puts it."""

    kind: str
    expr: Expr
    text: str


@dataclass(frozen=True)
class RuleText:
    """A rule as written."""

    line: int
    name: str
    guard: bool
    strict: bool
    question: bool
    sentences: tuple[str, ...]
    since: date | None
    pr: int | None
    binders: tuple[Binder, ...]
    conditions: tuple[Clause, ...]
    demands: tuple[Clause, ...]
    yields_to: Expr | None


@dataclass(frozen=True)
class Definition:
    """`define name(type a, type b) = expression`"""

    line: int
    name: str
    params: tuple[tuple[str, str], ...]  # (type, name)
    body: Expr


@dataclass
class RulebookText:
    definitions: list[Definition] = field(default_factory=list)
    rules: list[RuleText] = field(default_factory=list)


# --- tokens


@dataclass(frozen=True)
class Token:
    kind: str  # text, date, clock, number, name, symbol or end
    value: str
    line: int
    start: int
    stop: int


_TOKEN = re.compile(
    r"""(?P<skip>\s+|\#[^\n]*)
      | (?P<text>"[^"]*")
      | (?P<date>\d{4}-\d{2}-\d{2})
      | (?P<clock>\d{1,2}:\d{2})
      | (?P<number>\d+)
      | (?P<name>[A-Za-z_]\w*(?:-[A-Za-z_]\w*)*)
      | (?P<symbol><=|>=|!=|[=<>+*/().,-])""",
    re.VERBOSE,
)


def tokens(source: str) -> list[Token]:
    found: list[Token] = []
    at, line = 0, 1
    while at < len(source):
        match = _TOKEN.match(source, at)
        if match is None:
            what = "a quote that is never closed" if source[at] == '"' else f"unexpected {source[at]!r}"
            raise RuleError(line, what)
        kind = str(match.lastgroup)
        if kind != "skip":
            found.append(Token(kind, match.group(), line, match.start(), match.end()))
        line += match.group().count("\n")
        at = match.end()
    found.append(Token("end", "the end of the rulebook", line, at, at))
    return found


# --- the parser: one method per construct, loosest binding first


class Parser:
    def __init__(self, source: str) -> None:
        self.source = source
        self.tokens = tokens(source)
        self.at = 0

    # --- looking at tokens

    @property
    def token(self) -> Token:
        return self.tokens[self.at]

    def _fail(self, wanted: str) -> NoReturn:
        raise RuleError(self.token.line, f"expected {wanted}, found {self.token.value}")

    def _next(self) -> Token:
        token = self.token
        self.at += 1
        return token

    def _sees(self, *values: str) -> bool:
        return self.token.kind in {"name", "symbol"} and self.token.value in values

    def _takes(self, *values: str) -> bool:
        if self._sees(*values):
            self.at += 1
            return True
        return False

    def _expect(self, value: str) -> Token:
        if not self._sees(value):
            self._fail(f"'{value}'")
        return self._next()

    def _name(self, what: str) -> str:
        if self.token.kind != "name" or self.token.value in RESERVED:
            self._fail(what)
        return self._next().value

    def _kind(self, kind: str, what: str) -> str:
        if self.token.kind != kind:
            self._fail(what)
        return self._next().value

    # --- statements

    def rulebook(self) -> RulebookText:
        book = RulebookText()
        while self.token.kind != "end":
            if self._sees("define"):
                book.definitions.append(self._definition())
            elif self._sees("rule", "guard", "question", "strict"):
                book.rules.append(self._rule())
            else:
                self._fail("'rule', 'guard', 'question' or 'define'")
        return book

    def _definition(self) -> Definition:
        line = self._expect("define").line
        name = self._name("the name of the definition")
        self._expect("(")
        params = [(self._name("a type"), self._name("a name"))]
        while self._takes(","):
            params.append((self._name("a type"), self._name("a name")))
        self._expect(")")
        self._expect("=")
        return Definition(line, name, tuple(params), self.expression())

    def _rule(self) -> RuleText:
        line = self.token.line
        strict = self._takes("strict")
        if not self._sees("rule", "guard") and (strict or not self._sees("question")):
            self._fail("'rule' or 'guard'")
        start = self._next()
        name = self._name("the name of the rule")
        sentences = [self._sentence()]
        while self.token.kind == "text":
            sentences.append(self._sentence())
        since, pr = self._since() if self._takes("since") else (None, None)
        binders: list[Binder] = []
        if self._takes("for"):
            binders.append(self._binder())
            while self._takes(","):
                binders.append(self._binder())
        conditions, demands = [], []
        while self._sees("when", "unless"):
            conditions.append(self._clause())
        while self._sees("must", "never"):
            demands.append(self._clause())
        if not demands:
            self._fail("'must' or 'never'")
        yields_to = None
        if self._takes("yields"):
            self._expect("to")
            if strict:
                raise RuleError(line, "a strict rule yields to nothing")
            yields_to = self.expression()
        return RuleText(
            line,
            name,
            start.value == "guard",
            strict,
            start.value == "question",
            tuple(sentences),
            since,
            pr,
            tuple(binders),
            tuple(conditions),
            tuple(demands),
            yields_to,
        )

    def _sentence(self) -> str:
        return " ".join(self._kind("text", "the rule in one sentence, in quotes")[1:-1].split())

    def _since(self) -> tuple[date, int | None]:
        line = self.token.line
        text = self._kind("date", "a date, like 2026-12-19")
        try:
            day = date.fromisoformat(text)
        except ValueError:
            raise RuleError(line, f"{text} is not a date") from None
        return day, int(self._kind("number", "the number of a pull request")) if self._takes("PR") else None

    def _clause(self) -> Clause:
        kind = self._next().value
        start = self.token.start
        expr = self.expression()
        text = self.source[start : self.tokens[self.at - 1].stop]
        return Clause(kind, expr, " ".join(re.sub(r"#[^\n]*", "", text).split()))

    def _binder(self) -> Binder:
        line = self.token.line
        first = self._name("a type and a name, like 'part p'")
        if self._takes("in"):
            return Binder(line, None, first, self._fallback())
        name = self._name(f"a name for the {first}")
        return Binder(line, first, name, self._fallback() if self._takes("in") else None)

    # --- expressions

    def expression(self) -> Expr:
        left = self._or()
        while self._sees("iff"):
            left = Binary(self._next().line, "iff", left, self._or())
        return left

    def _or(self) -> Expr:
        left = self._and()
        while self._sees("or"):
            left = Binary(self._next().line, "or", left, self._and())
        return left

    def _and(self) -> Expr:
        left = self._not()
        while self._sees("and"):
            left = Binary(self._next().line, "and", left, self._not())
        return left

    def _not(self) -> Expr:
        if self._sees("not"):
            return Not(self._next().line, self._not())
        return self._comparison()

    def _comparison(self) -> Expr:
        left = self._fallback()
        if self._sees(*COMPARISONS, "in", "overlaps"):
            token = self._next()
            return Binary(token.line, token.value, left, self._fallback())
        if self._sees("is"):
            line = self._next().line
            negated = self._takes("not")
            self._expect("none")
            return Not(line, IsNone(line, left)) if negated else IsNone(line, left)
        return left

    def _fallback(self) -> Expr:
        left = self._sum()
        while self._sees("else"):
            left = Binary(self._next().line, "else", left, self._sum())
        return left

    def _sum(self) -> Expr:
        left = self._product()
        while self._sees("+", "-"):
            token = self._next()
            left = Binary(token.line, token.value, left, self._product())
        return left

    def _product(self) -> Expr:
        left = self._member()
        while self._sees("*", "/"):
            token = self._next()
            left = Binary(token.line, token.value, left, self._member())
        return left

    def _member(self) -> Expr:
        expr = self._atom()
        while self._sees("."):
            line = self._next().line
            expr = Member(line, expr, self._name("the name of a fact"))
        return expr

    def _atom(self) -> Expr:
        token = self.token
        if self._takes("("):
            inner = self.expression()
            self._expect(")")
            return inner
        if token.kind == "number":
            return self._number()
        if token.kind == "clock":
            hours, minutes = self._next().value.split(":")
            try:
                return Literal(token.line, time(int(hours), int(minutes)), "clock")
            except ValueError:
                raise RuleError(token.line, f"{token.value} is not a time of day") from None
        if token.kind == "text":
            return Literal(token.line, self._next().value[1:-1], "text")
        if self._sees("yes", "no"):
            return Literal(token.line, self._next().value == "yes", "flag")
        name = self._name("a value")
        if not self._takes("("):
            return Name(token.line, name)
        expr = self._called(name, token.line)
        self._expect(")")
        return expr

    def _number(self) -> Literal:
        token = self._next()
        value = int(token.value)
        if self.token.kind == "name" and self.token.value in UNITS:
            return Literal(token.line, value * UNITS[self._next().value], "duration")
        return Literal(token.line, value, "number")

    def _called(self, name: str, line: int) -> Expr:
        """What stands between the brackets of `name(...)`."""
        if name == "some" and self._sees("place"):
            return self._place(line)
        if name in {"count", "some"}:
            return Gather(line, name, None, self._binder(), self._where())
        if name == "covered":
            block = self.expression()
            self._expect("by")
            return Covered(line, block, self._binder(), self._where())
        if name == "could_start":
            return self._could_start(line)
        args = [self.expression()]
        if name in {"sum", "min", "max"} and self._takes("for"):
            return Gather(line, name, args[0], self._binder(), self._where())
        while self._takes(","):
            args.append(self.expression())
        return Call(line, name, tuple(args))

    def _where(self) -> Expr | None:
        return self.expression() if self._takes("where") else None

    def _could_start(self, line: int) -> CouldStart:
        return CouldStart(line, self.expression(), *self._stretch())

    def _stretch(self) -> tuple[Expr, Expr, Expr]:
        """`, from T, before T, lasting D`"""
        bounds = []
        for word in ("from", "before", "lasting"):
            self._expect(",")
            self._expect(word)
            bounds.append(self.expression())
        return bounds[0], bounds[1], bounds[2]

    def _place(self, line: int) -> Place:
        self._expect("place")
        name = self._name("a name for the place")
        self._expect("for")
        part = self.expression()
        after, before, lasting = self._stretch()
        without = gone = where = None
        if self._takes(","):
            if self._takes("without"):
                without, gone = self._binder(), self._where()
                if self._takes(","):
                    where = self._sure_where()
            else:
                where = self._sure_where()
        return Place(line, name, part, after, before, lasting, without, gone, where)

    def _sure_where(self) -> Expr:
        self._expect("where")
        return self.expression()


def parse(source: str) -> RulebookText:
    return Parser(source).rulebook()
