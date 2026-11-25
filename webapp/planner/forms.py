from typing import Any

from django import forms

from library.forms import BootstrapFormMixin

from .models import Series, Step

WEEKDAYS = [("0", "Mon"), ("1", "Tue"), ("2", "Wed"), ("3", "Thu"), ("4", "Fri"), ("5", "Sat"), ("6", "Sun")]

# What each kind of series uses; the rest is cleared on save so a series never carries stale settings.
EVENT_FIELDS = {"start", "duration_minutes"}
RECURRING_FIELDS = {"rrule", "until"}
CHAIN_FIELDS = {"not_before", "min_gap_minutes", "window_start", "window_end"}
KIND_FIELDS = {
    Series.Kind.SINGLE: EVENT_FIELDS,
    Series.Kind.RECURRING: EVENT_FIELDS | RECURRING_FIELDS,
    Series.Kind.CHAIN: CHAIN_FIELDS,
}


class DateTimeLocalInput(forms.DateTimeInput):
    input_type = "datetime-local"

    def __init__(self, **kwargs: Any) -> None:
        kwargs["format"] = "%Y-%m-%dT%H:%M"
        super().__init__(**kwargs)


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
            "color",
            "description",
            "start",
            "duration_minutes",
            "rrule",
            "until",
            "not_before",
            "min_gap_minutes",
            "window_start",
            "window_end",
        ]
        widgets = {  # noqa: RUF012
            "kind": forms.Select(attrs={"x-model": "kind"}),
            "color": ColorInput(),
            "description": forms.Textarea(attrs={"rows": 2}),
            "start": DateTimeLocalInput(),
            "until": DateTimeLocalInput(),
            "not_before": DateTimeLocalInput(),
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
        self.fields["weekdays"].initial = list(self.instance.allowed_weekdays)
        self.fields["weekdays"].widget.attrs["class"] = "form-check-input"
        if self.instance.pk:
            # steps belong to a chain, so a series keeps its kind
            self.fields["kind"].disabled = True

    def clean(self) -> dict[str, Any]:
        cleaned = super().clean() or {}
        kind = cleaned.get("kind")
        weekdays = "".join(sorted(cleaned.get("weekdays") or []))
        if kind == Series.Kind.CHAIN and not weekdays:
            self.add_error("weekdays", "Pick at least one day.")
        if weekdays:
            self.instance.allowed_weekdays = weekdays
        if kind in KIND_FIELDS:
            used = KIND_FIELDS[Series.Kind(kind)]
            for name in (EVENT_FIELDS | RECURRING_FIELDS | CHAIN_FIELDS) - used:
                empty = "" if name == "rrule" else (0 if name == "min_gap_minutes" else None)
                setattr(self.instance, name, empty)
                cleaned[name] = empty
        return cleaned


class StepForm(BootstrapFormMixin, forms.ModelForm):  # type: ignore[type-arg]
    class Meta:
        model = Step
        fields = ["title", "description", "duration_minutes"]
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}  # noqa: RUF012


class MoveStepForm(forms.Form):
    when = forms.DateTimeField(required=False, widget=DateTimeLocalInput())
