from collections.abc import Sequence
from datetime import datetime, time, timedelta
from typing import Any

from django import forms
from django.core.exceptions import ValidationError
from django.forms.utils import from_current_timezone, to_current_timezone
from django.utils import timezone

from webapp.forms import BootstrapFormMixin, DateInput

from .models import DEFAULT_MIN_PART_MINUTES, Label, Series, Step
from .services import config
from .services.local_time import on_wall

WEEKDAYS = [("0", "Mon"), ("1", "Tue"), ("2", "Wed"), ("3", "Thu"), ("4", "Fri"), ("5", "Sat"), ("6", "Sun")]

# What each kind of series uses; the rest is cleared on save so a series never carries stale settings.
EVENT_FIELDS = {"start", "duration_minutes", "show_on_year"}
RECURRING_FIELDS = {"rrule", "until"}
CHAIN_FIELDS = {"not_before", "deadline", "spread", "window_start", "window_end"}
KIND_FIELDS = {
    Series.Kind.SINGLE: EVENT_FIELDS,
    Series.Kind.RECURRING: EVENT_FIELDS | RECURRING_FIELDS,
    Series.Kind.CHAIN: CHAIN_FIELDS,
}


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


DATE_HINT = "A date alone means 00:00, the start of that day."


class DateTimeField(forms.SplitDateTimeField):
    """A date with an optional time of day: a date alone means 00:00 (local time)."""

    widget = SplitDateTimeInput

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.help_text = f"{self.help_text} {DATE_HINT}".strip()

    def compress(self, data_list: Sequence[Any] | None) -> datetime | None:
        if not data_list or all(value in self.empty_values for value in data_list):
            return None
        if data_list[0] in self.empty_values:
            raise ValidationError("Pick a date as well.", code="invalid_date")
        return from_current_timezone(datetime.combine(data_list[0], data_list[1] or time.min))


class TimeInput(forms.TimeInput):
    input_type = "time"

    def __init__(self, **kwargs: Any) -> None:
        kwargs["format"] = "%H:%M"
        super().__init__(**kwargs)


class ColorInput(forms.TextInput):
    input_type = "color"


class SeriesForm(BootstrapFormMixin, forms.ModelForm):  # type: ignore[type-arg]  # ModelForm isn't subscriptable at runtime
    weekdays = forms.MultipleChoiceField(choices=WEEKDAYS, required=False, widget=forms.CheckboxSelectMultiple)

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
            "window_start",
            "window_end",
        ]
        field_classes = {
            "start": DateTimeField,
            "until": DateTimeField,
            "not_before": DateTimeField,
            "deadline": DateTimeField,
        }
        widgets = {
            "kind": forms.Select(attrs={"x-model": "kind"}),
            "color": ColorInput(),
            "label": forms.Select(attrs={"x-model": "label"}),
            "description": forms.Textarea(attrs={"rows": 2}),
            "depends_on": forms.CheckboxSelectMultiple(),
            "window_start": TimeInput(),
            "window_end": TimeInput(),
            "rrule": forms.TextInput(attrs={"list": "rrule-presets", "placeholder": "FREQ=WEEKLY;BYDAY=MO,WE"}),
        }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        kind = self.fields["kind"]
        assert isinstance(kind, forms.ChoiceField)
        kind.choices = Series.Kind.choices  # no blank choice
        self.fields["kind"].initial = Series.Kind.SINGLE
        label = self.fields["label"]
        assert isinstance(label, forms.ModelChoiceField)
        label.empty_label = f"none ({Label.DEFAULT})"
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
            self.add_error("weekdays", "Pick at least one day.")
        if weekdays:
            self.instance.allowed_weekdays = weekdays
        if kind != Series.Kind.CHAIN:
            cleaned["depends_on"] = Series.objects.none()
        elif self.instance.pk and self._would_wait_for_itself(cleaned.get("depends_on")):
            self.add_error("depends_on", "That would make the chains wait for each other.")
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


class ImportedSeriesForm(BootstrapFormMixin, forms.ModelForm):  # type: ignore[type-arg]
    """A series imported from Google Calendar: Google owns the rest (`services/google_sync.py`)."""

    class Meta:
        model = Series
        fields = ["priority", "draining", "color", "show_on_year"]
        widgets = {"color": ColorInput()}


class LabelForm(BootstrapFormMixin, forms.ModelForm):  # type: ignore[type-arg]
    """A label: all time except other labels, or the times it gets. A new one can be given its first weekly time here;
    more are added, and all are changed, as events that carry the label."""

    weekdays = forms.MultipleChoiceField(
        choices=WEEKDAYS,
        required=False,
        initial=[day for day, _ in WEEKDAYS],
        widget=forms.CheckboxSelectMultiple,
        label="days",
    )
    time_start = forms.TimeField(required=False, widget=TimeInput(), label="from")
    time_end = forms.TimeField(
        required=False,
        widget=TimeInput(),
        label="until",
        help_text="Earlier than the start: it ends the next day.",
    )

    class Meta:
        model = Label
        fields = ["name", "all_time", "outside"]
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
            raise ValidationError(f'All time has the label "{Label.DEFAULT}" already: pick another name.')
        if Label.objects.filter(name__iexact=name).exclude(pk=self.instance.pk).exists():
            raise ValidationError(f'There is a label "{name}" already.')
        return name

    def clean(self) -> dict[str, Any]:
        cleaned = super().clean() or {}
        times = [cleaned.get("time_start"), cleaned.get("time_end")]
        if not cleaned.get("all_time"):
            cleaned["outside"] = Label.objects.none()
            if None in times and any(times):
                self.add_error("time_start", "Give both the start and the end, or neither.")
            if all(moment is not None for moment in times) and not cleaned.get("weekdays"):
                self.add_error("weekdays", "Pick at least one day.")
        elif any(moment is not None for moment in times):
            self.add_error("all_time", "A label covers all time or the times you give it, not both.")
        elif self.instance.pk and self.instance.series.exclude(kind=Series.Kind.CHAIN).exists():
            self.add_error("all_time", "It has times of its own: delete those first.")
        elif self.instance.pk and self.instance.left_out_by.exists():
            names = ", ".join(f'"{label}"' for label in self.instance.left_out_by.all())
            self.add_error("all_time", f"{names} leaves it out, so it needs times of its own.")
        return cleaned

    def first_time(self) -> Series | None:
        """The weekly time asked for with a new label, from today on (not saved)."""
        start, end = self.cleaned_data.get("time_start"), self.cleaned_data.get("time_end")
        if start is None or end is None:
            return None
        weekdays = sorted(int(day) for day in self.cleaned_data["weekdays"])
        today = timezone.localdate()
        first = min(today + timedelta(days=(day - today.weekday()) % 7) for day in weekdays)
        begins, ends = datetime.combine(first, start), datetime.combine(first, end)
        length = (ends if ends > begins else ends + timedelta(days=1)) - begins
        return Series(
            title=self.cleaned_data["name"],
            kind=Series.Kind.RECURRING,
            start=on_wall(begins),
            duration_minutes=length // timedelta(minutes=1),
            rrule=f"FREQ=WEEKLY;BYDAY={','.join(WEEKDAYS[day][1][:2].upper() for day in weekdays)}",
        )


STEP_TITLE_LENGTH = 40  # what two lines of a card on the week hold
STEP_TITLE_HINT = (
    f"A short name, at most {STEP_TITLE_LENGTH} characters; chapters, pages and sources go in the description."
)


class StepForm(BootstrapFormMixin, forms.ModelForm):  # type: ignore[type-arg]
    class Meta:
        model = Step
        fields = [
            "title",
            "description",
            "duration_minutes",
            "splittable",
            "min_part_minutes",
            "not_before",
            "deadline",
        ]
        field_classes = {"not_before": DateTimeField, "deadline": DateTimeField}
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}
        help_texts = {"title": STEP_TITLE_HINT}

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["min_part_minutes"].required = False

    def clean_title(self) -> str:
        """Only a new or changed title has to be short, so a step named before the limit can still be edited."""
        title = str(self.cleaned_data["title"])
        if len(title) > STEP_TITLE_LENGTH and title != self.initial.get("title"):
            raise ValidationError(
                f"Keep the title to {STEP_TITLE_LENGTH} characters (this one has {len(title)}): "
                "chapters, pages and sources go in the description.",
                code="too_long",
            )
        return title

    def clean_min_part_minutes(self) -> int:
        return int(self.cleaned_data["min_part_minutes"] or DEFAULT_MIN_PART_MINUTES)


class MoveStepForm(forms.Form):
    when = DateTimeField(required=False)


class StepDeadlineForm(forms.Form):
    """A step's deadline as its chain's page says it: the last day to work on it, or a time on that day."""

    day = forms.DateField()
    time = forms.TimeField(required=False)

    def deadline(self) -> datetime:
        """Without a time (or at 00:00) the whole day counts, so the deadline is the midnight that ends it."""
        day, clock = self.cleaned_data["day"], self.cleaned_data["time"]
        if not clock:
            day, clock = day + timedelta(days=1), time.min
        return timezone.make_aware(datetime.combine(day, clock))


class SettingsForm(BootstrapFormMixin, forms.Form):
    """One whole-number field per planner setting (see `services/config.py`); empty means the default."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        for definition in config.definitions():
            self.fields[definition.key] = forms.IntegerField(
                required=False,
                min_value=definition.minimum,
                label=definition.label,
                help_text=definition.help,
                widget=forms.NumberInput(attrs={"placeholder": str(definition.default)}),
            )
