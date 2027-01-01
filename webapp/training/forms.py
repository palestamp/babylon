from django import forms
from django.http import QueryDict

from webapp.forms import BootstrapFormMixin

from .models import MAX_REPS_IN_RESERVE, Exercise, Load, Program, SetType, Workout, kind_of, loading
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


def load_field() -> forms.ChoiceField:
    return forms.ChoiceField(
        choices=[("", "not said"), *Load.choices],
        required=False,
        help_text="What a set's kg mean. total or per_hand: a weighted exercise; added (weight added to your body's) or "
        "assistance (weight taken off it): a bodyweight one. When given it decides the kind.",
    )


class ExerciseForm(BootstrapFormMixin, forms.ModelForm):  # type: ignore[type-arg]  # ModelForm isn't subscriptable at runtime
    """The pages send a `load`, which decides the kind; a kind alone does too."""

    kind = forms.ChoiceField(choices=Exercise.Kind.choices, required=False)
    load = load_field()

    class Meta:
        model = Exercise
        fields = ["name", "kind", "load"]

    def clean(self) -> dict[str, object]:
        data = super().clean() or {}
        kind, load = str(data.get("kind") or self.instance.kind), str(data.get("load") or "")
        if "load" not in self.data and kind_of(self.instance.load) == kind:
            load = self.instance.load
        data["kind"], data["load"] = loading(kind, load)
        self.instance.load = data["load"]  # (a field left out isn't set from the cleaned data)
        return data


LOAD_EXAMPLES = {  # for each `Load`: when it is this one, and what to type
    Load.TOTAL: "Barbell with its plates: 20 kg bar + 2 × 30 kg is 80. Also the number on a machine or a cable.",
    Load.PER_HAND: "Two 20 kg dumbbells is 20, not 40.",
    Load.ADDED: "Pull-ups or dips with 10 kg on a belt is 10. Your body alone: leave the kg empty.",
    Load.ASSISTANCE: "An assisted pull-up machine set to 15 kg is 15: the help it gives you. Without help: leave the kg empty.",
}


class NewExerciseForm(BootstrapFormMixin, forms.Form):
    """The page that adds an exercise to the catalogue: what its kg mean is always said, never a default."""

    name = forms.CharField(max_length=100, widget=forms.TextInput(attrs={"autocomplete": "off"}))
    load = forms.ChoiceField(
        choices=Load.choices,
        error_messages={"required": "Choose what you log: the numbers only compare when it is right."},
    )

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, label_suffix="", **kwargs)

    @property
    def loads(self) -> list[tuple[str, str, str]]:
        """Each choice with its label and its example."""
        return [(load.value, load.label, LOAD_EXAMPLES[load]) for load in Load]


class AddExerciseForm(BootstrapFormMixin, forms.Form):
    """A catalogue exercise by name; a name not in the catalogue makes a new exercise of `kind`, or of the kind its `load` has."""

    name = forms.CharField(max_length=100)
    kind = forms.ChoiceField(choices=Exercise.Kind.choices, initial=Exercise.Kind.WEIGHTED, required=False)
    load = load_field()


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


REPS_IN_RESERVE_CHOICES = [("", "–"), ("0", "0 (failure)"), ("1", "1"), ("2", "2"), ("3", "3"), ("4", "4+")]


class LogSetForm(forms.Form):
    """What you did in one set. A phone keyboard may type a decimal comma; weight is needed for a weighted
    exercise and optional for a bodyweight one. Reps in reserve (how hard it was) is optional."""

    reps = forms.IntegerField(min_value=0, max_value=MAX_REPS)
    weight = forms.DecimalField(min_value=0, max_digits=6, decimal_places=2, required=False)
    reps_in_reserve = forms.TypedChoiceField(
        choices=REPS_IN_RESERVE_CHOICES, coerce=int, empty_value=None, required=False
    )

    def __init__(self, data: QueryDict, *, kind: str) -> None:
        values = data.copy()
        values["weight"] = values.get("weight", "").strip().replace(",", ".")
        super().__init__(values)
        self.kind = kind

    def clean(self) -> dict[str, object]:
        data = super().clean() or {}
        if self.kind == Exercise.Kind.WEIGHTED and data.get("weight") is None and "weight" not in self.errors:
            raise forms.ValidationError("Enter the weight.")
        return data

    def problem(self) -> str:
        """The first thing wrong, short enough for a set row."""
        if "reps" in self.errors:
            return "Enter the reps."
        if "weight" in self.errors:
            return "That weight isn't a number of kg."
        if "reps_in_reserve" in self.errors:
            return f"Reps in reserve is 0 to {MAX_REPS_IN_RESERVE}."
        return " ".join(str(message) for message in self.non_field_errors())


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
