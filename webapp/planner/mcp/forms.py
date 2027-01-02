"""The arguments of the planner's MCP tools, as forms (`webapp.mcp_server.forms`): they check a call and give its input
schema.

A series or a step then goes through the form of its page (`series_form`, `step_form`): filled with what the row has now
(or the defaults of a new one), with the arguments given in place of their own fields, so adding and changing are one
thing and the rules live once.
"""

import typing as t
from datetime import datetime

from django import forms
from django.core.exceptions import NON_FIELD_ERRORS, ValidationError
from django.db.models import QuerySet
from django.utils import timezone

from webapp.mcp_server.forms import IdField, IdListField, RowsField, ToolArguments
from webapp.mcp_server.registry import Args, ToolError

from ..forms import (
    KINDS,
    STEP_TITLE_HINT,
    EventTimeForm,
    ImportedSeriesForm,
    LabelForm,
    LabelTimeForm,
    SeriesForm,
    StepForm,
    with_defaults,
)
from ..models import EventTime, Label, LabelTime, Series, Step, StepPart
from ..services.editing import RESUME, SCOPES

WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
MAX_DAYS = 31
MAX_STEPS = 200  # of a new chain
MAX_DRAFTS = 20  # series tried at once
MOMENT = "Local 'YYYY-MM-DD HH:MM' (a date alone is 00:00)."

Data = dict[str, t.Any]  # a call's cleaned arguments: what the call left out is None


class MomentField(forms.Field):
    """A local 'YYYY-MM-DD HH:MM' (a date alone is 00:00), or ISO 8601 with an offset."""

    def __init__(self, **kwargs: t.Any) -> None:
        super().__init__(**{"help_text": MOMENT, **kwargs})

    def to_python(self, value: t.Any) -> datetime | None:
        if value in self.empty_values:
            return None
        try:
            found = datetime.fromisoformat(value.strip() if isinstance(value, str) else "")
        except ValueError:
            raise ValidationError(f'Give a time like "2026-12-14 18:30", not "{value}".', code="invalid") from None
        found = found.replace(second=0, microsecond=0)
        return timezone.make_aware(found) if timezone.is_naive(found) else found


def _series(**kwargs: t.Any) -> IdField:
    return IdField("s", "series", lambda _user: Series.objects.all(), **kwargs)


def _label(**kwargs: t.Any) -> IdField:
    return IdField("l", "label", lambda _user: Label.objects.all(), **kwargs)


def _label_times(_user: t.Any) -> QuerySet[LabelTime]:
    return LabelTime.objects.select_related("label")


def _event_times(_user: t.Any) -> QuerySet[EventTime]:
    return EventTime.objects.select_related("series")


def _steps(_user: t.Any) -> QuerySet[Step]:
    return Step.objects.select_related("series")


def _parts(_user: t.Any) -> QuerySet[StepPart]:
    return StepPart.objects.select_related("step__series")


def _part() -> IdField:
    return IdField("p", "part", _parts)


def _minutes(help_text: str, *, required: bool = False) -> forms.IntegerField:
    return forms.IntegerField(min_value=5, max_value=24 * 60, required=required, help_text=help_text)


class StepOrPartField(IdField):
    """A step ("t12") or a part of one ("p12")."""

    def __init__(self) -> None:
        super().__init__("t", "step", _steps, help_text="t<n> or p<n>.")

    def to_python(self, value: t.Any) -> t.Any:
        if not str(value).strip().lower().startswith("p"):
            return super().to_python(value)
        part = _part()
        part.queryset = _parts(None)
        return part.to_python(value)


class EventOrLabelTimeField(IdField):
    """An event ("s12") or a time of a label ("h12")."""

    def __init__(self) -> None:
        super().__init__(
            "s", "series", lambda _user: Series.objects.all(), help_text="s<n>, or h<n> for a time of a label."
        )

    def to_python(self, value: t.Any) -> t.Any:
        if not str(value).strip().lower().startswith("h"):
            return super().to_python(value)
        field = IdField("h", "label time", _label_times)
        field.queryset = _label_times(None)
        return field.to_python(value)


# --- a series and its steps


class StepFields(forms.Form):
    title = forms.CharField(help_text=STEP_TITLE_HINT)  # `StepForm` holds it to that
    minutes = _minutes("Length of the step.", required=True)
    description = forms.CharField(
        required=False, help_text="What the title leaves out: chapters, pages, sources, what to do."
    )
    splittable = forms.BooleanField(
        required=False, help_text="May be cut into parts that fill several gaps (default false)."
    )
    min_part_minutes = _minutes("Shortest part when split (default 30).")
    amount = forms.IntegerField(
        min_value=1, required=False, help_text="With unit: how much the whole step is, e.g. 100 (pages)."
    )
    unit = forms.CharField(
        max_length=20,
        required=False,
        help_text="With amount: what progress is counted in besides minutes, e.g. 'pages'. Null both to clear.",
    )
    not_before = MomentField(required=False)
    deadline = MomentField(required=False)


def _clean_rule(rule: str) -> str:
    return rule.upper().removeprefix("RRULE:")


class SeriesFields(forms.Form):
    title = forms.CharField()
    priority = forms.IntegerField(
        min_value=-1000,
        max_value=1000,
        required=False,
        help_text="Higher gets its time first (default 0); planner_series shows the others' priorities.",
    )
    draining = forms.BooleanField(
        required=False,
        help_text="Mentally draining, for an event or a chain: its time counts towards the daily energy budget, and rest follows it.",
    )
    label = _label(
        required=False,
        help_text="chain: a label, l<n>: its steps go only in the time that label covers (none: anywhere).",
    )
    description = forms.CharField(required=False)
    start = MomentField(required=False, help_text="single/recurring: the (first) start, local 'YYYY-MM-DD HH:MM'.")
    minutes = _minutes("single/recurring: how long each lasts.")
    rrule = forms.CharField(required=False, help_text="recurring: RFC 5545 rule, e.g. 'FREQ=WEEKLY;BYDAY=MO,WE'.")
    until = MomentField(required=False, help_text="recurring: the last start (default: no end).")
    weekdays = forms.MultipleChoiceField(
        choices=[(day, day) for day in WEEKDAYS],
        required=False,
        help_text="chain: days its steps may start (default all).",
    )
    not_before = MomentField(required=False, help_text="chain: starts no earlier than this.")
    deadline = MomentField(required=False, help_text="chain: should be finished by this.")
    spread = forms.BooleanField(required=False, help_text="chain: pace the steps evenly up to the deadline.")
    depends_on = IdListField("s", required=False, help_text="chain: chains (s<n>) to finish first.")

    def clean_rrule(self) -> str:
        return _clean_rule(self.cleaned_data["rrule"])


class EventTimeFields(forms.Form):
    start = MomentField(help_text="Its first start, local 'YYYY-MM-DD HH:MM'.")
    minutes = _minutes("How long each lasts.", required=True)
    rrule = forms.CharField(help_text="RFC 5545 rule, e.g. 'FREQ=WEEKLY;BYDAY=SA'.")
    until = MomentField(required=False, help_text="The last start (default: no end).")

    def clean_rrule(self) -> str:
        return _clean_rule(self.cleaned_data["rrule"])


class NewSeries(SeriesFields):
    kind = forms.ChoiceField(choices=KINDS)
    steps = RowsField(StepFields, max_rows=MAX_STEPS, required=False, help_text="chain: its steps, in order.")


class LabelFields(forms.Form):
    name = forms.CharField(max_length=60)
    all_time = forms.BooleanField(
        required=False, help_text="It covers all time, except the time of the labels in outside (default false)."
    )
    outside = IdListField("l", required=False, help_text="With all_time: the labels (l<n>) whose time it leaves out.")


class LabelTimeFields(forms.Form):
    weekdays = forms.MultipleChoiceField(
        choices=[(day, day) for day in WEEKDAYS], required=False, help_text="Days of the week (default all)."
    )
    time_start = forms.TimeField(help_text="It begins at this local 'HH:MM'.")
    time_end = forms.TimeField(help_text="...and ends at this local 'HH:MM' (the next day if not after the start).")
    first_day = MomentField(required=False, help_text="The first day, 'YYYY-MM-DD' (default today).")
    last_day = MomentField(required=False, help_text="The last day (default: no end). The first day too: only once.")


# --- the tools' arguments


class NoArguments(ToolArguments, forms.Form):
    pass


class RangeArguments(ToolArguments, forms.Form):
    defaults: t.ClassVar[Args] = {"days": 7}
    start = MomentField(required=False, help_text="First day, 'YYYY-MM-DD' (default today).")
    days = forms.IntegerField(min_value=1, max_value=MAX_DAYS, help_text="How many days.")


class FreeTimeArguments(RangeArguments):
    defaults: t.ClassVar[Args] = {"days": 7, "min_minutes": 30}
    min_minutes = _minutes("Shortest stretch to list.", required=True)
    ignore_chains = forms.BooleanField(required=False, help_text="Count only events as taken (default false).")


class ChainArguments(ToolArguments, forms.Form):
    series = _series(help_text="The chain, s<n>.")


class WhatIfArguments(ToolArguments, forms.Form):
    one_of = ("add", "remove")
    add = RowsField(NewSeries, max_rows=MAX_DRAFTS, required=False, help_text="Series to try.")
    remove = IdListField("s", required=False, help_text="Series to leave out, s<n>.")


class AddSeriesArguments(ToolArguments, NewSeries):
    pass


class UpdateSeriesArguments(ToolArguments, SeriesFields):
    partial = ("title",)
    series = _series()


class AddEventTimeArguments(ToolArguments, EventTimeFields):
    series = _series(help_text="The recurring event, s<n>.")


class UpdateEventTimeArguments(ToolArguments, EventTimeFields):
    partial = ("start", "minutes", "rrule")
    event_time = IdField("e", "event time", _event_times)


class AddLabelArguments(ToolArguments, LabelFields):
    weekdays = forms.MultipleChoiceField(
        choices=[(day, day) for day in WEEKDAYS], required=False, help_text="Days of its weekly time (default all)."
    )
    time_start = forms.TimeField(required=False, help_text="Its weekly time begins at this local 'HH:MM'.")
    time_end = forms.TimeField(
        required=False, help_text="...and ends at this local 'HH:MM' (the next day if not after the start)."
    )


class UpdateLabelArguments(ToolArguments, LabelFields):
    partial = ("name",)
    label = _label()


class AddLabelTimeArguments(ToolArguments, LabelTimeFields):
    label = _label()


class UpdateLabelTimeArguments(ToolArguments, LabelTimeFields):
    partial = ("time_start", "time_end")
    label_time = IdField("h", "label time", _label_times)


class AddStepArguments(ToolArguments, StepFields):
    series = _series(help_text="The chain, s<n>.")
    after = IdField("t", "step", _steps, required=False, help_text="Step t<n>.")


class UpdateStepArguments(ToolArguments, StepFields):
    partial = ("title", "minutes")
    step = IdField("t", "step", _steps)


class SetDoneArguments(ToolArguments, forms.Form):
    id = StepOrPartField()
    done = forms.BooleanField(required=False, help_text="Default true.")
    minutes = _minutes("p<n> only: finish just this many minutes of the part; the rest is planned again.")
    amount = forms.IntegerField(
        min_value=1,
        required=False,
        help_text="p<n> of a step with a unit only, instead of minutes: how many more of it (e.g. pages) got done.",
    )
    resume = forms.ChoiceField(
        choices=list(RESUME.items()),
        required=False,
        help_text="With minutes or amount: the rest starts no earlier than this (default hour).",
    )


class PartArguments(ToolArguments, forms.Form):
    part = _part()


class MovePartArguments(PartArguments):
    start = MomentField()
    minutes = _minutes("New length (default: keep it).")


class OccurrenceArguments(ToolArguments, forms.Form):
    series = EventOrLabelTimeField()
    occurrence = MomentField()


class MoveOccurrenceArguments(OccurrenceArguments):
    defaults: t.ClassVar[Args] = {"scope": "one"}
    start = MomentField()
    minutes = _minutes("New length (default: keep it).")
    scope = forms.ChoiceField(choices=[(scope, scope) for scope in SCOPES])


# --- the pages' forms, filled in

FORM_FIELD = {"minutes": "duration_minutes"}  # what a page's form calls an argument
ARGUMENT = {field: argument for argument, field in FORM_FIELD.items()}


def _filled[F: SeriesForm | ImportedSeriesForm | StepForm | LabelForm | LabelTimeForm | EventTimeForm](
    form: type[F], row: Series | Step | Label | LabelTime | EventTime | None, given: Data, what: str
) -> F:
    """The form with the row as it is (or a new one) and these arguments; refused when it isn't valid."""
    values = {FORM_FIELD.get(name, name): value for name, value in given.items()}
    if "weekdays" in given:
        values["weekdays"] = [str(n) for n, day in enumerate(WEEKDAYS) if day in (given["weekdays"] or WEEKDAYS)]
    bound = with_defaults(form, values, row)
    if not bound.is_valid():
        said = {name: " ".join(map(str, messages)) for name, messages in bound.errors.items()}
        errors = "; ".join(
            message if name == NON_FIELD_ERRORS else f"{ARGUMENT.get(name, name)}: {message}"
            for name, message in said.items()
        )
        raise ToolError(f"The {what} was not saved: {errors}")
    return bound


def _new(data: Data, fields: type[forms.Form]) -> Data:
    """What a call says about a new row; the rest gets the form's defaults."""
    return {
        name: data[name] for name in vars(fields)["base_fields"] if name != "steps" and data[name] not in (None, "", [])
    }


def new_series(data: Data) -> tuple[SeriesForm, list[StepForm]]:
    """The forms of a new series and its steps."""
    steps = data["steps"] or []
    if steps and data["kind"] != Series.Kind.CHAIN:
        raise ToolError("Only a chain has steps.")
    series = _filled(SeriesForm, None, _new(data, NewSeries), "series")
    return series, [new_step(step, f"step {number}") for number, step in enumerate(steps, start=1)]


def new_step(data: Data, what: str = "step") -> StepForm:
    return _filled(StepForm, None, _new(data, StepFields), what)


def changed_series(series: Series, changes: Data) -> SeriesForm | ImportedSeriesForm:
    """(Of a series from Google Calendar only what is the user's.)"""
    if series.imported:
        return _filled(ImportedSeriesForm, series, changes, "series")
    return _filled(SeriesForm, series, changes, "series")


def changed_step(step: Step, changes: Data) -> StepForm:
    return _filled(StepForm, step, changes, "step")


def new_event_time(series: Series, data: Data) -> EventTimeForm:
    return _filled(EventTimeForm, EventTime(series=series), _new(data, EventTimeFields), "event time")


def changed_event_time(given: EventTime, changes: Data) -> EventTimeForm:
    return _filled(EventTimeForm, given, changes, "event time")


def new_label(data: Data) -> LabelForm:
    return _filled(LabelForm, None, _new(data, AddLabelArguments), "label")


def changed_label(label: Label, changes: Data) -> LabelForm:
    return _filled(LabelForm, label, changes, "label")


def new_label_time(label: Label, data: Data) -> LabelTimeForm:
    return _filled(LabelTimeForm, LabelTime(label=label), _on_days(_new(data, LabelTimeFields)), "label time")


def changed_label_time(given: LabelTime, changes: Data) -> LabelTimeForm:
    return _filled(LabelTimeForm, given, _on_days(changes), "label time")


def _on_days(given: Data) -> Data:
    """The page's form asks for days, not moments."""
    days = {name: timezone.localdate(given[name]) for name in ("first_day", "last_day") if given.get(name) is not None}
    return {**given, **days}
