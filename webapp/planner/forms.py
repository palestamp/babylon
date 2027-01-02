from collections.abc import MutableMapping, Sequence
from datetime import date, datetime, time, timedelta
from typing import Any

from django import forms
from django.core.exceptions import ValidationError
from django.db import models
from django.forms.utils import from_current_timezone, to_current_timezone
from django.utils import timezone
from django.utils.safestring import SafeString

from webapp.forms import BootstrapFormMixin, DateInput

from . import palette
from .models import DEADLINE_TOO_EARLY, DEFAULT_MIN_PART_MINUTES, EventTime, Label, LabelTime, Series, Step
from .services import config, work_calendar
from .services.local_time import floor_minute, on_wall, wall
from .services.overview import DAY_NAMES, RULE_DAYS
from .services.windows import own_start
from .solver import quoted

WEEKDAYS = [("0", "Mon"), ("1", "Tue"), ("2", "Wed"), ("3", "Thu"), ("4", "Fri"), ("5", "Sat"), ("6", "Sun")]

# What each kind of series uses; the rest is cleared on save so a series never carries stale settings.
EVENT_FIELDS = {"start", "duration_minutes", "show_on_year"}
RECURRING_FIELDS = {"rrule", "until"}
CHAIN_FIELDS = {"label", "not_before", "deadline", "spread"}
KIND_FIELDS = {
    Series.Kind.SINGLE: EVENT_FIELDS,
    Series.Kind.RECURRING: EVENT_FIELDS | RECURRING_FIELDS,
    Series.Kind.CHAIN: CHAIN_FIELDS,
}
KINDS = [(kind.value, kind.label) for kind in KIND_FIELDS]  # what you can make: a busy series is Google's


class SplitDateTimeInput(forms.MultiWidget):
    """A date and a time input side by side; the time may be left empty."""

    template_name = "django/forms/widgets/splitdatetime.html"

    def __init__(self, attrs: dict[str, Any] | None = None) -> None:
        super().__init__([DateInput(), TimeInput()], attrs)

    def decompress(self, value: datetime | None) -> list[Any]:
        if value is None:
            return [None, None]
        value = to_current_timezone(value)
        return [value.date(), value.time()]


DATE_HINT = "Leave the time blank to start from midnight."
DEADLINE_HINT = "Leave the time blank to include the whole day."
NEXT_DAY_HINT = "If the end time is the same as or earlier than the start, the hours end the next day."
LENGTH = "Duration (min)"
TITLE_REQUIRED = {"required": "Enter a title."}
EARLIEST = "Earliest start"


class DateTimeField(forms.SplitDateTimeField):
    """A date with an optional time of day: a date alone means 00:00 (local time)."""

    widget = SplitDateTimeInput
    hint = DATE_HINT

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.help_text = f"{self.help_text} {self.hint}".strip()

    def get_bound_field(self, form: forms.BaseForm, field_name: str) -> forms.BoundField:
        """Its two inputs have one label on the page, which names neither: each says which it is to a screen reader."""
        bound = super().get_bound_field(form, field_name)
        assert isinstance(self.widget, SplitDateTimeInput)
        for part, widget in zip(("date", "time"), self.widget.widgets, strict=True):
            widget.attrs["aria-label"] = f"{bound.label}, {part}"
        return bound

    def compress(self, data_list: Sequence[Any] | None) -> datetime | None:
        if not data_list or all(value in self.empty_values for value in data_list):
            return None
        if data_list[0] in self.empty_values:
            raise ValidationError("Enter a date as well.", code="invalid_date")
        return from_current_timezone(datetime.combine(data_list[0], data_list[1] or time.min))


class DeadlineInput(SplitDateTimeInput):
    def decompress(self, value: datetime | None) -> list[Any]:
        day, clock = super().decompress(value)
        if clock == time.min:
            return [day - timedelta(days=1), None]
        return [day, clock]


def deadline_at(day: date, clock: time | None) -> datetime:
    if clock is None:
        day, clock = day + timedelta(days=1), time.min
    return from_current_timezone(datetime.combine(day, clock))


class DeadlineField(DateTimeField):
    widget = DeadlineInput
    hint = DEADLINE_HINT

    def compress(self, data_list: Sequence[Any] | None) -> datetime | None:
        if data_list and data_list[0]:
            return deadline_at(data_list[0], data_list[1])
        return super().compress(data_list)


class RepeatUntilInput(SplitDateTimeInput):
    def decompress(self, value: datetime | None) -> list[Any]:
        day, clock = super().decompress(value)
        return [day, None if clock == time.max else clock]


class RepeatUntilField(DateTimeField):
    """Recurrence uses an inclusive last start, unlike a deadline's finish boundary."""

    widget = RepeatUntilInput
    hint = DEADLINE_HINT

    def compress(self, data_list: Sequence[Any] | None) -> datetime | None:
        if data_list and data_list[0] and data_list[1] is None:
            return from_current_timezone(datetime.combine(data_list[0], time.max))
        return super().compress(data_list)


class TimeInput(forms.TimeInput):
    input_type = "time"

    def __init__(self, **kwargs: Any) -> None:
        kwargs["format"] = "%H:%M"
        super().__init__(**kwargs)


class Swatches(forms.RadioSelect):
    template_name = "planner/partials/swatches.html"


class Days(forms.CheckboxSelectMultiple):
    """The one way to choose days of the week, on every form."""

    template_name = "planner/partials/days.html"


class ColorForm(BootstrapFormMixin):
    """A form with a colour picked from the presets (`palette.py`)."""

    initial: MutableMapping[str, Any]

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        row: Series | Label = self.instance  # type: ignore[attr-defined]  # a ModelForm's
        choices = list(palette.PRESETS)
        color = palette.current(row.color)
        self.initial["color"] = _offered_color if row.pk is None else color
        if row.pk is not None and color not in dict(choices):
            choices.append((color, "Current colour"))
        self.fields["color"] = forms.ChoiceField(choices=choices, widget=Swatches(), label="Colour")


def _offered_color() -> str:
    labels = Label.objects.order_by().values_list("color")
    used = Series.objects.order_by().values_list("color").union(labels, all=True).order_by("color")
    return palette.least_used(color for (color,) in used)


class RepeatFields:
    """The days that the fields of a repeat offer (`partials/repeat.html`)."""

    rule_days = tuple(RULE_DAYS.items())  # what the repeat fields write in a rule

    def rule_day_boxes(self) -> SafeString:
        """The days of a custom repeat: `repeat.js` writes them in the rule, so they have no name to be posted by."""
        return Days(choices=DAY_NAMES.items()).render("", [], {"class": "form-check-input", "x-model": "days"})


class SeriesForm(RepeatFields, ColorForm, forms.ModelForm):  # type: ignore[type-arg]  # ModelForm isn't subscriptable at runtime
    weekdays = forms.MultipleChoiceField(
        choices=WEEKDAYS,
        required=False,
        widget=Days,
        label="Days",
    )

    class Meta:
        model = Series
        fields = [
            "title",
            "kind",
            "priority",
            "draining",
            "color",
            "label",
            "description",
            "start",
            "duration_minutes",
            "show_on_year",
            "rrule",
            "until",
            "not_before",
            "deadline",
            "spread",
            "depends_on",
        ]
        field_classes = {
            "start": DateTimeField,
            "until": RepeatUntilField,
            "not_before": DateTimeField,
            "deadline": DeadlineField,
        }
        widgets = {
            "kind": forms.Select(attrs={"x-model": "kind"}),
            "description": forms.Textarea(attrs={"rows": 2}),
            "depends_on": forms.CheckboxSelectMultiple(),
            "rrule": forms.HiddenInput(attrs={"x-ref": "rule"}),  # the fields that write it: `repeat.js`
        }
        labels = {
            "label": "Schedule",
            "duration_minutes": LENGTH,
            "until": "Repeat until",
            "not_before": EARLIEST,
            "spread": "Spread evenly",
            "depends_on": "Depends on",
        }
        help_texts = {
            "label": "Work is planned in the schedule's hours, on the days you select.",
            "spread": "Distribute work across the available time until the deadline.",
            "depends_on": "Work on this project begins after the selected projects are complete.",
        }
        error_messages = {"title": TITLE_REQUIRED}

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        kind = self.fields["kind"]
        assert isinstance(kind, forms.ChoiceField)
        kind.choices = KINDS  # no blank choice
        self.fields["kind"].initial = Series.Kind.SINGLE
        label = self.fields["label"]
        assert isinstance(label, forms.ModelChoiceField)
        label.empty_label = "Any time"
        self.fields["weekdays"].initial = list(self.instance.allowed_weekdays)
        self.fields["weekdays"].widget.attrs["class"] = "form-check-input"
        self.fields["depends_on"].widget.attrs["class"] = "form-check-input"
        if self.instance.pk:
            # steps belong to a chain, so a series keeps its kind
            self.fields["kind"].disabled = True
            depends_on = self.fields["depends_on"]
            assert isinstance(depends_on, forms.ModelMultipleChoiceField)
            assert depends_on.queryset is not None
            depends_on.queryset = depends_on.queryset.exclude(pk=self.instance.pk)

    def clean(self) -> dict[str, Any]:
        cleaned = super().clean() or {}
        kind = cleaned.get("kind")
        weekdays = "".join(sorted(cleaned.get("weekdays") or []))
        if kind == Series.Kind.CHAIN and not weekdays:
            self.add_error("weekdays", "Select at least one day.")
        if weekdays:
            self.instance.allowed_weekdays = weekdays
        if kind != Series.Kind.CHAIN:
            cleaned["depends_on"] = Series.objects.none()
        elif self.instance.pk and self._would_wait_for_itself(cleaned.get("depends_on")):
            self.add_error("depends_on", "These projects would depend on each other. Remove one of the dependencies.")
        if kind in KIND_FIELDS:
            used = KIND_FIELDS[Series.Kind(kind)]
            for name in (EVENT_FIELDS | RECURRING_FIELDS | CHAIN_FIELDS) - used:
                empty = {"rrule": "", "spread": False, "show_on_year": False}.get(name)
                setattr(self.instance, name, empty)
                cleaned[name] = empty
        return cleaned

    def _would_wait_for_itself(self, chosen: Any) -> bool:
        """True if one of the chosen chains already waits, directly or not, for this one."""
        frontier = {series.pk for series in chosen or []}
        seen: set[int] = set()
        while frontier:
            if self.instance.pk in frontier:
                return True
            seen |= frontier
            through = Series.depends_on.through.objects.filter(from_series_id__in=frontier)
            frontier = set(through.values_list("to_series_id", flat=True)) - seen
        return False


class EventForm(SeriesForm):
    """What all times of an event share. When it is, is edited on its page, each time by itself (`EventTimeForm`)."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        for name in ("start", "duration_minutes", "rrule", "until"):
            del self.fields[name]


class ImportedSeriesForm(ColorForm, forms.ModelForm):  # type: ignore[type-arg]
    """A series imported from Google Calendar: Google owns the rest (`services/google_sync.py`)."""

    class Meta:
        model = Series
        fields = ["priority", "draining", "color", "show_on_year"]


class EventTimeForm(RepeatFields, BootstrapFormMixin, forms.ModelForm):  # type: ignore[type-arg]
    """One time of an event, here a further one of a repeating event."""

    TIME = frozenset({"start", "duration_minutes", "rrule"})

    class Meta:
        model = EventTime
        fields = ["start", "duration_minutes", "rrule", "until"]
        field_classes = {"start": DateTimeField, "until": RepeatUntilField}
        widgets = {"rrule": forms.HiddenInput(attrs={"x-ref": "rule"})}
        labels = {"duration_minutes": LENGTH, "until": "Repeat until"}
        help_texts = {"until": "Leave blank to repeat indefinitely."}
        error_messages = {
            "start": {"required": "Enter the event start date."},
            "duration_minutes": {"required": "Enter the event duration."},
            "rrule": {"required": "Enter a recurrence rule or select another repeat option."},
        }

    @property
    def changes_time(self) -> bool:
        """More than its end."""
        return bool(self.TIME & set(self.changed_data))


class FirstTimeForm(EventTimeForm):
    """The first time of an event, which is in its own row; the only one of a single event, which doesn't repeat."""

    class Meta(EventTimeForm.Meta):
        model = Series  # type: ignore[assignment]  # the same fields, of another row

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if self.instance.kind == Series.Kind.SINGLE:
            del self.fields["rrule"], self.fields["until"]
        for name in self.TIME & self.fields.keys():
            self.fields[name].required = True  # (the row also holds projects, which have none)


class LabelForm(ColorForm, forms.ModelForm):  # type: ignore[type-arg]
    """A label: all time except other labels, or the times it gets (`LabelTimeForm`). A new one can be given its first
    weekly time here."""

    weekdays = forms.MultipleChoiceField(
        choices=WEEKDAYS,
        required=False,
        initial=[day for day, _ in WEEKDAYS],
        widget=Days,
        label="Days",
    )
    time_start = forms.TimeField(required=False, widget=TimeInput(), label="From")
    time_end = forms.TimeField(required=False, widget=TimeInput(), label="Until", help_text=NEXT_DAY_HINT)

    class Meta:
        model = Label
        fields = ["name", "color", "all_time", "outside"]
        labels = {"all_time": "Available at all times"}
        widgets = {
            "all_time": forms.CheckboxInput(attrs={"x-model": "all"}),
            "outside": forms.CheckboxSelectMultiple(),
        }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["outside"].widget.attrs["class"] = "form-check-input"
        self.fields["weekdays"].widget.attrs["class"] = "form-check-input"
        if self.instance.pk:
            for name in ("weekdays", "time_start", "time_end"):
                del self.fields[name]
            outside = self.fields["outside"]
            assert isinstance(outside, forms.ModelMultipleChoiceField)
            assert outside.queryset is not None
            outside.queryset = outside.queryset.exclude(pk=self.instance.pk)

    def clean_name(self) -> str:
        name = str(self.cleaned_data["name"])
        if name.casefold() == Label.DEFAULT:
            raise ValidationError(f"“{Label.DEFAULT}” is reserved. Choose another name.")
        if Label.objects.filter(name__iexact=name).exclude(pk=self.instance.pk).exists():
            raise ValidationError(f"A schedule named “{name}” already exists.")
        return name

    def clean(self) -> dict[str, Any]:
        cleaned = super().clean() or {}
        times = [cleaned.get("time_start"), cleaned.get("time_end")]
        if not cleaned.get("all_time"):
            cleaned["outside"] = Label.objects.none()
            if None in times and any(times):
                self.add_error("time_start", "Enter both a start and an end time.")
            if all(moment is not None for moment in times) and not cleaned.get("weekdays"):
                self.add_error("weekdays", "Select at least one day.")
        elif any(moment is not None for moment in times) or self.instance.pk and self.instance.times.exists():
            self.add_error("all_time", "Remove the existing hours before selecting “Available at all times”.")
        elif self.instance.pk and self.instance.left_out_by.exists():
            names = [label.name for label in self.instance.left_out_by.all()]
            those = "excludes these hours. Remove that exclusion first."
            if len(names) > 1:
                those = "exclude these hours. Remove those exclusions first."
            self.add_error("all_time", f"{quoted(names)} {those}")
        return cleaned

    def first_time(self) -> LabelTime | None:
        """The weekly time asked for with a new label, from today on (not saved)."""
        start, end = self.cleaned_data.get("time_start"), self.cleaned_data.get("time_end")
        if start is None or end is None:
            return None
        given = LabelTime(label=self.instance)
        lay_out(given, self.cleaned_data["weekdays"], start, end, timezone.localdate())
        return given


def lay_out(given: LabelTime, weekdays: Sequence[str], start: time, end: time, first_day: date) -> None:
    """Every one of these weekdays from `first_day` on, or without any only that day."""
    days = sorted(int(day) for day in weekdays)
    first = min((first_day + timedelta(days=(day - first_day.weekday()) % 7) for day in days), default=first_day)
    begins, ends = datetime.combine(first, start), datetime.combine(first, end)
    given.start = on_wall(begins)
    given.duration_minutes = ((ends if ends > begins else ends + timedelta(days=1)) - begins) // timedelta(minutes=1)
    given.rrule = f"FREQ=WEEKLY;BYDAY={','.join(WEEKDAYS[day][1][:2].upper() for day in days)}" if days else ""


class LabelTimeForm(BootstrapFormMixin, forms.ModelForm):  # type: ignore[type-arg]
    """One time of a label: some days of every week, or one day."""

    HOURS = frozenset({"weekdays", "time_start", "time_end", "first_day"})

    weekdays = forms.MultipleChoiceField(
        choices=WEEKDAYS,
        required=False,
        initial=[day for day, _ in WEEKDAYS],
        widget=Days,
        label="Repeat on",
        help_text="Leave all days unchecked to apply these hours once.",
    )
    time_start = forms.TimeField(widget=TimeInput(), label="From")
    time_end = forms.TimeField(widget=TimeInput(), label="Until", help_text=NEXT_DAY_HINT)
    first_day = forms.DateField(
        widget=DateInput(),
        label="Start date",
        help_text="Repeating hours begin on the first selected weekday on or after this date.",
    )
    last_day = forms.DateField(
        required=False, widget=DateInput(), label="End date", help_text="Leave blank to repeat indefinitely."
    )

    class Meta:
        model = LabelTime
        fields: list[str] = []

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        instance = kwargs.get("instance")
        shown = _hours_now(instance) if instance is not None and instance.pk else {"first_day": timezone.localdate()}
        kwargs["initial"] = {**shown, **(kwargs.get("initial") or {})}
        super().__init__(*args, **kwargs)
        self.fields["weekdays"].widget.attrs["class"] = "form-check-input"

    def clean(self) -> dict[str, Any]:
        cleaned = super().clean() or {}
        if self.errors:
            return cleaned
        last_day = cleaned["last_day"]
        if last_day is not None and last_day < cleaned["first_day"]:
            self.add_error("last_day", "The end date can't be before the start date.")
        if self.changes_hours:
            lay_out(
                self.instance, cleaned["weekdays"], cleaned["time_start"], cleaned["time_end"], cleaned["first_day"]
            )
        repeats = last_day is not None and self.instance.repeats
        self.instance.until = on_wall(datetime.combine(last_day, cleaned["time_start"])) if repeats else None
        return cleaned

    @property
    def changes_hours(self) -> bool:
        """More than its last day."""
        return self.instance.pk is None or bool(self.HOURS & set(self.changed_data))


def _hours_now(given: LabelTime) -> dict[str, Any]:
    """What the form shows of a time, after the latest "this and following" change."""
    begins, minutes = wall(given.start), given.duration_minutes
    latest = given.retimes.last()
    if latest is not None:
        begins, minutes = begins + timedelta(minutes=latest.shift_minutes), latest.duration_minutes
    rule = dict(piece.split("=", 1) for piece in given.rrule.split(";") if "=" in piece)
    names = [name[:2].upper() for _, name in WEEKDAYS]
    if "BYDAY" in rule:
        days = [str(names.index(day)) for day in rule["BYDAY"].split(",") if day in names]
    else:
        days = {"DAILY": [day for day, _ in WEEKDAYS], "WEEKLY": [str(begins.weekday())]}.get(rule.get("FREQ", ""), [])
    return {
        "weekdays": days,
        "time_start": begins.time(),
        "time_end": (begins + timedelta(minutes=minutes)).time(),
        "first_day": begins.date(),
        "last_day": wall(given.until).date() if given.until is not None else None,
    }


STEP_TITLE_LENGTH = 40  # what two lines of a card on the week hold
STEP_TITLE_HINT = f"Up to {STEP_TITLE_LENGTH} characters. Put additional details in the description."


class StepForm(BootstrapFormMixin, forms.ModelForm):  # type: ignore[type-arg]
    class Meta:
        model = Step
        fields = [
            "title",
            "description",
            "duration_minutes",
            "splittable",
            "min_part_minutes",
            "amount",
            "unit",
            "not_before",
            "deadline",
        ]
        field_classes = {"not_before": DateTimeField, "deadline": DeadlineField}
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}
        labels = {
            "duration_minutes": "Estimated duration (min)",
            "splittable": "Allow splitting",
            "min_part_minutes": "Minimum block duration (min)",
            "unit": "Unit",
            "amount": "Total",
            "not_before": EARLIEST,
        }
        help_texts = {
            "title": STEP_TITLE_HINT,
            "duration_minutes": "The planner uses this to schedule the work.",
            "amount": "",  # (the page says it once, under both)
            "unit": "",
        }
        error_messages = {"title": TITLE_REQUIRED, "duration_minutes": {"required": "Enter the step duration."}}

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["min_part_minutes"].required = False
        start = own_start(self.instance, timezone.now())
        if start is not None:  # a wait you asked for elsewhere ("in an hour") is its earliest start too
            self.initial["not_before"] = floor_minute(start)

    def clean_title(self) -> str:
        """Only a new or changed title has to be short, so a step named before the limit can still be edited."""
        title = str(self.cleaned_data["title"])
        if len(title) > STEP_TITLE_LENGTH and title != self.initial.get("title"):
            raise ValidationError(
                f"Use up to {STEP_TITLE_LENGTH} characters. Put additional details in the description.",
                code="too_long",
            )
        return title

    def clean_min_part_minutes(self) -> int:
        return int(self.cleaned_data["min_part_minutes"] or DEFAULT_MIN_PART_MINUTES)

    def clean_not_before(self) -> datetime | None:
        """Left as it was shown, it stays as it is stored: a wait keeps being one."""
        start: datetime | None = self.cleaned_data["not_before"]
        return start if "not_before" in self.changed_data else self.instance.not_before

    def clean(self) -> dict[str, Any]:
        """(The model compares the deadline with the earliest start it stores, which a wait can be later than.)"""
        cleaned: dict[str, Any] = super().clean() or self.cleaned_data
        deadline, shown = cleaned.get("deadline"), self.initial.get("not_before")
        if (
            deadline is not None
            and shown is not None
            and {"deadline"} == {"deadline", "not_before"} & {*self.changed_data}
        ):
            stored = self.instance.not_before
            if deadline <= shown and (stored is None or deadline > stored):  # else the model says it
                self.add_error("deadline", DEADLINE_TOO_EARLY)
        return cleaned

    def clean_amount(self) -> int | None:
        """An open step has something left to do. (Counted in another unit, what was done says nothing: see `save_step`.)"""
        amount: int | None = self.cleaned_data["amount"]
        step = self.instance
        if amount is not None and step.pk and step.done_at is None and "unit" not in self.changed_data:
            done = sum(part.amount or 0 for part in step.parts.filter(done_at__isnull=False))
            if amount <= done:
                raise ValidationError(
                    f"You've already completed {done} {step.unit}. Enter a total greater than {done}."
                )
        return amount


def with_defaults[F: forms.BaseModelForm](  # type: ignore[type-arg]
    form: type[F], values: dict[str, Any], instance: models.Model | None = None, posted: dict[str, str] | None = None
) -> F:
    """The form bound to the row as it is (or to a new one's defaults), with `values` (by field name) over it, and then what a shorter form
    `posted` as it is (by the names of the widgets: a date and a time apart)."""
    shown = form(instance=instance)
    filled = {field.name: field.value() for field in shown} | values
    data: dict[str, Any] = {}
    for name, value in filled.items():
        widget = shown.fields[name].widget
        if isinstance(widget, forms.MultiWidget):
            data |= {f"{name}_{n}": piece for n, piece in enumerate(widget.decompress(value) or [])}
        else:
            data[name] = value
    return form(data=data | (posted or {}), instance=instance)


class MoveStepForm(forms.Form):
    when = DateTimeField(required=False)


class StepAboutForm(forms.Form):
    """What a step is about and when the rest of it may be worked on; an empty date is no limit."""

    description = forms.CharField(required=False)
    start = DateTimeField(required=False)
    deadline = DeadlineField(required=False)

    def clean(self) -> dict[str, Any]:
        start, deadline = self.cleaned_data.get("start"), self.cleaned_data.get("deadline")
        if start is not None and deadline is not None and deadline <= start:
            self.add_error("deadline", DEADLINE_TOO_EARLY)
        return self.cleaned_data

    def given(self) -> dict[str, Any]:
        """Only what was posted: a completed step has no dates to edit."""
        return {
            name: value
            for name, value in self.cleaned_data.items()
            if not self.fields[name].widget.value_omitted_from_data(self.data, self.files, self.add_prefix(name))
        }


class WorkHoursForm(BootstrapFormMixin, forms.Form):
    """Which label covers your working hours (`services/work_calendar.py`)."""

    label = forms.ModelChoiceField(
        Label.objects.filter(all_time=False),
        required=False,
        empty_label=f"Default · {work_calendar.USUAL_HOURS}",
        label="Working hours",
    )


class SettingsForm(BootstrapFormMixin, forms.Form):
    """One field per planner setting (see `services/config.py`): a choice, a slider or a whole number; empty
    means the default."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.initial = dict(self.initial)  # not the caller's: choices are shown by name
        for definition in config.definitions():
            if definition.options:
                names = [name for name, _label in definition.options]
                self.fields[definition.key] = forms.TypedChoiceField(
                    choices=definition.options,
                    coerce=names.index,
                    empty_value=None,
                    required=False,
                    label=definition.label,
                    help_text=definition.help,
                    widget=forms.RadioSelect,
                )
                self.initial[definition.key] = names[self.initial.get(definition.key, definition.default)]
                continue
            if definition.unbounded is not None:
                switch = f"{definition.key}_unbounded"
                self.fields[switch] = forms.BooleanField(required=False, label=definition.switch_label)
                selected = self.initial.get(definition.key, definition.default) == definition.unbounded
                self.initial[switch] = selected
                if selected:
                    self.initial[definition.key] = None
            self.fields[definition.key] = forms.IntegerField(
                required=False,
                min_value=definition.minimum,
                max_value=definition.maximum,
                step_size=definition.step,
                label=definition.label,
                help_text=definition.help,
                widget=forms.NumberInput(attrs={"placeholder": definition.shown(definition.default)})
                if definition.maximum is None
                else forms.NumberInput(attrs={"type": "range"}),
            )

    def clean(self) -> dict[str, Any]:
        cleaned = super().clean() or {}
        for definition in config.definitions():
            if definition.unbounded is not None and cleaned.get(f"{definition.key}_unbounded"):
                cleaned[definition.key] = definition.unbounded
        return cleaned
