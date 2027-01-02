"""The tools that read the plan."""

import typing as t
from datetime import datetime, time, timedelta

from django.utils import timezone

from webapp.mcp_server.registry import Args, ToolError
from webapp.mcp_server.text import tsv

from ..models import EventTime, Series, Step, StepPart
from ..services import scheduler
from ..services.amounts import work_left
from ..services.overview import Standing, label_rows, standings
from ..solver import in_minutes
from ..step_panel import NO_TIME
from .forms import WEEKDAYS, Data
from .text import day_name, flags, footer, step_label, when

DAY_START = time(6)  # free time is looked for 06:00-24:00, like the week page

PLAN_HEADER = ["day", "start", "end", "min", "series", "kind", "title", "step", "part", "occurrence", "flags", "why"]
SERIES_HEADER = [
    "id",
    "kind",
    "title",
    "priority",
    "draining",
    "when",
    "steps_done",
    "next",
    "deadline",
    "status",
    "label",
]
LABELS_HEADER = ["id", "name", "covers", "chains"]
STEPS_HEADER = [
    "id",
    "place",
    "title",
    "min",
    "state",
    "start",
    "end",
    "deadline",
    "flags",
    "why",
    "amount",
    "description",
]


def _midnight(moment: datetime, days: int = 0) -> datetime:
    """The start of a local day, `days` later."""
    return datetime.combine(moment.date() + timedelta(days=days), time.min, timezone.get_current_timezone())


def _range(data: Data) -> tuple[datetime, datetime]:
    start = _midnight(timezone.localtime(data["start"]))
    return start, _midnight(start, data["days"])


def _unread(result: scheduler.Plan) -> list[str]:
    """What the plan doesn't know."""
    return [f"warning: {result.warning}"] if result.warning else []


def _problems(snapshot: scheduler.Snapshot, result: scheduler.Plan, series: Series | None = None) -> list[str]:
    """Steps that can't be placed or are late, and why (for one series, or all)."""
    titles = {s.pk: s.title for s in snapshot.series if series is None or s.pk == series.pk}
    lines = _unread(result)
    for step in result.unplaceable:
        if step.series_id in titles:
            reason = result.placements[step.pk].reason or NO_TIME
            lines.append(f"cannot place: t{step.pk} {titles[step.series_id]} – {step_label(step)}: {reason}")
    for step in result.late:
        if step.series_id in titles:
            reason = result.placements[step.pk].reason
            line = f"late: t{step.pk} {titles[step.series_id]} – {step_label(step)}"
            lines.append(f"{line}: {reason}" if reason else line)
    for pk, notes in result.notes.items():
        if pk in titles:
            lines.extend(f"note s{pk}: {note}" for note in notes)
    return lines


def _when(o: scheduler.Occurrence | scheduler.LabelOccurrence) -> list[object]:
    return [day_name(o.start), when(o.start), when(o.end), o.minutes]


def planner_plan(data: Data, _args: Args) -> str:
    start, end = _range(data)
    snapshot, result = scheduler.current_synced()
    entries = [
        (
            o.start,
            [
                *_when(o),
                f"s{o.series.pk}",
                o.series.kind,
                o.series.title,
                f"t{o.step.pk} {step_label(o.step)}" if o.step is not None else "",
                f"p{o.part_pk} {o.part}/{o.parts}" if o.step is not None and o.part_pk else "",
                when(o.key) if o.step is None else "",
                flags(
                    ("overlaps", o.overlaps),
                    ("google", o.series.imported),
                    ("pinned", o.pinned),
                    ("late", o.late),
                    ("no room", o.no_room),
                    ("done", o.done),
                ),
                o.why,
            ],
        )
        for o in result.occurrences
        if o.end > start and o.start < end
    ]
    entries += [
        (
            o.start,
            [*_when(o), f"h{o.time.pk}", "label", o.label.name, "", "", when(o.key), flags(("pinned", o.pinned)), ""],
        )
        for o in result.label_times
        if o.end > start and o.start < end
    ]
    rows = [row for _, row in sorted(entries, key=lambda entry: entry[0])]
    return tsv(PLAN_HEADER, rows) + footer(
        [f"{len(rows)} entries from {when(start)} to {when(end)}", *_problems(snapshot, result)]
    )


def _repeats(timed: Series | EventTime) -> str:
    until = f" until {when(timed.until)}" if timed.until else ""
    return f"{timed.rrule} from {when(timed.start)} for {timed.duration_minutes} min{until}"


def _rule(series: Series, times: t.Iterable[EventTime] = ()) -> str:
    if series.kind == Series.Kind.SINGLE:
        return f"{when(series.start)} for {series.duration_minutes} min"
    if series.kind == Series.Kind.RECURRING:
        return "; ".join([_repeats(series), *(f"e{given.pk} {_repeats(given)}" for given in times)])
    if series.kind == Series.Kind.BUSY:
        return "when the work calendar is busy"
    days = ",".join(WEEKDAYS[int(d)] for d in series.allowed_weekdays)
    return f"{days}{' spread' if series.spread else ''}"


def _status(standing: Standing) -> str:
    said = [
        "from Google Calendar, read-only" if standing.series.imported else "",
        "cannot place" if standing.unplaceable else "",
        "late" if standing.late else "",
        *(f"waits for {title}" for title in standing.waiting_for),
    ]
    return "; ".join(filter(None, said))


def _label(series: Series) -> str:
    if series.label is None:
        return ""
    return f"l{series.label.pk} {series.label.name}"


def planner_labels(_data: Data, _args: Args) -> str:
    rows = [
        [
            f"l{row.label.pk}",
            row.label.name,
            row.covers or "; ".join(f"h{given.pk} {times}" for given, times in row.times) or "nothing yet",
            ", ".join(f"s{chain.pk} {chain.title}" for chain in row.chains),
        ]
        for row in label_rows(timezone.now())
    ]
    return tsv(LABELS_HEADER, rows) + footer([f"{len(rows)} labels, and default (all time) for the other chains"])


def planner_series(_data: Data, _args: Args) -> str:
    now = timezone.now()
    snapshot, result = scheduler.current_synced(now)
    rows = [
        [
            f"s{s.series.pk}",
            s.series.kind,
            s.series.title,
            s.series.priority,
            "yes" if s.series.draining else "",
            _rule(s.series, [given for given in snapshot.event_times if given.series_id == s.series.pk]),
            f"{s.done}/{s.steps}" if s.series.kind == Series.Kind.CHAIN else "",
            when(s.next),
            when(s.series.deadline),
            _status(s),
            _label(s.series),
        ]
        for s in sorted(standings(snapshot, result, now), key=lambda s: (-s.series.priority, s.series.title))
    ]
    return tsv(SERIES_HEADER, rows) + footer([f"{len(rows)} series", *_unread(result)])


def _amount(step: Step, parts: list[StepPart]) -> str:
    left = work_left(step, parts)
    if left is None:
        return ""
    return f"{step.amount} {step.unit}" + (f", {left.amount} left" if step.done_at is None else "")


def planner_steps(data: Data, _args: Args) -> str:
    series: Series = data["series"]
    if series.kind != Series.Kind.CHAIN:
        raise ToolError(f"s{series.pk} is a {series.kind} event, not a chain: it has no steps.")
    snapshot, result = scheduler.current_synced()
    rows: list[list[object]] = []
    parts: dict[int, list[StepPart]] = {}
    for stored in snapshot.parts:
        parts.setdefault(stored.step_id, []).append(stored)
    for step in sorted((s for s in snapshot.steps if s.series_id == series.pk), key=lambda s: s.position):
        placement = result.placements[step.pk]
        own = parts.get(step.pk, [])
        amounts = {stored.pk: stored.amount for stored in own}
        rows.append(
            [
                f"t{step.pk}",
                step.position,
                step.title,
                step.duration_minutes,
                f"done {when(step.done_at)}" if step.done_at else "open",
                when(placement.start),
                when(placement.end),
                when(step.deadline),
                flags(("late", placement.late), ("cannot place", placement.unplaceable)),
                placement.reason,
                _amount(step, own),
                step.description,
            ]
        )
        rows += [
            [
                f"p{part.pk}" if part.pk else "",
                f"{step.position}.{n}",
                "",
                in_minutes(part.length),
                "done" if part.done else "",
                when(part.start),
                when(part.end),
                "",
                flags(("pinned", part.pinned), ("late", part.late), ("no room", part.no_room)),
                part.why,
                f"{amount} {step.unit}" if (amount := amounts.get(part.pk or 0)) is not None else "",
                "",
            ]
            for n, part in enumerate(placement.parts, start=1)
        ]
    return tsv(STEPS_HEADER, rows) + footer(
        [f"chain s{series.pk} {series.title}: {_rule(series)}", *_problems(snapshot, result, series)]
    )


def _free(
    busy: list[tuple[datetime, datetime]], opens: datetime, closes: datetime
) -> t.Iterator[tuple[datetime, datetime]]:
    """What [opens, closes) has left; `busy` is in order."""
    cursor = opens
    for start, end in [*busy, (closes, closes)]:
        if cursor < min(start, closes):
            yield cursor, min(start, closes)
        cursor = max(cursor, end)


def planner_free_time(data: Data, _args: Args) -> str:
    start, end = _range(data)
    shortest, chains_count = data["min_minutes"], not data["ignore_chains"]
    now = timezone.now()
    _, result = scheduler.current_synced(now)
    busy = sorted(
        (o.start, o.end)
        for o in result.occurrences
        if o.takes_time and o.end > start and o.start < end and (chains_count or o.step is None)
    )
    free: list[tuple[datetime, datetime]] = []
    midnight = start
    while midnight < end:
        tomorrow = _midnight(midnight, 1)
        free += _free(busy, max(midnight.replace(hour=DAY_START.hour), now), tomorrow)
        midnight = tomorrow
    rows = [
        (day_name(begin), when(begin), when(stop), length)
        for begin, stop in free
        if (length := in_minutes(stop - begin)) >= shortest
    ]
    what = "events and chain work" if chains_count else "events"
    total = sum(row[3] for row in rows)
    return tsv(["day", "start", "end", "min"], rows) + footer(
        [
            f"{len(rows)} free stretches of at least {shortest} min (06:00-24:00, not taken by {what}), {total} min in all",
            *_unread(result),
        ]
    )
