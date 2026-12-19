"""What the assistant passed, checked: values, the rows they name, and the forms they fill in.

A series or a step goes through the same form as on the pages. The form is filled with what the row has now (or the
defaults of a new one), and the arguments given replace their own fields, so adding and changing are one thing.
"""

import typing as t
from collections.abc import Callable
from datetime import date, datetime, time

from django import forms
from django.core.exceptions import NON_FIELD_ERRORS
from django.utils import timezone

from webapp.mcp_server.registry import Args, ToolError

from ..forms import ImportedSeriesForm, SeriesForm, StepForm
from ..models import Series, Step, StepPart

WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

# --- values


def text(args: Args, key: str, required: bool = False) -> str:
    value = args.get(key)
    if value is None or value == "":
        if required:
            raise ToolError(f'"{key}" is required.')
        return ""
    if not isinstance(value, str):
        raise ToolError(f'"{key}" must be text.')
    return value.strip()


def integer(args: Args, key: str, low: int = 0, high: int = 10**6) -> int | None:
    value = args.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolError(f'"{key}" must be a whole number.')
    if not low <= value <= high:
        raise ToolError(f'"{key}" must be from {low} to {high}.')
    return value


def minutes(args: Args, key: str) -> int | None:
    return integer(args, key, low=5, high=24 * 60)


def flag(args: Args, key: str, default: bool = False) -> bool:
    value = args.get(key, default)
    if not isinstance(value, bool):
        raise ToolError(f'"{key}" must be true or false.')
    return value


def moment(args: Args, key: str) -> datetime:
    """A local 'YYYY-MM-DD HH:MM' (a date alone is 00:00), or ISO 8601 with an offset."""
    value = args.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ToolError(f'"{key}" must be a time like "2026-12-14 18:30".')
    try:
        found = datetime.fromisoformat(value.strip())
    except ValueError:
        raise ToolError(f'"{key}" must be a time like "2026-12-14 18:30", not "{value}".') from None
    return timezone.make_aware(found) if timezone.is_naive(found) else found


def clock_time(args: Args, key: str) -> time | None:
    value = text(args, key)
    try:
        return time.fromisoformat(value) if value else None
    except ValueError:
        raise ToolError(f'"{key}" must be a time of day like "18:00".') from None


def day(args: Args, key: str) -> date:
    value = text(args, key)
    try:
        return date.fromisoformat(value[:10]) if value else timezone.localdate()
    except ValueError:
        raise ToolError(f'"{key}" must be a date like "2026-12-14".') from None


def _items(args: Args, key: str, wrong: str) -> list[t.Any]:
    value = args.get(key) or []
    if not isinstance(value, list):
        raise ToolError(wrong)
    return value


# --- rows


def row_id(value: object, prefix: str, what: str) -> int:
    """`s12`, `t12` or `p12` (or the bare number) as a primary key."""
    given = str(value).strip().lower() if isinstance(value, (str, int)) and not isinstance(value, bool) else ""
    number = given.removeprefix(prefix)
    if not number.isdecimal():
        raise ToolError(f'Expected {what} id like "{prefix}12", not "{value}".')
    return int(number)


def series_of(args: Args) -> Series:
    pk = row_id(args.get("series"), "s", "a series")
    found = Series.objects.filter(pk=pk).first()
    if found is None:
        raise ToolError(f"There is no series s{pk}; planner_series lists them.")
    return found


def step_of(value: object) -> Step:
    pk = row_id(value, "t", "a step")
    found = Step.objects.select_related("series").filter(pk=pk).first()
    if found is None:
        raise ToolError(f"There is no step t{pk}; planner_steps lists a chain's steps.")
    return found


def part_of(value: object) -> StepPart:
    pk = row_id(value, "p", "a part")
    found = StepPart.objects.select_related("step__series").filter(pk=pk).first()
    if found is None:
        raise ToolError(f"There is no part p{pk}; planner_plan and planner_steps show the parts.")
    return found


# --- forms: each argument, as the form fields it stands for

Fields = dict[str, Callable[[Args, str], Args]]


def _as(name: str, read: Callable[[Args, str], object]) -> Callable[[Args, str], Args]:
    return lambda args, key: {name: read(args, key)}


def _date_and_time(args: Args, key: str) -> Args:
    if args.get(key) in (None, ""):
        return {f"{key}_0": None, f"{key}_1": None}
    local = timezone.localtime(moment(args, key))
    return {f"{key}_0": local.date(), f"{key}_1": local.time().replace(second=0, microsecond=0)}


def _kind(args: Args, key: str) -> str:
    kind = text(args, key, required=True)
    if kind not in Series.Kind.values:
        raise ToolError(f'"kind" must be one of {", ".join(Series.Kind.values)}.')
    return kind


def _weekdays(args: Args, key: str) -> list[str]:
    wrong = f'"weekdays" must be a list of {", ".join(WEEKDAYS)}.'
    days = _items(args, key, wrong) or WEEKDAYS
    if any(name not in WEEKDAYS for name in days):
        raise ToolError(wrong)
    return [str(number) for number, name in enumerate(WEEKDAYS) if name in days]


def _chains(args: Args, key: str) -> list[int]:
    wrong = '"depends_on" must be a list of chain ids like "s12".'
    return [row_id(value, "s", "a chain") for value in _items(args, key, wrong)]


STEP_FIELDS: Fields = {
    "title": _as("title", text),
    "description": _as("description", text),
    "minutes": _as("duration_minutes", minutes),
    "splittable": _as("splittable", flag),
    "min_part_minutes": _as("min_part_minutes", minutes),
    "not_before": _date_and_time,
    "deadline": _date_and_time,
}
SERIES_FIELDS: Fields = {
    "title": _as("title", text),
    "kind": _as("kind", _kind),
    "priority": _as("priority", lambda args, key: integer(args, key, -1000, 1000) or 0),
    "draining": _as("draining", flag),
    "description": _as("description", text),
    "start": _date_and_time,
    "minutes": _as("duration_minutes", minutes),
    "rrule": _as("rrule", lambda args, key: text(args, key).upper().removeprefix("RRULE:")),
    "until": _date_and_time,
    "weekdays": _as("weekdays", _weekdays),
    "window_start": _as("window_start", clock_time),
    "window_end": _as("window_end", clock_time),
    "not_before": _date_and_time,
    "deadline": _date_and_time,
    "spread": _as("spread", flag),
    "depends_on": _as("depends_on", _chains),
}
ARGUMENT_OF = {"duration_minutes": "minutes"}  # what an error calls a form field


def _filled[F: SeriesForm | ImportedSeriesForm | StepForm](
    form: type[F], row: Series | Step | None, args: Args, fields: Fields, what: str
) -> F:
    """The form with the row as it is (or a new one) and these arguments; refused when it isn't valid."""
    data: Args = {}
    for field in form(instance=row):
        value, widget = field.value(), field.field.widget
        if isinstance(widget, forms.MultiWidget):
            data |= {f"{field.html_name}_{n}": piece for n, piece in enumerate(widget.decompress(value) or [])}
        else:
            data[field.html_name] = value
    data |= {**fields[key](args, key) for key in args if key in fields}
    bound = form(data=data, instance=row)
    if not bound.is_valid():
        said = {name: " ".join(map(str, messages)) for name, messages in bound.errors.items()}
        errors = "; ".join(
            message if name == NON_FIELD_ERRORS else f"{ARGUMENT_OF.get(name, name)}: {message}"
            for name, message in said.items()
        )
        raise ToolError(f"The {what} was not saved: {errors}")
    return bound


def series_form(args: Args, series: Series | None = None) -> SeriesForm:
    if series is None:
        text(args, "title", required=True)
        _kind(args, "kind")
    return _filled(SeriesForm, series, args, SERIES_FIELDS, "series")


def imported_form(args: Args, series: Series) -> ImportedSeriesForm:
    """Only what is the user's on a series from Google Calendar."""
    given = {key: value for key, value in args.items() if value is not None}
    return _filled(ImportedSeriesForm, series, given, SERIES_FIELDS, "series")


def step_form(args: object, step: Step | None = None, number: int | None = None) -> StepForm:
    """The step's form; `number` is its place in a list of new ones."""
    what = "step" if number is None else f"step {number}"
    if not isinstance(args, dict):
        raise ToolError(f"The {what} must be an object with a title and minutes.")
    if step is None:
        text(args, "title", required=True)
        if minutes(args, "minutes") is None:
            raise ToolError('"minutes" (minutes) is required.')
    return _filled(StepForm, step, args, STEP_FIELDS, what)


def new_steps(args: Args) -> list[StepForm]:
    """The forms of the steps that come with a new series."""
    steps = _items(args, "steps", '"steps" must be a list.')
    if steps and args.get("kind") != Series.Kind.CHAIN:
        raise ToolError("Only a chain has steps.")
    return [step_form(step, number=number) for number, step in enumerate(steps, start=1)]
