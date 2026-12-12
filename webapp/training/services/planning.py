"""Building the plan: programs, their workouts, planned exercises and their sets, and the exercise catalogue.
Nothing here touches a session: a session holds its own copy of what it was started from."""

from collections.abc import Sequence
from dataclasses import dataclass

from django.db import transaction

from ..models import Exercise, PlannedExercise, PlannedSet, Program, SetType, Workout
from .sessions import TrainingError

DEFAULT_SETS = 3
DEFAULT_REPS = (8, 12)


@dataclass(frozen=True)
class SetRow:
    """One planned set as the editor sends it."""

    type: str
    reps_min: int
    reps_max: int


def renumber[T: (Workout, PlannedExercise)](rows: Sequence[T]) -> None:
    """Give `rows` (all the children of one parent, in their new order) the places 1..n. Two passes, so no two
    rows ever share a place on the way (each parent's places are unique)."""
    if not rows:
        return
    model = type(rows[0])
    offset = max(row.position for row in rows) + len(rows) + 1
    for number, row in enumerate(rows):
        model.objects.filter(pk=row.pk).update(position=offset + number)
    for number, row in enumerate(rows, start=1):
        model.objects.filter(pk=row.pk).update(position=number)
        row.position = number


def _move[T: (Workout, PlannedExercise)](rows: list[T], row: T, direction: int) -> None:
    index = next(i for i, other in enumerate(rows) if other.pk == row.pk)
    target = index + direction
    if not 0 <= target < len(rows):
        raise TrainingError("It is already first." if direction < 0 else "It is already last.")
    rows.insert(target, rows.pop(index))
    renumber(rows)


# ---- programs ----


def create_program(name: str) -> Program:
    """A new program; the first one you make is the active one."""
    return Program.objects.create(name=name, active=not Program.objects.filter(active=True).exists())


def activate_program(program: Program) -> None:
    """Run `program` from now on: today's workout comes from it."""
    with transaction.atomic():
        Program.objects.filter(active=True).exclude(pk=program.pk).update(active=False)
        program.active = True
        program.save(update_fields=["active"])


# ---- workouts ----


def add_workout(program: Program, name: str) -> Workout:
    """A workout at the end of the rotation."""
    last = program.workouts.order_by("-position").values_list("position", flat=True).first() or 0
    return Workout.objects.create(program=program, position=last + 1, name=name)


def move_workout(workout: Workout, direction: int) -> None:
    """One place earlier (-1) or later (+1) in the rotation."""
    with transaction.atomic():
        _move(list(workout.program.workouts.all()), workout, direction)


def delete_workout(workout: Workout) -> None:
    """Delete it and close the gap. Its sessions stay as they were, without the link."""
    program = workout.program
    with transaction.atomic():
        workout.delete()
        renumber(list(program.workouts.all()))


# ---- planned exercises ----


def find_or_create_exercise(name: str, kind: str) -> Exercise:
    """The catalogue exercise called `name` (case doesn't matter; an archived one comes back), or a new one."""
    name = " ".join(name.split())
    if not name:
        raise TrainingError("An exercise needs a name.")
    wanted = name.casefold()
    found = next((e for e in Exercise.objects.all() if e.name.casefold() == wanted), None)
    if found is None:
        return Exercise.objects.create(name=name, kind=kind)
    if found.archived:
        found.archived = False
        found.save(update_fields=["archived"])
    return found


def add_planned_exercise(workout: Workout, exercise: Exercise) -> PlannedExercise:
    """`exercise` at the end of `workout`, with three working sets of 8-12 to start from."""
    with transaction.atomic():
        last = workout.exercises.order_by("-position").values_list("position", flat=True).first() or 0
        planned = PlannedExercise.objects.create(workout=workout, position=last + 1, exercise=exercise)
        PlannedSet.objects.bulk_create(
            PlannedSet(
                planned_exercise=planned,
                position=place,
                type=SetType.WORKING,
                reps_min=DEFAULT_REPS[0],
                reps_max=DEFAULT_REPS[1],
            )
            for place in range(1, DEFAULT_SETS + 1)
        )
    return planned


def save_planned_sets(planned: PlannedExercise, rows: Sequence[SetRow], note: str) -> None:
    """Replace the planned sets with `rows`, in that order, and set the cue."""
    if not rows:
        raise TrainingError("Keep at least one set, or remove the exercise.")
    with transaction.atomic():
        planned.note = note.strip()
        planned.save(update_fields=["note"])
        planned.sets.all().delete()
        PlannedSet.objects.bulk_create(
            PlannedSet(
                planned_exercise=planned, position=place, type=row.type, reps_min=row.reps_min, reps_max=row.reps_max
            )
            for place, row in enumerate(rows, start=1)
        )


def move_planned_exercise(planned: PlannedExercise, direction: int) -> None:
    """One place earlier (-1) or later (+1) in its workout."""
    with transaction.atomic():
        _move(list(planned.workout.exercises.all()), planned, direction)


def remove_planned_exercise(planned: PlannedExercise) -> None:
    """Take it out of the workout and close the gap. Sessions keep their copy."""
    workout = planned.workout
    with transaction.atomic():
        planned.delete()
        renumber(list(workout.exercises.all()))


# ---- the catalogue ----


def delete_exercise(exercise: Exercise) -> None:
    """Delete an exercise nothing uses; one in a workout or a session is archived instead."""
    if exercise.planned.exists() or exercise.session_exercises.exists():
        raise TrainingError(f"{exercise.name} is used in a workout or a session: archive it instead.")
    exercise.delete()
