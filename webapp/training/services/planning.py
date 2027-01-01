"""Building the plan: programs, their workouts, planned exercises and their sets, and the exercise catalogue.
Nothing here touches a session: a session holds its own copy of what it was started from."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass

from django.contrib.auth.models import User
from django.db import transaction

from ..access import ADD_EXERCISE, CHANGE_EXERCISE
from ..models import Exercise, PlannedExercise, PlannedSet, Program, SessionSet, SetType, Workout, loading
from . import muscles
from .common import TrainingError, renumber

DEFAULT_SETS = 3
DEFAULT_REPS = (8, 12)


@dataclass(frozen=True)
class SetRow:
    """One planned set as the editor sends it."""

    type: str
    reps_min: int
    reps_max: int


def _move[T: (Workout, PlannedExercise)](rows: list[T], row: T, direction: int) -> None:
    index = next(i for i, other in enumerate(rows) if other.pk == row.pk)
    target = index + direction
    if not 0 <= target < len(rows):
        raise TrainingError("It is already first." if direction < 0 else "It is already last.")
    rows.insert(target, rows.pop(index))
    renumber(rows)


def _place[T: (Workout, PlannedExercise)](rows: list[T], row: T, position: int) -> None:
    """Put `row` at `position` (1 is the first; past the end is last) and close the gap."""
    if position < 1:
        raise TrainingError("Places start at 1.")
    index = next(i for i, other in enumerate(rows) if other.pk == row.pk)
    rows.insert(min(position, len(rows)) - 1, rows.pop(index))
    renumber(rows)


# ---- programs ----


def create_program(user: User, name: str, *, activate: bool = False) -> Program:
    """A new program of `user`'s; the first one they make is their active one, and so is this one if `activate`."""
    with transaction.atomic():
        active = not Program.objects.of(user).filter(active=True).exists()
        program = Program.objects.create(user=user, name=name, active=active)
        if activate and not active:
            activate_program(program)
    return program


def edit_program(program: Program, name: str | None = None, *, activate: bool = False) -> None:
    """Rename it (a name checked by `ProgramForm`) and/or run it from now on (`activate_program`)."""
    with transaction.atomic():
        if name is not None:
            program.name = name
            program.save(update_fields=["name"])
        if activate:
            activate_program(program)


def delete_program(program: Program) -> None:
    """Delete it with its workouts and their planned exercises. Its sessions stay as they were, without the link."""
    program.delete()


def activate_program(program: Program) -> None:
    """Run `program` from now on: its owner's workout of the day comes from it (other people's are untouched)."""
    with transaction.atomic():
        Program.objects.filter(user_id=program.user_id, active=True).exclude(pk=program.pk).update(active=False)
        program.active = True
        program.save(update_fields=["active"])


# ---- workouts ----


def add_workout(program: Program, name: str, note: str = "") -> Workout:
    """A workout at the end of the rotation."""
    with transaction.atomic():
        last = program.workouts.order_by("-position").values_list("position", flat=True).first() or 0
        return Workout.objects.create(program=program, position=last + 1, name=name, note=note)


def move_workout(workout: Workout, direction: int) -> None:
    """One place earlier (-1) or later (+1) in the rotation."""
    with transaction.atomic():
        _move(list(workout.program.workouts.all()), workout, direction)


def edit_workout(
    workout: Workout, name: str | None = None, note: str | None = None, position: int | None = None
) -> None:
    """Change its name and note (checked by `WorkoutForm`) and/or put it at `position` in the rotation."""
    with transaction.atomic():
        fields = [field for field, value in (("name", name), ("note", note)) if value is not None]
        if name is not None:
            workout.name = name
        if note is not None:
            workout.note = note
        if fields:
            workout.save(update_fields=fields)
        if position is not None:
            _place(list(workout.program.workouts.all()), workout, position)


def delete_workout(workout: Workout) -> None:
    """Delete it and close the gap. Its sessions stay as they were, without the link."""
    program = workout.program
    with transaction.atomic():
        workout.delete()
        renumber(list(program.workouts.all()))


# ---- planned exercises ----


def _clean(name: str) -> str:
    name = " ".join(name.split())
    if not name:
        raise TrainingError("An exercise needs a name.")
    return name


def exercise_named(name: str) -> Exercise | None:
    """The catalogue exercise called `name`, archived or not: case and spacing don't matter."""
    wanted = _clean(name).casefold()
    return next((e for e in Exercise.objects.all() if e.name.casefold() == wanted), None)


def find_or_create_exercise(
    name: str, kind: str, load: str = "", *, may_create: bool = True, may_restore: bool = True
) -> Exercise:
    """The catalogue exercise called `name` (case doesn't matter), or a new one with the muscles its name suggests,
    when `may_create` (someone who may add exercises, `training.access`). An archived one comes back, for everyone,
    when `may_restore` (someone who may change exercises); else it is refused."""
    found = exercise_named(name)
    if found is None:
        if not may_create:
            raise TrainingError(f"There is no exercise called {_clean(name)} yet, and this account may not add one.")
        return add_exercise(name, kind, load=load)
    if found.archived:
        if not may_restore:
            raise TrainingError(f"{found.name} is archived, and this account may not bring it back.")
        found.archived = False
        found.save(update_fields=["archived"])
    return found


def exercise_for(user: User, name: str, kind: str, load: str = "") -> Exercise:
    """The exercise `user` names when planning or training: added to the catalogue if they may add exercises,
    brought back from the archive if they may change exercises (`training.access`), else refused."""
    return find_or_create_exercise(
        name, kind, load, may_create=user.has_perm(ADD_EXERCISE), may_restore=user.has_perm(CHANGE_EXERCISE)
    )


def plan_exercise(
    user: User,
    workout: Workout,
    name: str,
    kind: str,
    sets: Sequence[SetRow] | None = None,
    position: int | None = None,
    load: str = "",
) -> PlannedExercise:
    """The exercise `user` names (`exercise_for`) added to `workout` (`add_planned_exercise`), with `sets` in place
    of the default ones and at `position` when given; nothing is saved if any of it is refused."""
    with transaction.atomic():
        planned = add_planned_exercise(workout, exercise_for(user, name, kind, load))
        edit_planned_exercise(planned, sets, position)
    return planned


def edit_planned_exercise(
    planned: PlannedExercise, sets: Sequence[SetRow] | None = None, position: int | None = None
) -> None:
    """Replace its sets (`save_planned_sets`) and/or put it at `position` in its workout."""
    with transaction.atomic():
        if sets is not None:
            save_planned_sets(planned, sets)
        if position is not None:
            _place(list(planned.workout.exercises.all()), planned, position)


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


def save_planned_sets(planned: PlannedExercise, rows: Sequence[SetRow]) -> None:
    """Replace the planned sets with `rows`, in that order."""
    if not rows:
        raise TrainingError("Keep at least one set, or remove the exercise.")
    with transaction.atomic():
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


def add_exercise(
    name: str,
    kind: str,
    primary: Collection[str] | None = None,
    secondary: Collection[str] | None = None,
    load: str = "",
) -> Exercise:
    """A new catalogue exercise (a `load` decides its kind: `models.loading`), refused when one of that name (case doesn't matter) is there already. It works
    `primary` and `secondary` when either is given, else the muscles its name suggests."""
    existing = exercise_named(name)
    if existing is not None:
        raise TrainingError(f"The catalogue already has {existing.name}{', archived' if existing.archived else ''}.")
    kind, load = loading(kind, load)
    with transaction.atomic():
        exercise = Exercise.objects.create(name=_clean(name), kind=kind, load=load)
        if primary is None and secondary is None:
            muscles.apply_suggestion(exercise)
        else:
            muscles.set_muscles(exercise, primary or [], secondary or [])
    return exercise


def check_kind_change(exercise: Exercise, kind: str) -> None:
    """Refuse another kind for an exercise someone has lifted: what their numbers mean depends on it. Call it in the
    transaction that saves the change."""
    saved = Exercise.objects.values_list("kind", flat=True).get(pk=exercise.pk)
    if kind != saved and SessionSet.objects.filter(session_exercise__exercise=exercise, done_at__isnull=False).exists():
        raise TrainingError(
            f"{exercise.name} has sets logged (perhaps someone else's), so its kind stays. "
            "Add the other movement as a new exercise."
        )


def delete_exercise(exercise: Exercise) -> None:
    """Delete an exercise nobody uses; one in anyone's workout or session is archived instead (the catalogue is
    shared)."""
    if exercise.planned.exists() or exercise.session_exercises.exists() or exercise.planned_in_sessions.exists():
        raise TrainingError(
            f"{exercise.name} is used in a workout or a session (perhaps someone else's): archive it instead."
        )
    exercise.delete()
