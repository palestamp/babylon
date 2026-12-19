"""The planner's MCP tools: read the plan, change it as the pages do, and ask "what if" without saving.

Every write goes through `services/editing.py` (so it re-plans) and is kept for undo like a page action.
Descriptions are read cold by the assistant in every session, so they state ids, units and formats exactly.
"""

import typing as t
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta

from dateutil.rrule import rrulestr
from django.db import transaction
from django.utils import timezone

from webapp.mcp_server.registry import Args, Tool, ToolError
from webapp.mcp_server.text import tsv

from .. import solver
from ..forms import ImportedSeriesForm, SeriesForm, StepForm
from ..models import Series, Step, StepPart
from ..services import editing, history, scheduler
from ..services.editing import PlannerError

READ_SCOPE = "planner:read"
WRITE_SCOPE = "planner:write"

MAX_DAYS = 31
DAY_START, DAY_END = time(6), time(0)  # free time is looked for 06:00-24:00, like the week page
WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
SHOWN_CHANGES = 20  # lines of "what else moves" in planner_what_if
BY_ASSISTANT = " (by the assistant)"

INSTRUCTIONS = (
    "Planner: the user's calendar planner. A series is a single event, a recurring event (an RFC 5545 rule) or a "
    "chain: ordered steps the planner places itself into free time, by priority (higher first), within the "
    "chain's window and weekdays, before its deadline. Events stay at their time; chains move around them.\n"
    "Ids: s<n> is a series, t<n> a step of a chain, p<n> a part of a step (a step may be split into parts). "
    "An occurrence of an event is named by its series and its 'occurrence' time from planner_plan.\n"
    "Times are local wall-clock 'YYYY-MM-DD HH:MM' in the planner's time zone (given in each answer); a date alone "
    "means 00:00. Lengths are minutes.\n"
    "Pinned: what the user placed by hand (a moved part or occurrence). It stays until unpinned and may overlap "
    "anything. Overridden: an event wholly under one of higher priority, which takes its time. Overlaps: an event "
    "partly under one of higher priority; it keeps its time and the user decides (shorten, move, skip or leave "
    "it): point it out, never resolve it unasked. Late: it ends after its deadline, or it has no room. No room: "
    "chain work that doesn't fit before a later part the user pinned. The order of a chain always holds, so it has "
    "no time at all (the start and end given are only where it is drawn, right before the pin): point it out, "
    "the user moves or unpins the pin, places the work by hand, or ticks it.\n"
    "Google: an event imported from the user's Google Calendar (they invited the planner's Google account to it). "
    "It is read-only here: only its priority and draining can change; its time changes in Google Calendar.\n"
    "Read with planner_plan (what happens when, and why), planner_series and planner_steps. Before suggesting a "
    "change, try it with planner_what_if, which saves nothing. Every change can be undone with planner_undo."
)


# --- arguments ---------------------------------------------------------------


def _zone() -> str:
    return str(timezone.get_current_timezone())


def _text(args: Args, key: str, required: bool = False) -> str:
    value = args.get(key)
    if value is None or value == "":
        if required:
            raise ToolError(f'"{key}" is required.')
        return ""
    if not isinstance(value, str):
        raise ToolError(f'"{key}" must be text.')
    return value.strip()


def _int(args: Args, key: str, default: int | None = None, low: int = 0, high: int = 10**6) -> int | None:
    value = args.get(key, default)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolError(f'"{key}" must be a whole number.')
    if not low <= value <= high:
        raise ToolError(f'"{key}" must be from {low} to {high}.')
    return value


def _minutes(args: Args, key: str, required: bool = False) -> int | None:
    value = _int(args, key, low=5, high=24 * 60)
    if value is None and required:
        raise ToolError(f'"{key}" (minutes) is required.')
    return value


def _flag(args: Args, key: str, default: bool = False) -> bool:
    value = args.get(key, default)
    if not isinstance(value, bool):
        raise ToolError(f'"{key}" must be true or false.')
    return value


def _moment(value: object, key: str) -> datetime:
    """A local 'YYYY-MM-DD HH:MM' (a date alone is 00:00), or ISO 8601 with an offset."""
    if not isinstance(value, str) or not value.strip():
        raise ToolError(f'"{key}" must be a time like "2026-12-14 18:30".')
    try:
        moment = datetime.fromisoformat(value.strip())
    except ValueError:
        raise ToolError(f'"{key}" must be a time like "2026-12-14 18:30", not "{value}".') from None
    if timezone.is_naive(moment):
        moment = timezone.make_aware(moment, timezone.get_current_timezone())
    return moment


def _optional_moment(args: Args, key: str) -> datetime | None:
    return None if args.get(key) in (None, "") else _moment(args[key], key)


def _clock(args: Args, key: str) -> time | None:
    value = _text(args, key)
    if not value:
        return None
    try:
        return time.fromisoformat(value)
    except ValueError:
        raise ToolError(f'"{key}" must be a time of day like "18:00".') from None


def _day(args: Args, key: str) -> date:
    value = _text(args, key)
    if not value:
        return timezone.localdate()
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        raise ToolError(f'"{key}" must be a date like "2026-12-14".') from None


def _pk(value: object, prefix: str, what: str) -> int:
    """`s12`, `t12` or `p12` (or the bare number) as a primary key."""
    text = str(value).strip().lower() if isinstance(value, (str, int)) and not isinstance(value, bool) else ""
    number = text[len(prefix) :] if text.startswith(prefix) else text
    if not number.isdigit():
        raise ToolError(f'Expected {what} id like "{prefix}12", not "{value}".')
    return int(number)


def _series(args: Args, key: str = "series") -> Series:
    pk = _pk(args.get(key), "s", "a series")
    found = Series.objects.filter(pk=pk).first()
    if found is None:
        raise ToolError(f"There is no series s{pk}; planner_series lists them.")
    return found


def _step(value: object) -> Step:
    pk = _pk(value, "t", "a step")
    found = Step.objects.select_related("series").filter(pk=pk).first()
    if found is None:
        raise ToolError(f"There is no step t{pk}; planner_steps lists a chain's steps.")
    return found


def _part(value: object) -> StepPart:
    pk = _pk(value, "p", "a part")
    found = StepPart.objects.select_related("step__series").filter(pk=pk).first()
    if found is None:
        raise ToolError(f"There is no part p{pk}; planner_plan and planner_steps show the parts.")
    return found


# --- output ------------------------------------------------------------------


def _when(moment: datetime | None) -> str:
    return "" if moment is None else f"{timezone.localtime(moment):%Y-%m-%d %H:%M}"


def _day_name(moment: datetime) -> str:
    return f"{timezone.localtime(moment):%a}"


def _minutes_between(start: datetime, end: datetime) -> int:
    return round((end - start).total_seconds() / 60)


def _step_label(step: Step) -> str:
    return f"{step.position}. {step.title}"


def _flags(occurrence: scheduler.Occurrence) -> str:
    flags = [
        name
        for name, on in (
            ("overridden", occurrence.suppressed),
            ("overlaps", bool(occurrence.overlaps)),
            ("google", occurrence.series.imported),
            ("pinned", occurrence.pinned),
            ("late", occurrence.late),
            ("no room", occurrence.no_room),
            ("done", occurrence.done),
        )
        if on
    ]
    return ",".join(flags)


def _event_state(event: solver.Event) -> str:
    """How an event stands against higher priorities: "overridden", "overlaps" or "" (clear)."""
    return "overridden" if event.suppressed else "overlaps" if event.overlaps else ""


def _footer(lines: list[str]) -> str:
    return "\n".join(["", *lines, f"times: {_zone()}"])


# --- planner_plan ------------------------------------------------------------

PLAN_HEADER = ["day", "start", "end", "min", "series", "kind", "title", "step", "part", "occurrence", "flags", "why"]


def _range(args: Args) -> tuple[datetime, datetime]:
    first = _day(args, "start")
    days = _int(args, "days", 7, 1, MAX_DAYS) or 7
    zone = timezone.get_current_timezone()
    start = datetime.combine(first, time.min, zone)
    return start, datetime.combine(first + timedelta(days=days), time.min, zone)


def _problems(snapshot: scheduler.Snapshot, result: scheduler.Plan, series: Series | None = None) -> list[str]:
    """Steps that can't be placed or are late, and why (for one series, or all)."""
    titles = {s.pk: s.title for s in snapshot.series}
    lines = []
    for step in result.unplaceable:
        if series is None or step.series_id == series.pk:
            reason = result.placements[step.pk].reason or "no free time within the horizon"
            lines.append(f"cannot place: t{step.pk} {titles[step.series_id]} – {_step_label(step)}: {reason}")
    lines.extend(
        f"late: t{step.pk} {titles[step.series_id]} – {_step_label(step)}"
        + (f": {result.placements[step.pk].reason}" if result.placements[step.pk].reason else "")
        for step in result.late
        if series is None or step.series_id == series.pk
    )
    for pk, notes in result.notes.items():
        if series is None or pk == series.pk:
            lines.extend(f"note s{pk}: {note}" for note in notes)
    return lines


def planner_plan(args: Args, _user: t.Any) -> str:
    start, end = _range(args)
    snapshot, result = scheduler.current_synced()
    rows = []
    for o in result.occurrences:
        if o.end <= start or o.start >= end:
            continue
        rows.append(
            [
                _day_name(o.start),
                _when(o.start),
                _when(o.end),
                o.minutes,
                f"s{o.series.pk}",
                o.series.kind,
                o.series.title,
                f"t{o.step.pk} {_step_label(o.step)}" if o.step is not None else "",
                f"p{o.part_pk} {o.part}/{o.parts}" if o.step is not None and o.part_pk else "",
                _when(o.key) if o.step is None else "",
                _flags(o),
                o.why,
            ]
        )
    return tsv(PLAN_HEADER, rows) + _footer(
        [f"{len(rows)} entries from {_when(start)} to {_when(end)}", *_problems(snapshot, result)]
    )


# --- planner_series ----------------------------------------------------------

SERIES_HEADER = ["id", "kind", "title", "priority", "draining", "when", "steps_done", "next", "deadline", "status"]


def _rule(series: Series) -> str:
    if series.kind == Series.Kind.SINGLE:
        return f"{_when(series.start)} for {series.duration_minutes} min"
    if series.kind == Series.Kind.RECURRING:
        until = f" until {_when(series.until)}" if series.until else ""
        return f"{series.rrule} from {_when(series.start)} for {series.duration_minutes} min{until}"
    days = ",".join(WEEKDAYS[int(d)] for d in series.allowed_weekdays)
    window = (
        f" {series.window_start:%H:%M}-{series.window_end:%H:%M}" if series.window_start and series.window_end else ""
    )
    return f"{days}{window}" + (" spread" if series.spread else "")


def planner_series(args: Args, _user: t.Any) -> str:
    now = timezone.now()
    snapshot, result = scheduler.current_synced(now)
    done: dict[int, int] = {}
    total: dict[int, int] = {}
    for step in snapshot.steps:
        total[step.series_id] = total.get(step.series_id, 0) + 1
        done[step.series_id] = done.get(step.series_id, 0) + (step.done_at is not None)
    following: dict[int, datetime] = {}
    for o in result.occurrences:
        if not (o.suppressed or o.done or o.no_room) and o.end > now:
            following.setdefault(o.series.pk, o.start)
    late = {step.series_id for step in result.late}
    cannot = {step.series_id for step in result.unplaceable}
    titles = {s.pk: s.title for s in snapshot.series}
    rows = []
    for s in sorted(snapshot.series, key=lambda s: (-s.priority, s.title)):
        status = [
            *(["from Google Calendar, read-only"] if s.imported else []),
            *(["cannot place"] if s.pk in cannot else []),
            *(["late"] if s.pk in late else []),
            *[f"waits for {titles[pk]}" for pk in result.waiting_for.get(s.pk, [])],
        ]
        rows.append(
            [
                f"s{s.pk}",
                s.kind,
                s.title,
                s.priority,
                "yes" if s.draining else "",
                _rule(s),
                f"{done.get(s.pk, 0)}/{total[s.pk]}" if s.kind == Series.Kind.CHAIN else "",
                _when(following.get(s.pk)),
                _when(s.deadline),
                "; ".join(status),
            ]
        )
    return tsv(SERIES_HEADER, rows) + _footer([f"{len(rows)} series"])


# --- planner_steps -----------------------------------------------------------

STEPS_HEADER = ["id", "place", "title", "min", "state", "start", "end", "deadline", "flags", "why"]


def planner_steps(args: Args, _user: t.Any) -> str:
    series = _series(args)
    if series.kind != Series.Kind.CHAIN:
        raise ToolError(f"s{series.pk} is a {series.kind} event, not a chain: it has no steps.")
    snapshot, result = scheduler.current_synced()
    rows: list[list[object]] = []
    for step in sorted((s for s in snapshot.steps if s.series_id == series.pk), key=lambda s: s.position):
        placement = result.placements.get(step.pk)
        state = f"done {_when(step.done_at)}" if step.done_at else "open"
        flags = [
            name for name, on in (("late", step in result.late), ("cannot place", step in result.unplaceable)) if on
        ]
        rows.append(
            [
                f"t{step.pk}",
                step.position,
                step.title,
                step.duration_minutes,
                state,
                _when(placement.start if placement else step.start),
                _when(placement.end if placement else step.end),
                _when(step.deadline),
                ",".join(flags),
                placement.reason if placement else "",
            ]
        )
        for n, part in enumerate(placement.parts if placement else (), start=1):
            part_flags = [
                name for name, on in (("pinned", part.pinned), ("late", part.late), ("no room", part.no_room)) if on
            ]
            rows.append(
                [
                    f"p{part.pk}" if part.pk else "",
                    f"{step.position}.{n}",
                    "",
                    _minutes_between(part.start, part.end),
                    "done" if part.done else "",
                    _when(part.start),
                    _when(part.end),
                    "",
                    ",".join(part_flags),
                    part.why,
                ]
            )
    return tsv(STEPS_HEADER, rows) + _footer(
        [f"chain s{series.pk} {series.title}: {_rule(series)}", *_problems(snapshot, result, series)]
    )


# --- planner_free_time -------------------------------------------------------


def planner_free_time(args: Args, _user: t.Any) -> str:
    start, end = _range(args)
    shortest = _int(args, "min_minutes", 30, 5, 24 * 60) or 30
    chains_count = not _flag(args, "ignore_chains")
    now = timezone.now()
    _, result = scheduler.current_synced(now)
    busy = sorted(
        (o.start, o.end)
        for o in result.occurrences
        if not (o.suppressed or o.no_room) and o.end > start and o.start < end and (chains_count or o.step is None)
    )
    zone = timezone.get_current_timezone()
    rows = []
    day = start.date()
    while day < end.date():
        opens = max(datetime.combine(day, DAY_START, zone), now)
        closes = datetime.combine(day + timedelta(days=1), DAY_END, zone)
        cursor = opens
        for b_start, b_end in [*busy, (closes, closes)]:
            if b_end <= cursor:
                continue
            gap_end = min(b_start, closes)
            if gap_end > cursor and _minutes_between(cursor, gap_end) >= shortest:
                rows.append([_day_name(cursor), _when(cursor), _when(gap_end), _minutes_between(cursor, gap_end)])
            cursor = max(cursor, b_end)
            if cursor >= closes:
                break
        day += timedelta(days=1)
    total = sum(int(t.cast(int, row[3])) for row in rows)
    what = "events" if not chains_count else "events and chain work"
    return tsv(["day", "start", "end", "min"], rows) + _footer(
        [
            f"{len(rows)} free stretches of at least {shortest} min (06:00-24:00, not taken by {what}), {total} min in all"
        ]
    )


# --- describing a series (planner_add_series, planner_what_if) ---------------


@dataclass(frozen=True)
class StepInput:
    title: str
    minutes: int
    description: str = ""
    splittable: bool = False
    min_part_minutes: int | None = None
    not_before: datetime | None = None
    deadline: datetime | None = None


@dataclass(frozen=True)
class SeriesInput:
    title: str
    kind: str
    priority: int = 0
    draining: bool = False
    description: str = ""
    color: str = "#6c757d"
    start: datetime | None = None
    minutes: int | None = None
    rrule: str = ""
    until: datetime | None = None
    weekdays: str = "0123456"
    window_start: time | None = None
    window_end: time | None = None
    not_before: datetime | None = None
    deadline: datetime | None = None
    spread: bool = False
    depends_on: tuple[int, ...] = ()
    steps: tuple[StepInput, ...] = field(default_factory=tuple)


def _step_input(item: object, n: int) -> StepInput:
    if not isinstance(item, dict):
        raise ToolError(f"Step {n} must be an object with a title and minutes.")
    return StepInput(
        title=_text(item, "title", required=True),
        minutes=_minutes(item, "minutes", required=True) or 0,
        description=_text(item, "description"),
        splittable=_flag(item, "splittable"),
        min_part_minutes=_minutes(item, "min_part_minutes"),
        not_before=_optional_moment(item, "not_before"),
        deadline=_optional_moment(item, "deadline"),
    )


def _series_input(args: Args) -> SeriesInput:
    kind = _text(args, "kind", required=True)
    if kind not in Series.Kind.values:
        raise ToolError(f'"kind" must be one of {", ".join(Series.Kind.values)}.')
    days = args.get("weekdays") or WEEKDAYS
    if not isinstance(days, list) or any(d not in WEEKDAYS for d in days):
        raise ToolError(f'"weekdays" must be a list of {", ".join(WEEKDAYS)}.')
    steps = args.get("steps") or []
    if not isinstance(steps, list):
        raise ToolError('"steps" must be a list.')
    depends = args.get("depends_on") or []
    if not isinstance(depends, list):
        raise ToolError('"depends_on" must be a list of chain ids like "s12".')
    given = SeriesInput(
        title=_text(args, "title", required=True),
        kind=kind,
        priority=_int(args, "priority", 0, -1000, 1000) or 0,
        draining=_flag(args, "draining"),
        description=_text(args, "description"),
        start=_optional_moment(args, "start"),
        minutes=_minutes(args, "minutes"),
        rrule=_text(args, "rrule").upper().removeprefix("RRULE:"),
        until=_optional_moment(args, "until"),
        weekdays="".join(str(WEEKDAYS.index(d)) for d in WEEKDAYS if d in days),
        window_start=_clock(args, "window_start"),
        window_end=_clock(args, "window_end"),
        not_before=_optional_moment(args, "not_before"),
        deadline=_optional_moment(args, "deadline"),
        spread=_flag(args, "spread"),
        depends_on=tuple(_pk(d, "s", "a chain") for d in depends),
        steps=tuple(_step_input(item, n) for n, item in enumerate(steps, start=1)),
    )
    if kind != Series.Kind.CHAIN:
        if given.start is None or given.minutes is None:
            raise ToolError(f"A {kind} event needs a start and minutes.")
        if given.steps:
            raise ToolError("Only a chain has steps.")
    if kind == Series.Kind.RECURRING:
        if not given.rrule:
            raise ToolError('A recurring event needs an "rrule", e.g. "FREQ=WEEKLY;BYDAY=MO,WE".')
        try:
            rrulestr(given.rrule, dtstart=given.start)
        except ValueError as error:
            raise ToolError(f'The rule "{given.rrule}" is not valid: {error}.') from None
    return given


def _datetime_fields(name: str, moment: datetime | None) -> dict[str, str]:
    if moment is None:
        return {}
    local = timezone.localtime(moment)
    return {f"{name}_0": f"{local:%Y-%m-%d}", f"{name}_1": f"{local:%H:%M}"}


def _series_form_data(given: SeriesInput) -> dict[str, object]:
    data: dict[str, object] = {
        "title": given.title,
        "kind": given.kind,
        "priority": given.priority,
        "color": given.color,
        "description": given.description,
        "duration_minutes": given.minutes or "",
        "rrule": given.rrule,
        "weekdays": list(given.weekdays),
        "window_start": f"{given.window_start:%H:%M}" if given.window_start else "",
        "window_end": f"{given.window_end:%H:%M}" if given.window_end else "",
        "depends_on": [str(pk) for pk in given.depends_on],
    }
    if given.draining:
        data["draining"] = "on"
    if given.spread:
        data["spread"] = "on"
    for name in ("start", "until", "not_before", "deadline"):
        data.update(_datetime_fields(name, getattr(given, name)))
    return data


def _step_form_data(step: StepInput) -> dict[str, object]:
    data: dict[str, object] = {
        "title": step.title,
        "description": step.description,
        "duration_minutes": step.minutes,
        "min_part_minutes": step.min_part_minutes or "",
    }
    if step.splittable:
        data["splittable"] = "on"
    data.update(_datetime_fields("not_before", step.not_before))
    data.update(_datetime_fields("deadline", step.deadline))
    return data


def _form_errors(form: t.Any, what: str) -> ToolError:
    errors = "; ".join(f"{name}: {' '.join(messages)}" for name, messages in form.errors.items())
    return ToolError(f"The {what} was not saved: {errors}")


# --- writes ------------------------------------------------------------------


def _change(label: str, work: Callable[[], str]) -> str:
    """Run one change like a page action: kept for undo, and the steps it moved reported."""
    before = history.capture()
    with scheduler.record_moves() as moves:
        try:
            text = work()
        except PlannerError as error:
            raise ToolError(str(error)) from None
    revision = history.record_if_changed(label + BY_ASSISTANT, before)
    lines = [text]
    summary = scheduler.describe_moves(moves, shown_at_most=10)
    if summary:
        lines.append(summary)
    if revision is not None:
        lines.append("planner_undo takes it back.")
    return "\n".join(lines)


def _overlaps(titles: list[str]) -> str:
    return f" It overlaps {', '.join(titles)} there (both stay)." if titles else ""


def _placed(step: Step) -> str:
    step.refresh_from_db()
    if step.unplaceable:
        return "it can't be placed: no free time within the horizon"
    if step.start is None:
        return "it has no time: no room before later work that is pinned"
    late = " (late: after its deadline, or part of it has no room before later pinned work)" if step.late else ""
    return f"planned {_when(step.start)}-{_when(step.end)}{late}"


def planner_add_series(args: Args, _user: t.Any) -> str:
    given = _series_input(args)

    def work() -> str:
        with transaction.atomic():
            form = SeriesForm(data=_series_form_data(given))
            if not form.is_valid():
                raise _form_errors(form, "series")
            series = editing.save_series(form)
            steps = []
            for n, step in enumerate(given.steps, start=1):
                step_form = StepForm(data=_step_form_data(step))
                if not step_form.is_valid():
                    raise _form_errors(step_form, f"step {n}")
                steps.append(editing.add_step(series, step_form))
        lines = [f"Added s{series.pk} {series.title} ({series.kind})."]
        lines.extend(f"t{step.pk} {_step_label(step)}: {_placed(step)}" for step in steps)
        return "\n".join(lines)

    return _change(f"added {given.title}", work)


def planner_add_step(args: Args, _user: t.Any) -> str:
    series = _series(args)
    after = _step(args["after"]).pk if args.get("after") not in (None, "") else None
    step_input = _step_input(args, 1)

    def work() -> str:
        form = StepForm(data=_step_form_data(step_input))
        if not form.is_valid():
            raise _form_errors(form, "step")
        step = editing.add_step(series, form, after=after)
        return f"Added t{step.pk} {_step_label(step)} to s{series.pk} {series.title}: {_placed(step)}."

    return _change(f"added a step to {series.title}", work)


def _changes(args: Args, key: str, fixed: tuple[str, ...]) -> Args:
    """The fields to change: every argument but the id (`key`); `fixed` ones can't be changed."""
    changes = {name: value for name, value in args.items() if name != key}
    if not changes:
        raise ToolError("Give at least one field to change (null clears an optional one).")
    for name in fixed:
        if name in changes:
            raise ToolError(f'"{name}" cannot be changed here.')
    return changes


def _step_args(step: Step) -> Args:
    """A step as the arguments of planner_add_step, so an update can start from what it is now."""
    return {
        "title": step.title,
        "description": step.description,
        "minutes": step.duration_minutes,
        "splittable": step.splittable,
        "min_part_minutes": step.min_part_minutes,
        "not_before": _when(step.not_before) or None,
        "deadline": _when(step.deadline) or None,
    }


def _series_args(series: Series) -> Args:
    """A series as the arguments of planner_add_series."""
    return {
        "title": series.title,
        "kind": series.kind,
        "priority": series.priority,
        "draining": series.draining,
        "description": series.description,
        "start": _when(series.start) or None,
        "minutes": series.duration_minutes,
        "rrule": series.rrule,
        "until": _when(series.until) or None,
        "weekdays": [WEEKDAYS[int(day)] for day in series.allowed_weekdays],
        "window_start": f"{series.window_start:%H:%M}" if series.window_start else None,
        "window_end": f"{series.window_end:%H:%M}" if series.window_end else None,
        "not_before": _when(series.not_before) or None,
        "deadline": _when(series.deadline) or None,
        "spread": series.spread,
        "depends_on": [f"s{pk}" for pk in series.depends_on.values_list("pk", flat=True)],
    }


def planner_update_step(args: Args, _user: t.Any) -> str:
    step = _step(args.get("step"))
    changes = _changes(args, "step", ())
    given = _step_input({**_step_args(step), **changes}, 1)
    if step.done_at is not None and set(changes) - {"title", "description"}:
        raise ToolError(f"t{step.pk} is finished: only its title and description can change.")

    def work() -> str:
        form = StepForm(data=_step_form_data(given), instance=step)
        if not form.is_valid():
            raise _form_errors(form, "step")
        saved = editing.save_step(form)
        deadline = f", by {_when(saved.deadline)}" if saved.deadline else ", no deadline of its own"
        return f"Changed t{saved.pk} {saved.series.title} – {_step_label(saved)}{deadline}: {_placed(saved)}."

    return _change(f"edited {step.title}", work)


def _update_imported(series: Series, changes: Args) -> str:
    """A series from Google Calendar: only what is the user's changes (`editing.LOCAL_FIELDS`)."""
    other = set(changes) - {"priority", "draining"}
    if other:
        raise ToolError(
            f"s{series.pk} comes from Google Calendar: only its priority and draining can change here "
            f"(not {', '.join(sorted(other))})."
        )
    data = {"priority": series.priority, "draining": series.draining, "color": series.color}
    data.update({key: value for key, value in changes.items() if value is not None})
    if not data["draining"]:
        del data["draining"]  # an unchecked box is absent from a form

    def work() -> str:
        form = ImportedSeriesForm(data=data, instance=series)
        if not form.is_valid():
            raise _form_errors(form, "series")
        saved = editing.save_series(form)
        return f"Changed {', '.join(sorted(changes))} of s{saved.pk} {saved.title}."

    return _change(f"edited {series.title}", work)


def planner_update_series(args: Args, _user: t.Any) -> str:
    series = _series(args)
    changes = _changes(args, "series", ("kind", "steps"))
    if series.imported:
        return _update_imported(series, changes)
    given = replace(_series_input({**_series_args(series), **changes}), color=series.color)

    def work() -> str:
        form = SeriesForm(data=_series_form_data(given), instance=series)
        if not form.is_valid():
            raise _form_errors(form, "series")
        saved = editing.save_series(form)
        changed = ", ".join(sorted(changes))
        return f"Changed {changed} of s{saved.pk} {saved.title}."

    return _change(f"edited {series.title}", work)


def planner_set_done(args: Args, _user: t.Any) -> str:
    target = _text(args, "id", required=True).lower()
    done = _flag(args, "done", True)
    word = "done" if done else "open again"
    if target.startswith("p"):
        part = _part(target)

        def finish_part() -> str:
            editing.set_part_done(part, done)
            return f"Part p{part.pk} of {part.step.series.title} – {_step_label(part.step)} is {word}."

        return _change(f"ticked off {part.step.title}" if done else f"reopened {part.step.title}", finish_part)
    step = _step(target)
    if step.series.kind != Series.Kind.CHAIN:
        raise ToolError("Only chain steps and parts are ticked off.")

    def finish_step() -> str:
        editing.set_done(step, done)
        return f"Step t{step.pk} {step.series.title} – {_step_label(step)} is {word}."

    return _change(f"ticked off {step.title}" if done else f"reopened {step.title}", finish_step)


def planner_move_part(args: Args, _user: t.Any) -> str:
    part = _part(args.get("part"))
    start = _moment(args.get("start"), "start")
    minutes = _minutes(args, "minutes")

    def work() -> str:
        if minutes is None:
            overlaps = editing.set_part_time(part, start)
        else:
            overlaps = editing.place_part(part, start, start + timedelta(minutes=minutes))
        part.refresh_from_db()
        where = f"{_when(part.start)}-{_when(part.end)}"
        return (
            f"Pinned p{part.pk} ({part.step.series.title} – {_step_label(part.step)}) at {where}.{_overlaps(overlaps)}"
        )

    return _change(f"moved {part.step.title}", work)


def planner_unpin(args: Args, _user: t.Any) -> str:
    part = _part(args.get("part"))
    if not part.pinned:
        raise ToolError(f"p{part.pk} is not pinned.")

    def work() -> str:
        editing.unpin_part(part)
        return f"Unpinned p{part.pk} ({part.step.series.title} – {_step_label(part.step)}): {_placed(part.step)}."

    return _change(f"unpinned {part.step.title}", work)


def planner_move_occurrence(args: Args, _user: t.Any) -> str:
    series = _series(args)
    if series.kind == Series.Kind.CHAIN:
        raise ToolError("A chain's work is moved part by part: use planner_move_part.")
    key = _moment(args.get("occurrence"), "occurrence")
    start = _moment(args.get("start"), "start")
    minutes = _minutes(args, "minutes")
    scope = _text(args, "scope") or "one"
    if scope not in ("one", "following", "all"):
        raise ToolError('"scope" must be one, following or all.')

    def work() -> str:
        if minutes is None:
            overlaps = editing.retime_start(series, key, start, scope)
        else:
            overlaps = editing.retime(series, key, start, start + timedelta(minutes=minutes), scope)
        which = {"one": "this occurrence", "following": "this and the following ones", "all": "every occurrence"}
        return f"Moved {which[scope]} of s{series.pk} {series.title} to {_when(start)}.{_overlaps(overlaps)}"

    return _change(f"moved {series.title}", work)


def planner_skip_occurrence(args: Args, _user: t.Any) -> str:
    series = _series(args)
    if series.kind != Series.Kind.RECURRING:
        raise ToolError("Only one occurrence of a recurring event is skipped; a single event is deleted in the app.")
    key = _moment(args.get("occurrence"), "occurrence")

    def work() -> str:
        editing.skip_occurrence(series, key)
        return f"Skipped s{series.pk} {series.title} on {_when(key)}."

    return _change(f"skipped {series.title}", work)


def planner_undo(args: Args, _user: t.Any) -> str:
    try:
        label = history.undo()
    except PlannerError as error:
        raise ToolError(str(error)) from None
    return f"Undone: {label}."


# --- planner_what_if ---------------------------------------------------------


def _what_if_specs(
    items: Sequence[SeriesInput], first_id: int
) -> tuple[list[solver.SeriesSpec], list[solver.StepSpec], list[tuple[int, int]]]:
    series: list[solver.SeriesSpec] = []
    steps: list[solver.StepSpec] = []
    waits: list[tuple[int, int]] = []
    next_id = first_id
    for item in items:
        pk = next_id
        next_id -= 1
        series.append(
            solver.SeriesSpec(
                id=pk,
                title=item.title,
                kind=solver.Kind(item.kind),
                priority=item.priority,
                created_at=timezone.now(),
                draining=item.draining,
                start=item.start,
                duration_minutes=item.minutes,
                rrule=item.rrule,
                until=item.until,
                allowed_weekdays=item.weekdays,
                window_start=item.window_start,
                window_end=item.window_end,
                not_before=item.not_before,
                deadline=item.deadline,
                spread=item.spread,
            )
        )
        waits.extend((pk, other) for other in item.depends_on)
        for position, step in enumerate(item.steps, start=1):
            steps.append(
                solver.StepSpec(
                    id=next_id,
                    series_id=pk,
                    position=position,
                    title=step.title,
                    duration_minutes=step.minutes,
                    splittable=step.splittable,
                    min_part_minutes=step.min_part_minutes or 30,
                    not_before=step.not_before,
                    deadline=step.deadline,
                )
            )
            next_id -= 1
    return series, steps, waits


def planner_what_if(args: Args, _user: t.Any) -> str:
    adds = args.get("add") or []
    removes = args.get("remove") or []
    if not isinstance(adds, list) or not isinstance(removes, list) or not (adds or removes):
        raise ToolError('Give "add" (series to try, as for planner_add_series) and/or "remove" (series ids).')
    if not all(isinstance(item, dict) for item in adds):
        raise ToolError('Each item of "add" must be an object, as for planner_add_series.')
    items = [_series_input(item) for item in adds]
    removed = {_pk(value, "s", "a series") for value in removes}
    now = timezone.now()
    limits = scheduler._limits()
    snapshot, _ = scheduler.current(now, limits)
    known = {s.pk for s in snapshot.series}
    if removed - known:
        raise ToolError(f"There is no series {', '.join(f's{pk}' for pk in sorted(removed - known))}.")
    base = scheduler.problem_from(snapshot, now, limits)
    new_series, new_steps, new_waits = _what_if_specs(items, -1)
    tried = replace(
        base,
        series=[s for s in base.series if s.id not in removed] + new_series,
        steps=[s for s in base.steps if s.series_id not in removed] + new_steps,
        parts=[p for p in base.parts if p.step_id in {s.id for s in base.steps if s.series_id not in removed}],
        changes=[c for c in base.changes if c.series_id not in removed],
        retimes=[r for r in base.retimes if r.series_id not in removed],
        dependencies=[d for d in base.dependencies if not removed & set(d)] + new_waits,
    )
    before, after = solver.solve(base), solver.solve(tried)
    titles = {s.id: s.title for s in tried.series} | {s.id: s.title for s in base.series}
    step_specs = {s.id: s for s in tried.steps} | {s.id: s for s in base.steps}

    def step_name(pk: int) -> str:
        step = step_specs[pk]
        return f"{titles[step.series_id]} – {step.position}. {step.title}"

    def placed(pk: int, plan: solver.Plan) -> str:
        placement = plan.placements.get(pk)
        if placement is None or placement.unplaceable or placement.start is None:
            reason = placement.reason if placement is not None and placement.reason else "no free time"
            return f"cannot place ({reason})"
        late = " late" if pk in plan.late else ""
        return f"{_when(placement.start)}-{_when(placement.end)}{late}"

    lines = ["Nothing was saved."]
    for spec in new_series:
        lines.append(f"new: {spec.title} ({spec.kind})")
        if spec.is_chain:
            lines.extend(f"  {step_name(s.id)}: {placed(s.id, after)}" for s in new_steps if s.series_id == spec.id)
        else:
            events = [e for e in after.events if e.series_id == spec.id][:5]
            lines.extend(
                f"  {_when(e.start)}-{_when(e.end)}" + (f" {_event_state(e)}: {e.why}" if _event_state(e) else "")
                for e in events
            )
    changes = []
    for pk, old in before.placements.items():
        if pk not in after.placements:
            continue
        new = after.placements[pk]
        old_text, new_text = placed(pk, before), placed(pk, after)
        if (old.start, old.end, pk in before.late) != (new.start, new.end, pk in after.late):
            changes.append(f"  {step_name(pk)}: {old_text} -> {new_text}")
    shown_before = {(e.series_id, e.key): _event_state(e) for e in before.events if e.step_id is None}
    changes.extend(
        f"  {titles[e.series_id]} {_when(e.start)}: now {_event_state(e)} ({e.why})"
        for e in after.events
        if e.step_id is None and _event_state(e) and shown_before.get((e.series_id, e.key), _event_state(e)) == ""
    )
    lines.append(f"Your plan changes in {len(changes)} place(s)" + (":" if changes else "."))
    lines.extend(changes[:SHOWN_CHANGES])
    if len(changes) > SHOWN_CHANGES:
        lines.append(f"  ... and {len(changes) - SHOWN_CHANGES} more")
    lines.append(
        f"late before: {len(before.late)}, after: {len(after.late)}; cannot place before: "
        f"{len(before.unplaceable)}, after: {len(after.unplaceable)}"
    )
    lines.append(f"times: {_zone()}")
    return "\n".join(lines)


# --- registry ----------------------------------------------------------------

ID = {"type": "string"}
MOMENT = {"type": "string", "description": "Local 'YYYY-MM-DD HH:MM' (a date alone is 00:00)."}
STEP_PROPERTIES: dict[str, t.Any] = {
    "title": {"type": "string"},
    "minutes": {"type": "integer", "description": "Length of the step, 5 to 1440."},
    "splittable": {"type": "boolean", "description": "May be cut into parts that fill several gaps (default false)."},
    "min_part_minutes": {"type": "integer", "description": "Shortest part when split (default 30)."},
    "not_before": MOMENT,
    "deadline": MOMENT,
}
SERIES_PROPERTIES: dict[str, t.Any] = {
    "title": {"type": "string"},
    "kind": {"type": "string", "enum": ["single", "recurring", "chain"]},
    "priority": {
        "type": "integer",
        "description": "Higher gets its time first (default 0); planner_series shows the others' priorities.",
    },
    "draining": {
        "type": "boolean",
        "description": "Mentally draining: the energy limits apply (block length, daily budget, rest).",
    },
    "description": {"type": "string"},
    "start": {**MOMENT, "description": "single/recurring: the (first) start, local 'YYYY-MM-DD HH:MM'."},
    "minutes": {"type": "integer", "description": "single/recurring: how long each lasts."},
    "rrule": {"type": "string", "description": "recurring: RFC 5545 rule, e.g. 'FREQ=WEEKLY;BYDAY=MO,WE'."},
    "until": {**MOMENT, "description": "recurring: the last start (default: no end)."},
    "weekdays": {
        "type": "array",
        "items": {"type": "string", "enum": WEEKDAYS},
        "description": "chain: days its steps may start (default all).",
    },
    "window_start": {"type": "string", "description": "chain: steps start no earlier than this local 'HH:MM'."},
    "window_end": {"type": "string", "description": "chain: steps end no later than this local 'HH:MM'."},
    "not_before": {**MOMENT, "description": "chain: starts no earlier than this."},
    "deadline": {**MOMENT, "description": "chain: should be finished by this."},
    "spread": {"type": "boolean", "description": "chain: pace the steps evenly up to the deadline."},
    "depends_on": {"type": "array", "items": ID, "description": "chain: chains (s<n>) to finish first."},
    "steps": {
        "type": "array",
        "items": {"type": "object", "properties": STEP_PROPERTIES, "required": ["title", "minutes"]},
        "description": "chain: its steps, in order.",
    },
}
RANGE_PROPERTIES: dict[str, t.Any] = {
    "start": {"type": "string", "description": "First day, 'YYYY-MM-DD' (default today)."},
    "days": {"type": "integer", "description": f"How many days (default 7, at most {MAX_DAYS})."},
}


def _write(
    name: str,
    description: str,
    properties: dict[str, t.Any],
    required: list[str],
    handler: Callable[[Args, t.Any], str],
) -> Tool:
    return Tool(
        name=name,
        description=description + " Kept for undo (planner_undo); the answer says which steps the change moved.",
        input_schema={"type": "object", "properties": properties, "required": required},
        handler=handler,
        scope=WRITE_SCOPE,
        read_only=False,
        idempotent=False,
    )


TOOLS: list[Tool] = [
    Tool(
        name="planner_plan",
        description=(
            "What happens when, day by day, as tab-separated rows by start: events and the planned parts of chain "
            "steps. Columns: day (Mon...), start, end (local 'YYYY-MM-DD HH:MM'), min, series (s<n>), kind "
            "(single, recurring, chain), title, step (t<n> and its place in the chain), part (p<n> and n/of), "
            "occurrence (events: the time that names this occurrence for planner_move_occurrence and "
            "planner_skip_occurrence), flags (overridden: wholly under a higher priority, takes no time; overlaps: "
            "partly under a higher priority, keeps its time, why says where; "
            "google: imported from Google Calendar, read-only; pinned; late; no room: takes no time, why says which pin it doesn't fit before; done), why (why it is there). The footer lists steps that can't be placed or are late, "
            "with notes on what was tried."
        ),
        input_schema={"type": "object", "properties": RANGE_PROPERTIES},
        handler=planner_plan,
        scope=READ_SCOPE,
    ),
    Tool(
        name="planner_series",
        description=(
            "Every series, highest priority first. Columns: id (s<n>), kind, title, priority (higher gets its time "
            "first), draining (energy limits apply), when (single: start and minutes; recurring: rule, first start, "
            "minutes, until; chain: weekdays, window, spread), steps_done (chains: finished/all), next (next start "
            "that takes time), deadline, status (from Google Calendar, read-only; cannot place, late, waits for "
            "<chain>)."
        ),
        input_schema={"type": "object", "properties": {}},
        handler=planner_series,
        scope=READ_SCOPE,
    ),
    Tool(
        name="planner_steps",
        description=(
            "The steps of one chain in order, each followed by its parts. Columns: id (t<n> a step, p<n> a part), "
            "place (step number, or step.part), title, min, state (open, done <time>), start, end (local), deadline, "
            "flags (late, no room, cannot place, pinned), why (where a part is and why; for a step, why it can't be placed)."
        ),
        input_schema={
            "type": "object",
            "properties": {"series": {**ID, "description": "The chain, s<n>."}},
            "required": ["series"],
        },
        handler=planner_steps,
        scope=READ_SCOPE,
    ),
    Tool(
        name="planner_free_time",
        description=(
            "Free stretches between 06:00 and 24:00 that nothing takes (overridden events don't count; past time "
            "is left out). Columns: day, start, end (local), min. By default chain work counts as taken, though "
            "the planner would move it; ignore_chains=true shows the time only events hold."
        ),
        input_schema={
            "type": "object",
            "properties": {
                **RANGE_PROPERTIES,
                "min_minutes": {"type": "integer", "description": "Shortest stretch to list (default 30)."},
                "ignore_chains": {"type": "boolean", "description": "Count only events as taken (default false)."},
            },
        },
        handler=planner_free_time,
        scope=READ_SCOPE,
    ),
    Tool(
        name="planner_what_if",
        description=(
            "Try changes without saving anything: plan with these series added (same fields as planner_add_series) "
            "and/or these series removed, and compare with the plan now. Says where each new chain step or event "
            "would go (first 5 occurrences), which existing steps would move (old -> new), which events would be "
            "overridden or overlap one of higher priority, and how many steps are late or can't be placed before and after."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "add": {
                    "type": "array",
                    "items": {"type": "object", "properties": SERIES_PROPERTIES, "required": ["title", "kind"]},
                },
                "remove": {"type": "array", "items": ID, "description": "Series to leave out, s<n>."},
            },
        },
        handler=planner_what_if,
        scope=READ_SCOPE,
    ),
    _write(
        "planner_add_series",
        "Add a single event, a recurring event or a chain (with its steps). Events take their time (or are "
        "overridden by a higher priority); a chain's steps are placed into free time. Says where each step went.",
        SERIES_PROPERTIES,
        ["title", "kind"],
        planner_add_series,
    ),
    _write(
        "planner_add_step",
        "Add a step to a chain: at the end, or right after the step 'after' (never before finished work).",
        {
            "series": {**ID, "description": "The chain, s<n>."},
            "after": {**ID, "description": "Step t<n>."},
            **STEP_PROPERTIES,
        },
        ["series", "title", "minutes"],
        planner_add_step,
    ),
    _write(
        "planner_update_step",
        "Change a step of a chain (t<n>): only the fields given change; null clears not_before or deadline. "
        "A step's deadline counts alongside its chain's: the earlier one applies. A finished step only takes a "
        "new title or description. Says where the step is planned now.",
        {"step": {**ID, "description": "t<n>."}, **STEP_PROPERTIES, "description": {"type": "string"}},
        ["step"],
        planner_update_step,
    ),
    _write(
        "planner_update_series",
        "Change a series (s<n>): only the fields given change (same fields as planner_add_series, but not kind "
        "or steps); null clears an optional one, e.g. a chain's deadline. Moving a single event's start drops "
        "the moves made to it by hand. A series from Google Calendar takes only priority and draining.",
        {
            "series": {**ID, "description": "s<n>."},
            **{name: value for name, value in SERIES_PROPERTIES.items() if name not in ("kind", "steps")},
        },
        ["series"],
        planner_update_series,
    ),
    _write(
        "planner_set_done",
        "Tick off a chain step (t<n>) or one part of it (p<n>), or open it again with done=false. Steps finish in "
        "order: the next open one is the one to tick. Finished work counts as ended when ticked.",
        {"id": {**ID, "description": "t<n> or p<n>."}, "done": {"type": "boolean", "description": "Default true."}},
        ["id"],
        planner_set_done,
    ),
    _write(
        "planner_move_part",
        "Put a part of a chain step (p<n>) at a time and pin it there: the planner leaves it until it is unpinned "
        "and plans the rest of the chain around it. It may overlap events. Pinned and finished work of a chain stays "
        "in order; unpinned work before it that no longer fits gets no time and is reported as no room. "
        "minutes changes its length (and the step's).",
        {
            "part": {**ID, "description": "p<n>."},
            "start": MOMENT,
            "minutes": {"type": "integer", "description": "New length (default: keep it)."},
        },
        ["part", "start"],
        planner_move_part,
    ),
    _write(
        "planner_unpin",
        "Unpin a part (p<n>): the planner places it again.",
        {"part": {**ID, "description": "p<n>."}},
        ["part"],
        planner_unpin,
    ),
    _write(
        "planner_move_occurrence",
        "Move an occurrence of a single or recurring event (series s<n> and its 'occurrence' time from "
        "planner_plan) to another start, optionally with a new length. scope (recurring only): one (default, "
        "pinned there), following (this and every later one), all.",
        {
            "series": {**ID, "description": "s<n>."},
            "occurrence": MOMENT,
            "start": MOMENT,
            "minutes": {"type": "integer", "description": "New length (default: keep it)."},
            "scope": {"type": "string", "enum": ["one", "following", "all"]},
        },
        ["series", "occurrence", "start"],
        planner_move_occurrence,
    ),
    _write(
        "planner_skip_occurrence",
        "Cancel one occurrence of a recurring event (series s<n> and its 'occurrence' time from planner_plan).",
        {"series": {**ID, "description": "s<n>."}, "occurrence": MOMENT},
        ["series", "occurrence"],
        planner_skip_occurrence,
    ),
    Tool(
        name="planner_undo",
        description="Undo the latest planner change (made here or in the app) and say what it was.",
        input_schema={"type": "object", "properties": {}},
        handler=planner_undo,
        scope=WRITE_SCOPE,
        read_only=False,
        idempotent=False,
        destructive=True,
    ),
]
