"""Training's MCP tools: read your plan and the exercise catalogue, and build your programs and workouts as the plan
pages do.

Everything a tool reads or changes is the caller's own (`.objects.of(user)`): another person's program, workout or
planned exercise is never found, so it can't be read, changed or deleted. The catalogue is shared, so the tools only
add to it (with `training.add_exercise`); none renames, re-muscles, archives or deletes an exercise, and an archived
one comes back only for an account that may change exercises (`training.access`).
Each tool's arguments are a form (`forms.py`), mostly a plan page's own, which checks a call and gives the input
schema. Descriptions are read cold by the assistant in every session, so they state ids, units and values exactly.
"""

import typing as t
from collections.abc import Callable, Sequence

from django.contrib.auth.models import User
from django.db.models import Count, Prefetch, Q

from webapp.mcp_server.forms import ToolArguments, bind, schema
from webapp.mcp_server.registry import Args, Tool, ToolError
from webapp.mcp_server.text import tsv

from ..access import ADD_EXERCISE
from ..models import Exercise, ExerciseMuscle, Muscle, PlannedExercise, PlannedSet, Program, SetType, Workout
from ..services import muscles, planning, rotation
from ..services.common import TrainingError
from ..services.planning import SetRow
from . import forms as arguments

READ_SCOPE = "training:read"
WRITE_SCOPE = "training:write"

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


def _catalogue_text(user: User, query: str, muscle: str | None, archived: bool) -> str:
    query = query.casefold()
    exercises = Exercise.objects.order_by("name").annotate(
        mine=Count("planned__workout", filter=Q(planned__workout__program__user=user), distinct=True)
    )
    if not archived:
        exercises = exercises.filter(archived=False)
    roles: dict[int, dict[str, list[str]]] = {}
    for exercise_id, name, role in ExerciseMuscle.objects.values_list("exercise_id", "muscle", "role"):
        roles.setdefault(exercise_id, {}).setdefault(role, []).append(name)
    rows = []
    for pk, name, kind, load, is_archived, mine in exercises.values_list(
        "pk", "name", "kind", "load", "archived", "mine"
    ):
        worked = roles.get(pk, {})
        primary, secondary = worked.get(ExerciseMuscle.Role.PRIMARY, []), worked.get(ExerciseMuscle.Role.SECONDARY, [])
        if query and query not in name.casefold():
            continue
        if muscle and muscle not in primary + secondary:
            continue
        row: list[object] = [f"ex{pk}", name, kind, load or "-", ", ".join(primary), ", ".join(secondary), mine]
        rows.append([*row, "yes" if is_archived else "-"] if archived else row)
    header = ["id", "name", "kind", "load", "primary", "secondary", "in_my_workouts"] + (
        ["archived"] if archived else []
    )
    return tsv(header, rows) + f"\n{len(rows)} exercises"


# --- handlers -------------------------------------------------------------------

Data = dict[str, t.Any]  # a call's cleaned arguments: what the call left out is None
Handler = Callable[[Data, User], str]


def _set_rows(rows: list[Data] | None) -> list[SetRow] | None:
    return None if rows is None else [SetRow(row["type"], row["reps_min"], row["reps_max"]) for row in rows]


def plan(data: Data, user: User) -> str:
    program, workout = data["program"], data["workout"]
    return _plan_text(user, program=program and program.pk, workout=workout and workout.pk)


def exercises(data: Data, user: User) -> str:
    return _catalogue_text(user, data["query"] or "", data["muscle"] or None, bool(data["include_archived"]))


def add_program(data: Data, user: User) -> str:
    program = planning.create_program(user, data["name"], activate=bool(data["activate"]))
    state = "active" if program.active else "not active"
    return f"Added prog{program.pk} {program.name} ({state}). Add workouts with training_add_workout."


def update_program(data: Data, user: User) -> str:
    program = data["program"]
    planning.edit_program(program, data["name"], activate=bool(data["activate"]))
    return _plan_text(user, program=program.pk)


def delete_program(data: Data, user: User) -> str:
    program = data["program"]
    count = program.workouts.count()
    planning.delete_program(program)
    return f"Deleted prog{program.pk} {program.name} and its {count} workouts. Logged sessions are kept."


def add_workout(data: Data, user: User) -> str:
    planning.add_workout(data["program"], data["name"], data["note"] or "")
    return _plan_text(user, program=data["program"].pk)


def update_workout(data: Data, user: User) -> str:
    workout = data["workout"]
    planning.edit_workout(workout, data["name"], data["note"], data["position"])
    return _plan_text(user, program=workout.program_id)


def delete_workout(data: Data, user: User) -> str:
    workout = data["workout"]
    planning.delete_workout(workout)
    return f"Deleted wo{workout.pk} {workout.name}. Logged sessions are kept.\n" + _plan_text(
        user, program=workout.program_id
    )


def _load(exercise: Exercise) -> str:
    return f", load {exercise.load}" if exercise.load else ""


def add_planned_exercise(data: Data, user: User) -> str:
    workout, name = data["workout"], data["exercise"]
    created = planning.exercise_named(name) is None
    planned = planning.plan_exercise(
        user, workout, name, data["kind"], _set_rows(data["sets"]), data["position"], data["load"] or ""
    )
    exercise = planned.exercise
    added = (
        f"Added ex{exercise.pk} {exercise.name} to the catalogue (kind {exercise.kind}{_load(exercise)}).\n"
        if created
        else ""
    )
    return added + _plan_text(user, workout=workout.pk)


def update_planned_exercise(data: Data, user: User) -> str:
    planned = data["planned"]
    planning.edit_planned_exercise(planned, _set_rows(data["sets"]), data["position"])
    return _plan_text(user, workout=planned.workout_id)


def remove_planned_exercise(data: Data, user: User) -> str:
    planned = data["planned"]
    planning.remove_planned_exercise(planned)
    return f"Removed pe{planned.pk} {planned.exercise.name}.\n" + _plan_text(user, workout=planned.workout_id)


def add_exercise(data: Data, user: User) -> str:
    exercise = planning.add_exercise(data["name"], data["kind"], data["primary"], data["secondary"], data["load"] or "")
    worked = muscles.describe(dict(exercise.muscles.values_list("muscle", "role"))) or "no muscles yet"
    return f"Added ex{exercise.pk} {exercise.name} ({exercise.kind}{_load(exercise)}): {worked}."


# --- the tools -----------------------------------------------------------------

_PLAN_COLUMNS = (
    "Columns: program (prog<n> name, '(active)' for the one the user runs), workout (wo<n>, its place in the "
    "rotation, name), planned (pe<n>, its place in the workout), exercise (ex<n> name), sets (runs of alike sets, "
    "'1x10 warm-up, 3x8-12' = one warm-up of 10 reps then three working sets of 8 to 12), workout_note (on a "
    "workout's first row)."
)


def _tool(
    name: str,
    description: str,
    form: type[ToolArguments],
    handler: Handler,
    *,
    write: bool = False,
    destructive: bool = False,
    permission: str | None = None,
) -> Tool:
    def call(args: Args, user: t.Any) -> str:
        if not isinstance(user, User):
            raise ToolError("Only a signed-in person has a training plan.")
        try:
            return handler(bind(form, args, user), user)
        except TrainingError as error:  # a refusal of the rules, said to the assistant
            raise ToolError(str(error)) from None

    return Tool(
        name=name,
        description=description,
        input_schema=schema(form),
        handler=call,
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
        arguments.PlanArguments,
        plan,
    ),
    _tool(
        "training_exercises",
        "The shared exercise catalogue, one row per exercise: id (ex<n>), name, kind (weighted: a set has a weight; "
        "bodyweight: it needs none), load (what a set's kg mean: total, per_hand, added to the body's weight, or "
        "assistance, where less is harder; '-' when nobody said), primary and secondary muscles (a working set counts 1 for a primary "
        "muscle, 0.5 for a secondary one), in_my_workouts (how many of the user's workouts plan it). Archived "
        "exercises are left out unless include_archived. Muscles are: " + ", ".join(MUSCLES) + ".",
        arguments.CatalogueArguments,
        exercises,
    ),
    _tool(
        "training_add_program",
        "Add a program (a rotation of workouts) to the user's plan. The user's first program is active; with "
        "activate=true this one becomes the active one instead. Returns its id (prog<n>).",
        arguments.AddProgramArguments,
        add_program,
        write=True,
    ),
    _tool(
        "training_update_program",
        "Rename one of the user's programs, or make it the active one (the one whose workouts are suggested next; "
        "the previously active program stops). Returns the program's plan rows.",
        arguments.UpdateProgramArguments,
        update_program,
        write=True,
    ),
    _tool(
        "training_delete_program",
        "Delete one of the user's programs with all its workouts and their planned exercises; it can't be undone. "
        "Sessions already logged from it are kept. Only when the user asked for it.",
        arguments.ProgramArguments,
        delete_program,
        write=True,
        destructive=True,
    ),
    _tool(
        "training_add_workout",
        "Add a workout at the end of a program's rotation, with no exercises yet (add them with "
        "training_add_planned_exercise). Returns the program's plan rows, with the new workout's id (wo<n>).",
        arguments.AddWorkoutArguments,
        add_workout,
        write=True,
    ),
    _tool(
        "training_update_workout",
        "Rename a workout of the user's, change its note (empty text clears it) or move it to another place in its "
        "program's rotation; what is left out stays. Returns the program's plan rows.",
        arguments.UpdateWorkoutArguments,
        update_workout,
        write=True,
    ),
    _tool(
        "training_delete_workout",
        "Delete a workout of the user's with its planned exercises; it can't be undone. Sessions already logged "
        "from it are kept. Only when the user asked for it. Returns the program's plan rows.",
        arguments.WorkoutArguments,
        delete_workout,
        write=True,
        destructive=True,
    ),
    _tool(
        "training_add_planned_exercise",
        "Add an exercise to a workout of the user's, at the end (or at position). exercise is a catalogue id "
        "(ex<n>) or a name: a name matching the catalogue (case ignored) uses that exercise, a new name adds it to "
        "the catalogue, of the given load or kind, with the muscles its name suggests (accounts allowed to add exercises "
        "only; otherwise use training_exercises and pick one). Without sets it starts with 3 working sets of 8-12 "
        "reps. Returns the workout's plan rows, with the planned exercise's id (pe<n>).",
        arguments.AddPlannedArguments,
        add_planned_exercise,
        write=True,
    ),
    _tool(
        "training_update_planned_exercise",
        "Replace the planned sets of a planned exercise of the user's, or move it to another place in its workout. "
        "Returns the workout's plan rows.",
        arguments.UpdatePlannedArguments,
        update_planned_exercise,
        write=True,
    ),
    _tool(
        "training_remove_planned_exercise",
        "Take a planned exercise out of the user's workout (the exercise stays in the catalogue, logged sessions "
        "keep their copy). Returns the workout's plan rows.",
        arguments.PlannedArguments,
        remove_planned_exercise,
        write=True,
        destructive=True,
    ),
    _tool(
        "training_add_exercise",
        "Add a new exercise to the shared catalogue (refused when the name, case ignored, is already there). Without "
        "primary/secondary its muscles are suggested from the name; a muscle is primary or secondary, not both. An "
        "exercise can't be changed or deleted here once added.",
        arguments.AddExerciseArguments,
        add_exercise,
        write=True,
        permission=ADD_EXERCISE,
    ),
]
