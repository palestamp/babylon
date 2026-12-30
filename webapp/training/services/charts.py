"""The geometry of the stats page's charts: positions in percent of the plot, which the template draws as HTML and SVG
(`training/partials/chart.html`). Pure: no queries, no Django."""

import math
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

DOTS = 30  # with more points than this a line shows only its last


@dataclass(frozen=True)
class Mark:
    x: str
    y: str  # from the bottom: a bar's height, a point's place
    text: str  # what the chart says when it is pointed at
    current: bool = False  # the week that isn't over


@dataclass(frozen=True)
class Chart:
    key: str
    title: str
    kind: str  # "bars" or "line"
    marks: list[Mark]
    ticks: list[tuple[str, str]]  # (place from the bottom, label)
    months: list[tuple[str, str]]  # (place from the left, label)
    bar: str = ""  # a bar's width
    path: str = ""

    @property
    def pointed(self) -> list[dict[str, float | str]]:
        """What the page's script needs of the marks."""
        return [{"x": float(mark.x), "text": mark.text} for mark in self.marks]

    @property
    def latest(self) -> str:
        return self.marks[-1].text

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


def months(weeks: Sequence[date]) -> list[tuple[str, str]]:
    """The months' names where they start, without those too near the next one kept (a phone's plot is 300 px wide)."""
    starts = [n for n, week in enumerate(weeks) if n == 0 or week.month != weeks[n - 1].month]
    kept: list[int] = []
    for n in reversed(starts):  # from now backwards: the latest matter most
        if n / len(weeks) < 0.94 and (not kept or (kept[-1] - n) / len(weeks) >= 0.1):
            kept.append(n)
    return [(place(n / len(weeks)), f"{weeks[n]:%b}") for n in reversed(kept)]


def stretch(first: date, last: date) -> str:
    """ "21–23 Dec", "28 Dec–2 Jan", or one day."""
    if first == last:
        return f"{first.day} {first:%b}"
    start = f"{first.day}" if first.month == last.month else f"{first.day} {first:%b}"
    return f"{start}–{last.day} {last:%b}"


def bars(
    key: str,
    title: str,
    weeks: Sequence[date],
    values: Sequence[float | None],
    say: Callable[[float], str],
    *,
    so_far: date | None = None,
    incomplete: Collection[date] = (),
) -> Chart:
    """A bar a week. None is a week nothing is known of, which is not a zero; an `incomplete` one has something
    logged, but no whole day. With `so_far` (the last day counted) the last week is the one that isn't over."""
    ticks = scale(0, max((value or 0 for value in values), default=0) or 1, whole=True)
    marks = []
    for n, (week, value) in enumerate(zip(weeks, values, strict=True)):
        current = so_far is not None and n == len(weeks) - 1
        if current and so_far is not None:
            name = f"week so far, {stretch(week, so_far)}" if so_far >= week else "week so far"
        else:
            name = f"week of {week.day} {week:%b}"
        unknown = "no complete day" if week in incomplete else "nothing logged"
        said = unknown if value is None else say(value)
        x, y = place((n + 0.5) / len(weeks)), place((value or 0) / ticks[-1])
        marks.append(Mark(x, y, f"{name}: {said}", current))
    lines = [(place(tick / ticks[-1]), tick_label(tick)) for tick in ticks]
    return Chart(key, title, "bars", marks, lines, months(weeks), bar=place(1 / len(weeks)))


def line(
    key: str, title: str, weeks: Sequence[date], points: Sequence[tuple[date, float]], say: Callable[[float], str]
) -> Chart:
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
    return Chart(key, title, "line", marks, lines, months(weeks), path=path(marks))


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
