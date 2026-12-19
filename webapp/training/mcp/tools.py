"""Training's MCP tools: read your plan and the exercise catalogue, and build your programs and workouts as the plan
pages do.

Everything a tool reads or changes is the caller's own (`.objects.of(user)`): another person's program, workout or
planned exercise is never found, so it can't be read, changed or deleted. The catalogue is shared, so the tools only
add to it (with `training.add_exercise`); none renames, re-muscles, archives or deletes an exercise, and an archived
one comes back only for an account that may change exercises (`training.access`).
Descriptions are read cold by the assistant in every session, so they state ids, units and values exactly.
"""

import typing as t
from collections.abc import Callable, Sequence

from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Count, Prefetch, Q

from webapp.mcp_server.registry import Args, Tool, ToolError
from webapp.mcp_server.text import tsv

from ..access import ADD_EXERCISE, CHANGE_EXERCISE
from ..forms import MAX_REPS
from ..models import Exercise, ExerciseMuscle, Muscle, PlannedExercise, PlannedSet, Program, SetType, Workout
from ..services import muscles, planning, rotation
from ..services.common import TrainingError
from ..services.planning import SetRow

READ_SCOPE = "training:read"
WRITE_SCOPE = "training:write"

MAX_NAME = 100  # the models' name length
MAX_SETS = 30  # planned sets of one exercise
MAX_SET_COUNT = 10  # `count` of one row of "sets"
KINDS = [kind.value for kind in Exercise.Kind]
SET_TYPES = [kind.value for kind in SetType]
MUSCLES = list(Muscle.values)

INSTRUCTIONS = (
    "Training: the user's weightlifting plan and the exercise catalogue. A program (prog<n>) is a rotation of "
    "workouts (wo<n>, done in order, then again from the first); one program is active, and it suggests the next "
    "workout. A workout is an ordered list of planned exercises (pe<n>), each a catalogue exercise (ex<n>) with its "
    "planned sets: warm-up or working, a reps range, never a weight (the weight comes from what was lifted last "
    "time, in the gym).\n"
    "Plans are each person's own: the tools only ever see and change the signed-in person's. The catalogue is "
    "shared by everyone: the tools can add an exercise to it (accounts allowed to) but never rename, archive or "
    "delete one; an archived exercise can't be planned unless the account may change the catalogue.\n"
    "Read with training_plan and training_exercises. Changes are saved at once and can't be undone here: before "
    "deleting a program or workout, or removing a planned exercise, make sure the user asked for it. Sessions "
    "(what was lifted) are logged in the app, not here."
)


# --- arguments ---------------------------------------------------------------


def _lifter(user: object) -> User:
    if not isinstance(user, User):
        raise ToolError("Only a signed-in person has a training plan.")
    return user


def _text(args: Args, key: str, *, required: bool = False, limit: int | None = None) -> str | None:
    """The text at `key`, stripped; None when it is missing (empty text is refused where `required`)."""
    value = args.get(key)
    if value is None:
        if required:
            raise ToolError(f'"{key}" is required.')
        return None
    if not isinstance(value, str):
        raise ToolError(f'"{key}" must be text.')
    text = " ".join(value.split()) if limit else value.strip()
    if required and not text:
        raise ToolError(f'"{key}" can\'t be empty.')
    if limit and len(text) > limit:
        raise ToolError(f'"{key}" is at most {limit} characters.')
    return text


def _name(args: Args, key: str = "name", *, required: bool = True) -> str | None:
    return _text(args, key, required=required, limit=MAX_NAME)


def _int(value: object, key: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolError(f'"{key}" must be a whole number.')
    if not low <= value <= high:
        raise ToolError(f'"{key}" must be from {low} to {high}.')
    return value


def _choice(args: Args, key: str, choices: Sequence[str], default: str) -> str:
    value = args.get(key, default)
    if value not in choices:
        raise ToolError(f'"{key}" must be one of: {", ".join(choices)}.')
    return t.cast(str, value)


def _pk(value: object, prefix: str) -> int:
    """`wo12` (or the bare number 12) as a primary key."""
    text = str(value).strip().lower() if isinstance(value, (str, int)) and not isinstance(value, bool) else ""
    number = text.removeprefix(prefix)
    if not number.isdigit():
        raise ToolError(f'Expected an id like "{prefix}12", not "{value}".')
    return int(number)


def _program(args: Args, user: User, key: str = "program") -> Program:
    pk = _pk(args.get(key), "prog")
    found = Program.objects.of(user).filter(pk=pk).first()
    if found is None:
        raise ToolError(f"You have no program prog{pk}: see training_plan.")
    return found


def _workout(args: Args, user: User, key: str = "workout") -> Workout:
    pk = _pk(args.get(key), "wo")
    found = Workout.objects.of(user).select_related("program").filter(pk=pk).first()
    if found is None:
        raise ToolError(f"You have no workout wo{pk}: see training_plan.")
    return found


def _planned(args: Args, user: User, key: str = "planned") -> PlannedExercise:
    pk = _pk(args.get(key), "pe")
    found = PlannedExercise.objects.of(user).select_related("workout", "exercise").filter(pk=pk).first()
    if found is None:
        raise ToolError(f"You have no planned exercise pe{pk}: see training_plan.")
    return found


def _sets(args: Args, key: str = "sets") -> list[SetRow] | None:
    """The planned sets at `key` (rows of type, reps_min, reps_max and count), in order; None when not given."""
    value = args.get(key)
    if value is None:
        return None
    if not isinstance(value, list) or not value or not all(isinstance(row, dict) for row in value):
        raise ToolError(f'"{key}" must be a list of objects like {{"type": "working", "reps_min": 8, "reps_max": 12}}.')
    rows: list[SetRow] = []
    for number, row in enumerate(value, start=1):
        where = f"{key}[{number}]"
        kind = row.get("type", SetType.WORKING.value)
        if kind not in SET_TYPES:
            raise ToolError(f'"{where}.type" must be one of: {", ".join(SET_TYPES)}.')
        low = _int(row.get("reps_min"), f"{where}.reps_min", 1, MAX_REPS)
        high = _int(row.get("reps_max", low), f"{where}.reps_max", low, MAX_REPS)
        count = _int(row.get("count", 1), f"{where}.count", 1, MAX_SET_COUNT)
        rows += [SetRow(type=kind, reps_min=low, reps_max=high)] * count
    if len(rows) > MAX_SETS:
        raise ToolError(f"An exercise has at most {MAX_SETS} planned sets.")
    return rows


def _position(args: Args, key: str = "position") -> int | None:
    value = args.get(key)
    return None if value is None else _int(value, key, 1, 1000)


def _exercise_name(args: Args) -> str:
    """The exercise a call names: an id (ex12) or a name, which may be new to the catalogue."""
    named = _name(args, "exercise")
    assert named is not None  # required
    if named.lower().startswith("ex") and named[2:].isdigit():
        found = Exercise.objects.filter(pk=int(named[2:])).values_list("name", flat=True).first()
        if found is None:
            raise ToolError(f"There is no exercise {named}: see training_exercises.")
        return found
    return named


# --- formatting -----------------------------------------------------------------


def _reps(low: int, high: int) -> str:
    return str(low) if low == high else f"{low}-{high}"


def _sets_text(sets: Sequence[PlannedSet]) -> str:
    """'1x10 warm-up, 3x8-12': runs of the same set, in order."""
    runs: list[tuple[str, int, int, int]] = []
    for item in sets:
        if runs and runs[-1][:3] == (item.type, item.reps_min, item.reps_max):
            runs[-1] = (*runs[-1][:3], runs[-1][3] + 1)
        else:
            runs.append((item.type, item.reps_min, item.reps_max, 1))
    return ", ".join(
        f"{count}x{_reps(low, high)}" + (" warm-up" if kind == SetType.WARMUP else "")
        for kind, low, high, count in runs
    )


def _plan_text(user: User, *, program: int | None = None, workout: int | None = None) -> str:
    """The plan as rows, one per planned exercise (a workout without any, or a program without workouts, still has
    a row), of all the caller's programs or only one program or one workout."""
    workouts = Workout.objects.order_by("position").prefetch_related(
        Prefetch(
            "exercises",
            PlannedExercise.objects.select_related("exercise")
            .order_by("position")
            .prefetch_related(Prefetch("sets", PlannedSet.objects.order_by("position"))),
        )
    )
    if workout is not None:
        workouts = workouts.filter(pk=workout)
    programs = (
        Program.objects.of(user).order_by("-active", "name", "pk").prefetch_related(Prefetch("workouts", workouts))
    )
    if program is not None:
        programs = programs.filter(pk=program)
    elif workout is not None:
        programs = programs.filter(workouts=workout)
    rows: list[list[object]] = []
    nexts: list[str] = []
    for prog in programs:
        label = f"prog{prog.pk} {prog.name}" + (" (active)" if prog.active else "")
        listed = list(prog.workouts.all())
        if not listed:
            rows.append([label, "-", "-", "-", "-", "-"])
        for item in listed:
            name = f"wo{item.pk} {item.position}. {item.name}"
            planned = list(item.exercises.all())
            if not planned:
                rows.append([label, name, "-", "-", "-", item.note])
            for number, entry in enumerate(planned):
                rows.append(
                    [
                        label,
                        name,
                        f"pe{entry.pk} {entry.position}",
                        f"ex{entry.exercise_id} {entry.exercise.name}",
                        _sets_text(list(entry.sets.all())),
                        item.note if number == 0 else "",
                    ]
                )
        if prog.active and workout is None:
            following = rotation.next_workout(prog)
            if following is not None:
                nexts.append(f"next workout of the active program: wo{following.pk} {following.name}")
    if not rows:
        return "No programs yet: add one with training_add_program."
    table = tsv(["program", "workout", "planned", "exercise", "sets", "workout_note"], rows)
    return "\n".join([table, *nexts])


def _catalogue_text(user: User, args: Args) -> str:
    query = (_text(args, "query") or "").casefold()
    muscle = _choice(args, "muscle", ["", *MUSCLES], "")
    archived = args.get("include_archived", False)
    if not isinstance(archived, bool):
        raise ToolError('"include_archived" must be true or false.')
    exercises = Exercise.objects.order_by("name").annotate(
        mine=Count("planned__workout", filter=Q(planned__workout__program__user=user), distinct=True)
    )
    if not archived:
        exercises = exercises.filter(archived=False)
    roles: dict[int, dict[str, list[str]]] = {}
    for exercise_id, name, role in ExerciseMuscle.objects.values_list("exercise_id", "muscle", "role"):
        roles.setdefault(exercise_id, {}).setdefault(role, []).append(name)
    rows = []
    for pk, name, kind, is_archived, mine in exercises.values_list("pk", "name", "kind", "archived", "mine"):
        worked = roles.get(pk, {})
        primary, secondary = worked.get(ExerciseMuscle.Role.PRIMARY, []), worked.get(ExerciseMuscle.Role.SECONDARY, [])
        if query and query not in name.casefold():
            continue
        if muscle and muscle not in primary + secondary:
            continue
        row: list[object] = [f"ex{pk}", name, kind, ", ".join(primary), ", ".join(secondary), mine]
        rows.append([*row, "yes" if is_archived else "-"] if archived else row)
    header = ["id", "name", "kind", "primary", "secondary", "in_my_workouts"] + (["archived"] if archived else [])
    return tsv(header, rows) + f"\n{len(rows)} exercises"


# --- handlers -------------------------------------------------------------------

Handler = Callable[[Args, User], str]


def _handler(function: Handler) -> Callable[[Args, t.Any], str]:
    """`function` for the caller, with a refusal of the rules (`TrainingError`) said to the assistant."""

    def call(args: Args, user: t.Any) -> str:
        try:
            return function(args, _lifter(user))
        except TrainingError as error:
            raise ToolError(str(error)) from None

    return call


def plan(args: Args, user: User) -> str:
    program = _program(args, user).pk if args.get("program") is not None else None
    workout = _workout(args, user).pk if args.get("workout") is not None else None
    return _plan_text(user, program=program, workout=workout)


def exercises(args: Args, user: User) -> str:
    return _catalogue_text(user, args)


def add_program(args: Args, user: User) -> str:
    name = _name(args)
    activate = args.get("activate", False)
    if not isinstance(activate, bool):
        raise ToolError('"activate" must be true or false.')
    assert name is not None
    with transaction.atomic():
        program = planning.create_program(user, name)
        if activate and not program.active:
            planning.activate_program(program)
    state = "active" if program.active else "not active"
    return f"Added prog{program.pk} {program.name} ({state}). Add workouts with training_add_workout."


def update_program(args: Args, user: User) -> str:
    program = _program(args, user)
    name = _name(args, required=False)
    activate = args.get("activate")
    if activate not in (None, True):
        raise ToolError('"activate" can only be true: to stop running a program, activate another one.')
    if name is None and activate is None:
        raise ToolError('Give "name" or "activate".')
    with transaction.atomic():
        if name is not None:
            program.name = name
            program.save(update_fields=["name"])
        if activate:
            planning.activate_program(program)
    return _plan_text(user, program=program.pk)


def delete_program(args: Args, user: User) -> str:
    program = _program(args, user)
    count = program.workouts.count()
    program.delete()
    return f"Deleted prog{program.pk} {program.name} and its {count} workouts. Logged sessions are kept."


def add_workout(args: Args, user: User) -> str:
    program = _program(args, user)
    name = _name(args)
    note = _text(args, "note") or ""
    assert name is not None
    with transaction.atomic():
        workout = planning.add_workout(program, name)
        if note:
            workout.note = note
            workout.save(update_fields=["note"])
    return _plan_text(user, program=program.pk)


def _place[T: (Workout, PlannedExercise)](
    row: T, position: int, siblings: Callable[[], list[T]], move: Callable[[T, int], None]
) -> None:
    """Move `row` one place at a time until it is at `position` (or last)."""
    target = min(position, len(siblings()))
    while (current := next(i for i, other in enumerate(siblings(), start=1) if other.pk == row.pk)) != target:
        move(row, -1 if target < current else 1)


def update_workout(args: Args, user: User) -> str:
    workout = _workout(args, user)
    name = _name(args, required=False)
    note = _text(args, "note")
    position = _position(args)
    if name is None and note is None and position is None:
        raise ToolError('Give "name", "note" or "position".')
    with transaction.atomic():
        if name is not None:
            workout.name = name
        if note is not None:
            workout.note = note
        workout.save(update_fields=["name", "note"])
        if position is not None:
            _place(workout, position, lambda: list(workout.program.workouts.all()), planning.move_workout)
    return _plan_text(user, program=workout.program_id)


def delete_workout(args: Args, user: User) -> str:
    workout = _workout(args, user)
    planning.delete_workout(workout)
    return f"Deleted wo{workout.pk} {workout.name}. Logged sessions are kept.\n" + _plan_text(
        user, program=workout.program_id
    )


def add_planned_exercise(args: Args, user: User) -> str:
    workout = _workout(args, user)
    name = _exercise_name(args)
    kind = _choice(args, "kind", KINDS, Exercise.Kind.WEIGHTED)
    sets = _sets(args)
    position = _position(args)
    created = not Exercise.objects.filter(name__iexact=name).exists()
    with transaction.atomic():
        exercise = planning.find_or_create_exercise(
            name, kind, may_create=user.has_perm(ADD_EXERCISE), may_restore=user.has_perm(CHANGE_EXERCISE)
        )
        planned = planning.add_planned_exercise(workout, exercise)
        if sets is not None:
            planning.save_planned_sets(planned, sets)
        if position is not None:
            _place(planned, position, lambda: list(workout.exercises.all()), planning.move_planned_exercise)
    added = f"Added ex{exercise.pk} {exercise.name} to the catalogue (kind {exercise.kind}).\n" if created else ""
    return added + _plan_text(user, workout=workout.pk)


def update_planned_exercise(args: Args, user: User) -> str:
    planned = _planned(args, user)
    sets = _sets(args)
    position = _position(args)
    if sets is None and position is None:
        raise ToolError('Give "sets" or "position".')
    with transaction.atomic():
        if sets is not None:
            planning.save_planned_sets(planned, sets)
        if position is not None:
            workout = planned.workout
            _place(planned, position, lambda: list(workout.exercises.all()), planning.move_planned_exercise)
    return _plan_text(user, workout=planned.workout_id)


def remove_planned_exercise(args: Args, user: User) -> str:
    planned = _planned(args, user)
    planning.remove_planned_exercise(planned)
    return f"Removed pe{planned.pk} {planned.exercise.name}.\n" + _plan_text(user, workout=planned.workout_id)


def add_exercise(args: Args, user: User) -> str:
    name = _name(args)
    assert name is not None
    kind = _choice(args, "kind", KINDS, Exercise.Kind.WEIGHTED)
    given = {key: args.get(key) for key in ("primary", "secondary")}
    for key, value in given.items():
        if value is not None and (not isinstance(value, list) or not all(m in MUSCLES for m in value)):
            raise ToolError(f'"{key}" must be a list of: {", ".join(MUSCLES)}.')
    existing = Exercise.objects.filter(name__iexact=name).first()
    if existing is not None:
        raise ToolError(f"The catalogue already has ex{existing.pk} {existing.name}: plan that one.")
    with transaction.atomic():
        exercise = planning.find_or_create_exercise(name, kind)
        if given["primary"] is not None or given["secondary"] is not None:
            muscles.set_muscles(exercise, given["primary"] or [], given["secondary"] or [])
    worked = muscles.describe(dict(exercise.muscles.values_list("muscle", "role"))) or "no muscles yet"
    return f"Added ex{exercise.pk} {exercise.name} ({exercise.kind}): {worked}."


# --- the tools -----------------------------------------------------------------

_SETS_SCHEMA = {
    "type": "array",
    "description": (
        "The planned sets, in order; they replace the exercise's sets. Each row: type (warmup or working, default "
        f"working), reps_min (1-{MAX_REPS}), reps_max (default reps_min: an exact number), count (1-{MAX_SET_COUNT} "
        f"sets alike, default 1). At most {MAX_SETS} sets. "
        'Example: [{"type": "warmup", "reps_min": 10}, {"reps_min": 6, "reps_max": 8, "count": 3}].'
    ),
    "items": {
        "type": "object",
        "properties": {
            "type": {"type": "string", "enum": SET_TYPES},
            "reps_min": {"type": "integer", "minimum": 1, "maximum": MAX_REPS},
            "reps_max": {"type": "integer", "minimum": 1, "maximum": MAX_REPS},
            "count": {"type": "integer", "minimum": 1, "maximum": MAX_SET_COUNT},
        },
        "required": ["reps_min"],
    },
}
_POSITION = {"type": "integer", "minimum": 1, "description": "The place to move it to, 1 is the first."}
_PLAN_COLUMNS = (
    "Columns: program (prog<n> name, '(active)' for the one the user runs), workout (wo<n>, its place in the "
    "rotation, name), planned (pe<n>, its place in the workout), exercise (ex<n> name), sets (runs of alike sets, "
    "'1x10 warm-up, 3x8-12' = one warm-up of 10 reps then three working sets of 8 to 12), workout_note (on a "
    "workout's first row)."
)


def _tool(
    name: str,
    description: str,
    properties: dict[str, t.Any],
    handler: Handler,
    *,
    required: Sequence[str] = (),
    write: bool = False,
    destructive: bool = False,
    permission: str | None = None,
) -> Tool:
    return Tool(
        name=name,
        description=description,
        input_schema={"type": "object", "properties": properties, "required": list(required)},
        handler=_handler(handler),
        scope=WRITE_SCOPE if write else READ_SCOPE,
        permission=permission,
        read_only=not write,
        idempotent=not write or destructive,
        destructive=destructive,
    )


TOOLS = [
    _tool(
        "training_plan",
        "The user's training plan as tab-separated rows, one per planned exercise (a workout without exercises or a "
        "program without workouts has one row with '-'). " + _PLAN_COLUMNS + " A footer names the next workout of "
        "the active program (the one after the latest finished session's). Only the signed-in person's plan.",
        {
            "program": {"type": "string", "description": "Only this program, e.g. prog3."},
            "workout": {"type": "string", "description": "Only this workout, e.g. wo12."},
        },
        plan,
    ),
    _tool(
        "training_exercises",
        "The shared exercise catalogue, one row per exercise: id (ex<n>), name, kind (weighted: a set has a weight; "
        "bodyweight: the weight is added load), primary and secondary muscles (a working set counts 1 for a primary "
        "muscle, 0.5 for a secondary one), in_my_workouts (how many of the user's workouts plan it). Archived "
        "exercises are left out unless include_archived. Muscles are: " + ", ".join(MUSCLES) + ".",
        {
            "query": {"type": "string", "description": "Only names containing this text (case ignored)."},
            "muscle": {"type": "string", "enum": MUSCLES, "description": "Only exercises working this muscle."},
            "include_archived": {"type": "boolean", "description": "Add archived ones, with an archived column."},
        },
        exercises,
    ),
    _tool(
        "training_add_program",
        "Add a program (a rotation of workouts) to the user's plan. The user's first program is active; with "
        "activate=true this one becomes the active one instead. Returns its id (prog<n>).",
        {
            "name": {"type": "string", "description": f"At most {MAX_NAME} characters."},
            "activate": {"type": "boolean", "description": "Run this program from now on (default false)."},
        },
        add_program,
        required=["name"],
        write=True,
    ),
    _tool(
        "training_update_program",
        "Rename one of the user's programs, or make it the active one (the one whose workouts are suggested next; "
        "the previously active program stops). Returns the program's plan rows.",
        {
            "program": {"type": "string", "description": "The program, e.g. prog3."},
            "name": {"type": "string", "description": f"New name, at most {MAX_NAME} characters."},
            "activate": {"type": "boolean", "enum": [True], "description": "true: run this program from now on."},
        },
        update_program,
        required=["program"],
        write=True,
    ),
    _tool(
        "training_delete_program",
        "Delete one of the user's programs with all its workouts and their planned exercises; it can't be undone. "
        "Sessions already logged from it are kept. Only when the user asked for it.",
        {"program": {"type": "string", "description": "The program, e.g. prog3."}},
        delete_program,
        required=["program"],
        write=True,
        destructive=True,
    ),
    _tool(
        "training_add_workout",
        "Add a workout at the end of a program's rotation, with no exercises yet (add them with "
        "training_add_planned_exercise). Returns the program's plan rows, with the new workout's id (wo<n>).",
        {
            "program": {"type": "string", "description": "The program, e.g. prog3."},
            "name": {"type": "string", "description": f'E.g. "Upper A"; at most {MAX_NAME} characters.'},
            "note": {"type": "string", "description": "Optional note shown with the workout."},
        },
        add_workout,
        required=["program", "name"],
        write=True,
    ),
    _tool(
        "training_update_workout",
        "Rename a workout of the user's, change its note (empty text clears it) or move it to another place in its "
        "program's rotation. Returns the program's plan rows.",
        {
            "workout": {"type": "string", "description": "The workout, e.g. wo12."},
            "name": {"type": "string", "description": f"New name, at most {MAX_NAME} characters."},
            "note": {"type": "string", "description": "New note; empty text clears it."},
            "position": _POSITION,
        },
        update_workout,
        required=["workout"],
        write=True,
    ),
    _tool(
        "training_delete_workout",
        "Delete a workout of the user's with its planned exercises; it can't be undone. Sessions already logged "
        "from it are kept. Only when the user asked for it. Returns the program's plan rows.",
        {"workout": {"type": "string", "description": "The workout, e.g. wo12."}},
        delete_workout,
        required=["workout"],
        write=True,
        destructive=True,
    ),
    _tool(
        "training_add_planned_exercise",
        "Add an exercise to a workout of the user's, at the end (or at position). exercise is a catalogue id "
        "(ex<n>) or a name: a name matching the catalogue (case ignored) uses that exercise, a new name adds it to "
        "the catalogue with the muscles its name suggests (accounts allowed to add exercises only; otherwise use "
        "training_exercises and pick one). Without sets it starts with 3 working sets of 8-12 reps. Returns the "
        "workout's plan rows, with the planned exercise's id (pe<n>).",
        {
            "workout": {"type": "string", "description": "The workout, e.g. wo12."},
            "exercise": {"type": "string", "description": 'A catalogue id like "ex7", or a name like "Back squat".'},
            "kind": {
                "type": "string",
                "enum": KINDS,
                "description": "For a new exercise only: weighted (default) or bodyweight.",
            },
            "sets": _SETS_SCHEMA,
            "position": _POSITION,
        },
        add_planned_exercise,
        required=["workout", "exercise"],
        write=True,
    ),
    _tool(
        "training_update_planned_exercise",
        "Replace the planned sets of a planned exercise of the user's, or move it to another place in its workout. "
        "Returns the workout's plan rows.",
        {
            "planned": {"type": "string", "description": "The planned exercise, e.g. pe40."},
            "sets": _SETS_SCHEMA,
            "position": _POSITION,
        },
        update_planned_exercise,
        required=["planned"],
        write=True,
    ),
    _tool(
        "training_remove_planned_exercise",
        "Take a planned exercise out of the user's workout (the exercise stays in the catalogue, logged sessions "
        "keep their copy). Returns the workout's plan rows.",
        {"planned": {"type": "string", "description": "The planned exercise, e.g. pe40."}},
        remove_planned_exercise,
        required=["planned"],
        write=True,
        destructive=True,
    ),
    _tool(
        "training_add_exercise",
        "Add a new exercise to the shared catalogue (refused when the name, case ignored, is already there). Without "
        "primary/secondary its muscles are suggested from the name. Muscles are: " + ", ".join(MUSCLES) + "; a "
        "muscle is primary or secondary, not both. An exercise can't be changed or deleted here once added.",
        {
            "name": {"type": "string", "description": f'E.g. "Romanian deadlift"; at most {MAX_NAME} characters.'},
            "kind": {"type": "string", "enum": KINDS, "description": "weighted (default) or bodyweight."},
            "primary": {"type": "array", "items": {"type": "string", "enum": MUSCLES}},
            "secondary": {"type": "array", "items": {"type": "string", "enum": MUSCLES}},
        },
        add_exercise,
        required=["name"],
        write=True,
        permission=ADD_EXERCISE,
    ),
]
