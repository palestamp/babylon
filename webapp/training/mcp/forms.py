"""The arguments of training's MCP tools: each a form, mostly a plan page's own form with what a tool call adds (the
row it acts on, a position), so a call is checked by the same rules as the page and its input schema is read off
the form (`webapp.mcp_server.forms`). Rows are found only among the caller's own (`.objects.of(user)`)."""

import re
import typing as t

from django import forms
from django.core.exceptions import ValidationError
from django.db.models import QuerySet

from webapp.mcp_server.forms import IdField, RowsField, ToolArguments

from ..forms import AddExerciseForm, ExerciseForm, PlannedSetRowForm, ProgramForm, WorkoutForm
from ..models import Exercise, Muscle, PlannedExercise, Program, SetType, Workout

MAX_SETS = 30  # planned sets of one exercise
MAX_SET_COUNT = 10  # sets alike in one row of "sets"
EXERCISE_ID = re.compile(r"ex(\d+)", re.IGNORECASE)


def _programs(user: t.Any) -> QuerySet[Program]:
    return Program.objects.of(user)


def _workouts(user: t.Any) -> QuerySet[Workout]:
    return Workout.objects.of(user).select_related("program")


def _planned(user: t.Any) -> QuerySet[PlannedExercise]:
    return PlannedExercise.objects.of(user).select_related("workout", "exercise")


def _program(**kwargs: t.Any) -> IdField:
    return IdField("prog", "program", _programs, **kwargs)


def _workout(**kwargs: t.Any) -> IdField:
    return IdField("wo", "workout", _workouts, **kwargs)


def _planned_exercise(**kwargs: t.Any) -> IdField:
    return IdField("pe", "planned exercise", _planned, **kwargs)


def _position() -> forms.IntegerField:
    return forms.IntegerField(min_value=1, required=False, help_text="The place to move it to, 1 is the first.")


def _sets() -> RowsField:
    return RowsField(
        PlannedSetRowForm,
        max_rows=MAX_SETS,
        repeat="count",
        max_repeat=MAX_SET_COUNT,
        defaults={"type": SetType.WORKING.value},
        required=False,
        help_text=(
            "The planned sets, in order; they replace the exercise's sets. Each row: type (default working), reps_min, "
            "reps_max (left out: exactly reps_min), count (sets alike, default 1). "
            'Example: [{"type": "warmup", "reps_min": 10}, {"reps_min": 6, "reps_max": 8, "count": 3}].'
        ),
    )


class ExerciseRefField(forms.CharField):
    """A catalogue exercise by id ("ex7"), cleaned to its name, or a name, which may be new to the catalogue."""

    def to_python(self, value: t.Any) -> str:
        text = super().to_python(value) or ""
        matched = EXERCISE_ID.fullmatch(text)
        if matched is None:
            return text
        found = Exercise.objects.filter(pk=int(matched[1])).values_list("name", flat=True).first()
        if found is None:
            raise ValidationError(f"There is no exercise {text}: see training_exercises.")
        return found


class PlanArguments(ToolArguments, forms.Form):
    program = _program(required=False, help_text="Only this program, e.g. prog3.")
    workout = _workout(required=False, help_text="Only this workout, e.g. wo12.")


class CatalogueArguments(ToolArguments, forms.Form):
    query = forms.CharField(required=False, help_text="Only names containing this text (case ignored).")
    muscle = forms.ChoiceField(choices=Muscle.choices, required=False, help_text="Only exercises working this muscle.")
    include_archived = forms.BooleanField(required=False, help_text="Add archived ones, with an archived column.")


class AddProgramArguments(ToolArguments, ProgramForm):
    activate = forms.BooleanField(required=False, help_text="Run this program from now on (default false).")

    class Meta(ProgramForm.Meta):
        help_texts = {"name": 'E.g. "Upper/Lower".'}


class UpdateProgramArguments(ToolArguments, ProgramForm):
    partial = ("name",)
    one_of = ("name", "activate")
    program = _program()
    activate = forms.BooleanField(
        required=False, help_text="true: run this program from now on (the active one stops; there's no 'none')."
    )

    class Meta(ProgramForm.Meta):
        help_texts = {"name": "New name."}


class ProgramArguments(ToolArguments, forms.Form):
    program = _program()


class AddWorkoutArguments(ToolArguments, WorkoutForm):
    program = _program()

    class Meta(WorkoutForm.Meta):
        help_texts = {"name": 'E.g. "Upper A".', "note": "Optional note shown with the workout."}


class UpdateWorkoutArguments(ToolArguments, WorkoutForm):
    partial = ("name", "note")
    one_of = ("name", "note", "position")
    workout = _workout()
    position = _position()

    class Meta(WorkoutForm.Meta):
        help_texts = {"name": "New name.", "note": "New note; empty text clears it."}


class WorkoutArguments(ToolArguments, forms.Form):
    workout = _workout()


class AddPlannedArguments(ToolArguments, AddExerciseForm):
    defaults: t.ClassVar[dict[str, t.Any]] = {"kind": Exercise.Kind.WEIGHTED.value}
    # the page names the exercise "name"; here it is "exercise", an id or a name. Django drops an inherited field
    # set to None, which the stubs can't express
    name = None  # type: ignore[assignment]
    workout = _workout()
    exercise = ExerciseRefField(
        max_length=t.cast(forms.CharField, AddExerciseForm.base_fields["name"]).max_length,
        help_text='A catalogue id like "ex7", or a name like "Back squat".',
    )
    sets = _sets()
    position = _position()


class UpdatePlannedArguments(ToolArguments, forms.Form):
    one_of = ("sets", "position")
    planned = _planned_exercise()
    sets = _sets()
    position = _position()


class PlannedArguments(ToolArguments, forms.Form):
    planned = _planned_exercise()


class AddExerciseArguments(ToolArguments, ExerciseForm):
    defaults: t.ClassVar[dict[str, t.Any]] = {"kind": Exercise.Kind.WEIGHTED.value}
    primary = forms.MultipleChoiceField(choices=Muscle.choices, required=False, help_text="Left out: suggested.")
    secondary = forms.MultipleChoiceField(choices=Muscle.choices, required=False, help_text="Left out: suggested.")

    class Meta(ExerciseForm.Meta):
        help_texts = {"name": 'E.g. "Romanian deadlift".'}
