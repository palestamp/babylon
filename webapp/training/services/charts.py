"""The geometry of the stats page's charts: positions in percent of the plot, which the templates draw as HTML and SVG
(`training/partials/bars.html`, `chart.html`). Pure: no queries, no Django."""

import math
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

DOTS = 30  # with more points than this a line shows only its last
NARROWEST = 19  # the narrowest plot of bars, in ems of the numbers above them (three side by side on a tablet)
ROOM = 0.25  # em between two of those numbers
MONTHS = (0.17, 0.87)  # how far apart the months' names are under such a plot, and where the last one may start


@dataclass(frozen=True)
class Mark:
    x: str
    y: str  # from the bottom: a bar's height, a point's place
    text: str  # what the chart says when it is pointed at
    current: bool = False  # the week that isn't over
    number: str = ""  # written above a bar, when there is room
    half: str = ""  # half of that number's width, in em, to keep it inside the plot
    zero: bool = False  # a known zero, which is not the same as nothing known


@dataclass(frozen=True)
class Chart:
    key: str
    title: str
    marks: list[Mark]
    ticks: list[tuple[str, str]]  # (place from the bottom, label); none when the bars say their numbers
    months: list[tuple[str, str]]  # (place from the left, label)

    @property
    def pointed(self) -> list[dict[str, float | str]]:
        """What the page's script needs of the marks."""
        return [{"x": float(mark.x), "text": mark.text} for mark in self.marks]

    @property
    def latest(self) -> str:
        return self.marks[-1].text


@dataclass(frozen=True)
class Bars(Chart):
    bar: str  # a bar's width
    key_to_gaps: str  # what a week without a number means, when it isn't written


@dataclass(frozen=True)
class Line(Chart):
    path: str

    @property
    def dots(self) -> list[Mark]:
        return self.marks if len(self.marks) <= DOTS else self.marks[-1:]


def place(share: float) -> str:
    return f"{share * 100:.2f}"


def scale(low: float, high: float, *, whole: bool = False) -> list[float]:
    """About four round numbers from at most `low` to at least `high`."""
    raw = (high - low) / 3 or 0.5
    power = 10 ** math.floor(math.log10(raw))
    step = next(size * power for size in (1, 2, 5, 10) if size * power >= raw * 0.999)
    if whole:
        step = max(step, 1)
    first, last = math.floor(low / step + 1e-9), math.ceil(high / step - 1e-9)
    return [n * step for n in range(first, max(last, first + 1) + 1)]


def label(number: float) -> str:
    return f"{round(number, 2):,g}" if abs(number) < 1000 else f"{number:,.0f}"


def tick_label(number: float) -> str:
    return f"{number / 1000:g}k" if number >= 10_000 else label(number)


def months(weeks: Sequence[date], apart: float = 0.1, end: float = 0.94) -> list[tuple[str, str]]:
    """The months' names where they start, without those nearer than `apart` to the next one kept or starting
    after `end` (shares of the plot, which is 300 px wide on a phone)."""
    starts = [n for n, week in enumerate(weeks) if n == 0 or week.month != weeks[n - 1].month]
    kept: list[int] = []
    for n in reversed(starts):  # from now backwards: the latest matter most
        if n / len(weeks) < end and (not kept or (kept[-1] - n) / len(weeks) >= apart):
            kept.append(n)
    return [(place(n / len(weeks)), f"{weeks[n]:%b}") for n in reversed(kept)]


def stretch(first: date, last: date) -> str:
    """ "21–23 Dec", "28 Dec–2 Jan", or one day."""
    if first == last:
        return f"{first.day} {first:%b}"
    start = f"{first.day}" if first.month == last.month else f"{first.day} {first:%b}"
    return f"{start}–{last.day} {last:%b}"


def width(number: str) -> float:
    """About how wide a number is, in em (Inter's digits; a comma is narrow)."""
    return sum(0.3 if sign in ",." else 0.64 for sign in number)


def fits(numbers: Sequence[str]) -> bool:
    """Whether the numbers, one a week (empty: not written), have room beside each other in the narrowest plot. One at
    an end is moved inside it, as the page does."""
    end = -ROOM
    for n, number in enumerate(numbers):
        if not number:
            continue
        half = width(number) / 2
        middle = min(max((n + 0.5) / len(numbers) * NARROWEST, half), NARROWEST - half)
        if middle - half < end + ROOM:
            return False
        end = middle + half
    return True


def written(values: Sequence[float | None]) -> list[str]:
    """What is written above the weeks: every number ("–" for an unknown one), or without the zeros and the unknown when
    only so there is room, or nothing."""
    every = ["–" if value is None else f"{value:,.0f}" for value in values]
    some = [number if value else "" for number, value in zip(every, values, strict=True)]
    return next((numbers for numbers in (every, some) if fits(numbers)), [""] * len(values))


def bars(
    key: str,
    title: str,
    weeks: Sequence[date],
    values: Sequence[float | None],
    say: Callable[[float], str],
    *,
    so_far: date | None = None,
    incomplete: Collection[date] = (),
) -> Bars:
    """A bar a week, each with its number above it where they all have room, else with a few ticks. None is a week nothing is known of, which is not a zero; an `incomplete` one has something
    logged, but no whole day. With `so_far` (the last day counted) the last week is the one that isn't over."""
    highest = max((value or 0 for value in values), default=0) or 1
    numbers = written(values)
    dense = any(values) and not any(numbers)
    ticks = scale(0, highest, whole=True) if dense else []
    top = ticks[-1] if ticks else highest
    marks = []
    for n, (week, value) in enumerate(zip(weeks, values, strict=True)):
        current = so_far is not None and n == len(weeks) - 1
        if current and so_far is not None:
            name = f"week so far, {stretch(week, so_far)}" if so_far >= week else "week so far"
        else:
            name = f"week of {week.day} {week:%b}"
        unknown = "no complete day" if week in incomplete else "nothing logged"
        said = unknown if value is None else say(value)
        x, y = place((n + 0.5) / len(weeks)), place((value or 0) / top)
        half = f"{width(numbers[n]) / 2:.2f}"
        marks.append(Mark(x, y, f"{name}: {said}", current, numbers[n], half, zero=value == 0))
    lines = [(place(tick / top), tick_label(tick)) for tick in ticks]
    silent = [value for value, number in zip(values, numbers, strict=True) if not number]
    gaps = [
        said for said, there in (("a thin line is a zero", 0 in silent), ("a gap is unknown", None in silent)) if there
    ]
    key_to_gaps = f"{'; '.join(gaps).capitalize()}." if gaps else ""
    return Bars(key, title, marks, lines, months(weeks, *MONTHS), bar=place(1 / len(weeks)), key_to_gaps=key_to_gaps)


def line(
    key: str, title: str, weeks: Sequence[date], points: Sequence[tuple[date, float]], say: Callable[[float], str]
) -> Line:
    """Points in time, oldest first, over the same stretch as the bars of `weeks`; its scale doesn't start at zero."""
    values = [value for _, value in points]
    ticks = scale(min(values), max(values))
    days = ((weeks[-1] + timedelta(weeks=1)) - weeks[0]).days
    marks = [
        Mark(
            x=place(((day - weeks[0]).days + 0.5) / days),
            y=place((value - ticks[0]) / (ticks[-1] - ticks[0])),
            text=f"{day.day} {day:%b}: {say(value)}",
        )
        for day, value in points
    ]
    lines = [(place((tick - ticks[0]) / (ticks[-1] - ticks[0])), label(tick)) for tick in ticks]
    return Line(key, title, marks, lines, months(weeks), path=path(marks))


def path(marks: Sequence[Mark]) -> str:
    """An SVG path through the marks, in a 100 × 100 box."""
    return "M" + " L".join(f"{mark.x} {100 - float(mark.y):.2f}" for mark in marks)


def spark(points: Sequence[tuple[date, float]]) -> str:
    """A small line of its own scale, as an SVG path in a 100 × 100 box; empty for fewer than two days."""
    if len(points) < 2 or points[0][0] == points[-1][0]:
        return ""
    start, days = points[0][0], (points[-1][0] - points[0][0]).days
    low, high = min(v for _, v in points), max(v for _, v in points)
    span = high - low
    marks = [
        Mark(place((day - start).days / days), place(0.1 + 0.8 * (value - low) / span if span else 0.5), "")
        for day, value in points
    ]
    return path(marks)
