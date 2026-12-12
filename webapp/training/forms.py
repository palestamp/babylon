from django import forms
from django.http import QueryDict

from webapp.forms import BootstrapFormMixin

from .models import Exercise, Program, SetType, Workout
from .services.planning import SetRow

MAX_REPS = 999


class ProgramForm(BootstrapFormMixin, forms.ModelForm):  # type: ignore[type-arg]  # ModelForm isn't subscriptable at runtime
    class Meta:
        model = Program
        fields = ["name"]


class WorkoutForm(BootstrapFormMixin, forms.ModelForm):  # type: ignore[type-arg]  # ModelForm isn't subscriptable at runtime
    class Meta:
        model = Workout
        fields = ["name", "note"]
        widgets = {"note": forms.Textarea(attrs={"rows": 2})}


class ExerciseForm(BootstrapFormMixin, forms.ModelForm):  # type: ignore[type-arg]  # ModelForm isn't subscriptable at runtime
    class Meta:
        model = Exercise
        fields = ["name", "kind"]


class AddExerciseForm(BootstrapFormMixin, forms.Form):
    """A catalogue exercise by name; a name not in the catalogue makes a new exercise of `kind`."""

    name = forms.CharField(max_length=100)
    kind = forms.ChoiceField(choices=Exercise.Kind.choices, initial=Exercise.Kind.WEIGHTED, required=False)


class PlannedSetRowForm(forms.Form):
    """One row of the set editor. An empty most-reps means exactly the fewest."""

    type = forms.ChoiceField(choices=SetType.choices)
    reps_min = forms.IntegerField(min_value=1, max_value=MAX_REPS)
    reps_max = forms.IntegerField(min_value=1, max_value=MAX_REPS, required=False)

    def clean(self) -> dict[str, object]:
        data = super().clean() or {}
        reps_min, reps_max = data.get("reps_min"), data.get("reps_max")
        if isinstance(reps_min, int):
            if reps_max is None:
                data["reps_max"] = reps_min
            elif isinstance(reps_max, int) and reps_max < reps_min:
                raise forms.ValidationError("The most reps can't be fewer than the fewest.")
        return data


def set_rows_from(post: QueryDict) -> tuple[list[SetRow], list[str]]:
    """The editor's rows (parallel `type`, `reps_min`, `reps_max` lists) and, per bad row, what is wrong."""
    types, mins, maxes = post.getlist("type"), post.getlist("reps_min"), post.getlist("reps_max")
    if not len(types) == len(mins) == len(maxes):
        return [], ["The sets were not sent whole: reload the page."]
    rows: list[SetRow] = []
    errors: list[str] = []
    for number, values in enumerate(zip(types, mins, maxes, strict=True), start=1):
        form = PlannedSetRowForm(dict(zip(("type", "reps_min", "reps_max"), values, strict=True)))
        if form.is_valid():
            data = form.cleaned_data
            rows.append(SetRow(type=data["type"], reps_min=data["reps_min"], reps_max=data["reps_max"]))
        else:
            reasons = [str(message) for messages in form.errors.values() for message in messages]
            errors.append(f"Set {number}: {' '.join(reasons)}")
    return rows, errors
