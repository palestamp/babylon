"""The stats page: what the log, the food diary and the check-ins add up to over the last months.

Everything is read once, whatever the length (six queries), and added up here by week, Monday to Sunday in local time.
Nothing says whether a change is good: the page doesn't know what the person is after."""

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from django.contrib.auth.models import User
from django.db.models import Min, Prefetch
from django.utils import timezone

from ..models import CheckIn, CheckInMeasure, CheckInPhoto, Load, Meal, Numbers, SessionSet, SetType, loading
from . import charts, loads

PERIODS = {13: "3 months", 26: "6 months", 52: "year"}  # in weeks
SHORTEST = 6  # weeks shown at least, however new the data
EXERCISES = 8  # shown before "more"
FOOD = (  # number, title, unit
    ("kcal", "Calories a day", "kcal"),
    ("protein", "Protein a day, g", "g"),
    ("carbs", "Carbs a day, g", "g"),
    ("fat", "Fat a day, g", "g"),
)


@dataclass(frozen=True)
class Tile:
    label: str
    value: str
    detail: str


@dataclass(frozen=True)
class Progress:
    """One thing measured again and again: where it is now and how far it came in the period."""

    name: str
    now: str
    change: str
    spark: str
    exercise: int | None = None  # its pk, for the link to its history


@dataclass(frozen=True)
class Comparison:
    view: str
    first: CheckInPhoto
    last: CheckInPhoto


@dataclass(frozen=True)
class Total:
    """What a day's meals add up to in one number: as the diary says it, and how many of them have it."""

    amount: int
    meals: int


@dataclass(frozen=True)
class FoodDay:
    """A day with something logged, for the "By day" table."""

    day: date
    meals: int
    totals: list[Total | None]  # in the order of `Numbers`; None: no meal has it, which is not a zero


@dataclass(frozen=True)
class Stats:
    tiles: list[Tile]
    body: list[charts.Line]
    measures: list[Progress]
    photos: list[Comparison]
    food: list[charts.Bars]
    food_left_out: list[date]  # days with a meal that has no numbers, newest first
    food_days: list[FoodDay]  # each day with a meal, today too, newest first
    training: list[charts.Bars]
    exercises: list[Progress]
    weeks_table: list[dict[str, Any]]  # the charts' numbers by week, latest first
    food_columns: list[str]  # the titles of each of its rows' `food`


@dataclass(frozen=True)
class DoneSet:
    session: int
    started: datetime
    finished: datetime | None
    exercise: str
    load: str  # what its kg mean
    type: str
    reps: int
    weight: Decimal | None
    exercise_id: int

    @property
    def day(self) -> date:
        return timezone.localtime(self.started).date()


def monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def signed(change: float | Decimal, unit: str) -> str:
    """ "+2.5 kg", "−1 cm", "no change"."""
    if not change:
        return "no change"
    return f"{'+' if change > 0 else '−'}{charts.label(abs(float(change)))} {unit}"


def _average(values: Iterable[float]) -> float | None:
    known = list(values)
    return sum(known) / len(known) if known else None


def _by_exercise(sets: Sequence[DoneSet]) -> list[Progress]:
    """The heaviest working set of each visit, per exercise, those done most often first. A bodyweight exercise goes by
    its added load, or by its reps while it has none; an assisted one by the least help. Only visits whose kg mean what the
    latest one's do are compared."""
    visits: dict[str, dict[int, list[DoneSet]]] = defaultdict(lambda: defaultdict(list))
    for done in sets:
        if done.type == SetType.WORKING:
            visits[done.exercise][done.session].append(done)
    rows = []
    for name, sessions in sorted(visits.items(), key=lambda item: (-len(item[1]), item[0])):
        load = [*sessions.values()][-1][-1].load
        alike = [same for session in sessions.values() if (same := [done for done in session if done.load == load])]
        loaded = any(done.weight for session in alike for done in session)
        if not loaded and load not in (Load.ADDED, Load.ASSISTANCE):
            continue  # done, but never with a weight written down
        best = [max(session, key=lambda done: (loads.heavier(done.weight, done.load), done.reps)) for session in alike]
        first, last = best[0], best[-1]
        change = (last.weight or Decimal(0)) - (first.weight or Decimal(0))
        now = loads.performed(last.reps, last.weight, load) if loaded else f"{last.reps} reps"
        if len(best) == 1:
            said = "once"
        elif change and load == Load.ASSISTANCE:
            said = f"{loads.kg(abs(change))} kg {'more' if change > 0 else 'less'} assistance"
        elif change:
            said = signed(change, "kg")
        else:
            said = signed(last.reps - first.reps, "reps" if abs(last.reps - first.reps) != 1 else "rep")
        points = [(done.day, float(done.weight or 0) if loaded else float(done.reps)) for done in best]
        rows.append(Progress(name, now, said, charts.spark(points), last.exercise_id))
    return rows


def _by_part(check_ins: Sequence[CheckIn]) -> list[Progress]:
    """Each measurement taken, in the order of the form."""
    taken: dict[str, list[tuple[date, float]]] = defaultdict(list)
    for entry in check_ins:
        for measure in entry.measures.all():
            taken[measure.part].append((entry.day, float(measure.cm)))
    return [
        Progress(
            name=part.label,
            now=f"{charts.label(points[-1][1])} cm",
            change=signed(round(points[-1][1] - points[0][1], 2), "cm") if len(points) > 1 else "once",
            spark=charts.spark(points),
        )
        for part in CheckInMeasure.Part
        if (points := taken.get(part.value))
    ]


def _comparisons(check_ins: Sequence[CheckIn]) -> list[Comparison]:
    """The first and the last photo of each view, when they are two."""
    taken: dict[str, list[CheckInPhoto]] = defaultdict(list)
    for entry in check_ins:
        for photo in entry.photos.all():
            photo.check_in = entry
            taken[photo.view].append(photo)
    return [
        Comparison(view.label, taken[view.value][0], taken[view.value][-1])
        for view in CheckInPhoto.View
        if len(taken[view.value]) > 1
    ]


def _whole_days(days: dict[date, list[Numbers]], name: str) -> dict[date, int]:
    """The total of the days whose every meal has this number."""
    eaten = {day: [getattr(meal, name) for meal in meals] for day, meals in days.items()}
    return {day: sum(numbers) for day, numbers in eaten.items() if None not in numbers}


def _food_day(day: date, meals: Sequence[Numbers]) -> FoodDay:
    known = [[number for number in column if number is not None] for column in zip(*meals, strict=True)]
    return FoodDay(day, len(meals), [Total(sum(numbers), len(numbers)) if numbers else None for numbers in known])


def _a_day(unit: str) -> Callable[[float], str]:
    return lambda value: f"{value:,.0f} {unit} a day"


def _weekly(totals: dict[date, int], weeks: Sequence[date]) -> list[float | None]:
    """The average day of each week; None for a week without one."""
    by_week: dict[date, list[int]] = defaultdict(list)
    for day, total in totals.items():
        by_week[monday(day)].append(total)
    return [_average(by_week[week]) for week in weeks]


def stats(user: User, length: int, now: datetime | None = None) -> Stats:
    """`user`'s last `length` weeks, this one included."""
    now = now or timezone.now()
    today = timezone.localtime(now).date()
    this_week = monday(today)
    start = this_week - timedelta(weeks=length - 1)
    since = timezone.make_aware(datetime.combine(start, datetime.min.time()))

    done = SessionSet.objects.of(user).filter(done_at__isnull=False)
    first_visit = done.aggregate(first=Min("session_exercise__session__started_at"))["first"]
    names = ("id", "started_at", "finished_at")
    sets = [
        DoneSet(session, started, finished, name, loading(kind, load)[1], *rest)
        for session, started, finished, name, kind, load, *rest in done.filter(
            session_exercise__session__started_at__gte=since
        )
        .order_by("session_exercise__session__started_at", "pk")
        .values_list(
            *(f"session_exercise__session__{name}" for name in names),
            "session_exercise__exercise__name",
            "session_exercise__exercise__kind",
            "session_exercise__load",
            "type",
            "reps",
            "weight",
            "session_exercise__exercise_id",
        )
    ]
    # to the end of today, as the diary's day: a meal may be logged a few minutes ahead
    tomorrow = timezone.make_aware(datetime.combine(today + timedelta(days=1), datetime.min.time()))
    meals = Meal.objects.of(user).filter(eaten__gte=since, eaten__lt=tomorrow)
    days: dict[date, list[Numbers]] = defaultdict(list)
    for meal in meals.only("eaten", *Numbers._fields, "source", "carbs_source", "fat_source"):
        # out-of-date numbers don't count, so their day isn't whole
        days[timezone.localtime(meal.eaten).date()].append(meal.counted)
    pictures = Prefetch("photos", queryset=CheckInPhoto.objects.defer("jpeg"))
    check_ins = list(
        CheckIn.objects.of(user).filter(day__gte=start).order_by("day").prefetch_related("measures", pictures)
    )

    # no empty months before the first thing logged
    known = [*(one.day for one in sets[:1]), *days, *(entry.day for entry in check_ins[:1])]
    begin = max(start, min([monday(day) for day in known] + [this_week - timedelta(weeks=SHORTEST - 1)]))
    weeks = [begin + timedelta(weeks=n) for n in range((this_week - begin).days // 7 + 1)]

    # ---- food: whole days only: today isn't over, and a meal without numbers makes a day look small ----
    # (each number on its own: a day without its carbs still has its calories)
    before = {day: eaten for day, eaten in days.items() if day != today}
    totals = {name: _whole_days(before, name) for name in Numbers._fields}
    whole = totals["kcal"]
    averages = {name: _weekly(found, weeks) for name, found in totals.items()}
    logged = {monday(day) for day in days}
    so_far, yesterday = today, today - timedelta(days=1)

    # ---- training ----
    visits = {one.session: one for one in sets}
    visits_in = Counter(monday(one.day) for one in visits.values())
    sets_in: Counter[date] = Counter()
    lifted: dict[date, Decimal] = defaultdict(Decimal)
    for one in sets:
        if one.type == SetType.WORKING:
            sets_in[monday(one.day)] += 1
            lifted[monday(one.day)] += loads.volume(one.reps, one.weight, one.load)
    # rounded once, so that the chart and the table say the same
    lifted_in = {week: int(kg.quantize(Decimal(1), ROUND_HALF_UP)) for week, kg in lifted.items()}
    lengths = [one.finished - one.started for one in visits.values() if one.finished]

    weights = [(entry.day, float(entry.weight)) for entry in check_ins if entry.weight is not None]

    # calories and protein always, what is optional once a day has it
    food_columns = [name for name, _, _ in FOOD if name in ("kcal", "protein") or totals[name]]

    tiles = []
    if visits and first_visit:
        span = (today - max(start, timezone.localtime(first_visit).date())).days + 1
        detail = f"{len(visits) / max(span / 7, 1):.1f} a week"
        if lengths:
            detail += f", {round(sum(lengths, timedelta()).total_seconds() / len(lengths) / 60)} min each"
        tiles.append(Tile("gym visits", str(len(visits)), detail))
    if weights:
        first_day = weights[0][0]
        change = signed(round(weights[-1][1] - weights[0][1], 2), "kg")
        detail = f"{change} since {first_day.day} {first_day:%b}" if len(weights) > 1 else "weighed once"
        tiles.append(Tile("weight", f"{charts.label(weights[-1][1])} kg", detail))
    if whole:
        over = f"a day, over {len(whole)} day{'s' if len(whole) != 1 else ''}"
        tiles.append(Tile("calories", f"{sum(whole.values()) / len(whole):,.0f} kcal", over))
        tiles.append(Tile("protein", f"{sum(totals['protein'].values()) / len(whole):,.0f} g", over))

    return Stats(
        tiles=tiles,
        body=[charts.line("weight", "Weight, kg", weeks, weights, lambda v: f"{charts.label(v)} kg")]
        if len(weights) > 1
        else [],
        measures=_by_part(check_ins),
        photos=_comparisons(check_ins),
        food=[
            charts.bars(
                name,
                title,
                weeks,
                averages[name],
                _a_day(unit),
                so_far=yesterday,
                incomplete=logged,
            )
            for name, title, unit in FOOD
            if totals[name]
        ],
        food_left_out=sorted((day for day in days if day != today and day not in whole), reverse=True),
        food_days=[_food_day(day, days[day]) for day in sorted(days, reverse=True)],
        training=[
            charts.bars(
                "visits",
                "Visits",
                weeks,
                [visits_in[w] for w in weeks],
                lambda v: f"{v} visit{'s' if v != 1 else ''}",
                so_far=so_far,
            ),
            charts.bars(
                "sets",
                "Working sets",
                weeks,
                [sets_in[w] for w in weeks],
                lambda v: f"{v} set{'s' if v != 1 else ''}",
                so_far=so_far,
            ),
            charts.bars(
                "lifted",
                "Lifted, kg",
                weeks,
                [lifted_in.get(w, 0) for w in weeks],
                lambda v: f"{v:,.0f} kg",
                so_far=so_far,
            ),
        ]
        if sets
        else [],
        exercises=_by_exercise(sets),
        weeks_table=[
            {
                "week": week,
                "visits": visits_in[week],
                "sets": sets_in[week],
                "lifted": f"{lifted_in.get(week, 0):,}",
                "food": ["" if (eaten := averages[name][place]) is None else f"{eaten:,.0f}" for name in food_columns],
            }
            for place, week in reversed(list(enumerate(weeks)))
        ]
        if sets or any(totals.values())
        else [],
        food_columns=[title for name, title, _ in FOOD if name in food_columns],
    )
