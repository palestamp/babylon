"""The plan's pages. Programs and the catalogue change rarely: plain posts and a reload. The workout editor is
long and edited card by card, and a card being edited keeps its unsaved rows: actions answer HTMX with no more than
the card they are about, and say the cards' order (`PLAN_ORDER`) for the page to arrange what it has."""

from typing import Any

from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Prefetch, Q
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods
from django_htmx.http import HttpResponseClientRedirect, reswap, retarget, trigger_client_event

from ..access import ADD_EXERCISE, CHANGE_EXERCISE, DELETE_EXERCISE
from ..forms import AddExerciseForm, ExerciseForm, NewExerciseForm, ProgramForm, WorkoutForm, set_rows_from
from ..models import Exercise, ExerciseMuscle, Muscle, PlannedExercise, Program, SessionExercise, Workout
from ..services import involvement, muscles, planning
from ..services.profile import body_of
from ..services.sessions import TrainingError
from .common import lifter

DIRECTIONS = {"up": -1, "down": 1}
PLAN_CHANGED = "training-plan-changed"  # the editor's muscles reload on it (partials/workout_muscles.html)
PLAN_ORDER = "training-plan-order"  # the planned exercises in order, for the editor's script


def _plan_at(anchor: str) -> HttpResponseRedirect:
    return HttpResponseRedirect(f"{reverse('training:plan')}#{anchor}")


def _direction(request: HttpRequest) -> int | None:
    return DIRECTIONS.get(request.POST.get("direction", ""))


def _program(request: HttpRequest, pk: int) -> Program:
    """One of the signed-in person's programs (404 for anyone else's)."""
    return get_object_or_404(Program.objects.of(lifter(request)), pk=pk)


def _workout(request: HttpRequest, pk: int) -> Workout:
    """One of the signed-in person's workouts (404 for anyone else's)."""
    return get_object_or_404(Workout.objects.of(lifter(request)), pk=pk)


def _planned(request: HttpRequest, pk: int) -> PlannedExercise:
    """An exercise of one of the signed-in person's workouts (404 for anyone else's)."""
    return get_object_or_404(PlannedExercise.objects.of(lifter(request)).select_related("workout"), pk=pk)


# ---- programs ----


@require_http_methods(["GET"])
def plan(request: HttpRequest) -> HttpResponse:
    user = lifter(request)
    planned = PlannedExercise.objects.select_related("exercise")
    programs = list(
        Program.objects.of(user).prefetch_related(
            Prefetch("workouts", queryset=Workout.objects.prefetch_related(Prefetch("exercises", queryset=planned)))
        )
    )
    sets = involvement.workout_sets(user)
    body = body_of(user)
    rows = []
    for program in programs:
        workouts = list(program.workouts.all())
        rotation = involvement.total(sets.get(w.pk, {}) for w in workouts)
        rows.append(
            {
                "program": program,
                "involvement": involvement.involvement(rotation, involvement.ROTATION, body),
                "workouts": [
                    (w, involvement.involvement(sets.get(w.pk, {}), involvement.SESSION, body)) for w in workouts
                ],
            }
        )
    context = {"programs": rows, "program_form": ProgramForm(), "body": body}
    return render(request, "training/plan.html", context)


@require_http_methods(["POST"])
def program_new(request: HttpRequest) -> HttpResponse:
    form = ProgramForm(request.POST)
    if not form.is_valid():
        messages.warning(request, "A program needs a name.")
        return redirect("training:plan")
    program = planning.create_program(lifter(request), form.cleaned_data["name"])
    return _plan_at(f"program-{program.pk}")


@require_http_methods(["POST"])
def program_rename(request: HttpRequest, pk: int) -> HttpResponse:
    form = ProgramForm(request.POST)
    if form.is_valid():
        planning.edit_program(_program(request, pk), form.cleaned_data["name"])
    else:
        messages.warning(request, "A program needs a name.")
    return _plan_at(f"program-{pk}")


@require_http_methods(["POST"])
def program_activate(request: HttpRequest, pk: int) -> HttpResponse:
    planning.activate_program(_program(request, pk))
    return _plan_at(f"program-{pk}")


@require_http_methods(["POST"])
def program_delete(request: HttpRequest, pk: int) -> HttpResponse:
    planning.delete_program(_program(request, pk))
    return HttpResponseClientRedirect(reverse("training:plan"))


# ---- workouts ----


@require_http_methods(["POST"])
def workout_add(request: HttpRequest, pk: int) -> HttpResponse:
    program = _program(request, pk)
    form = WorkoutForm(request.POST)
    if not form.is_valid():
        messages.warning(request, "A workout needs a name.")
        return _plan_at(f"program-{pk}")
    workout = planning.add_workout(program, form.cleaned_data["name"])
    return redirect("training:workout", workout.pk)


@require_http_methods(["POST"])
def workout_edit(request: HttpRequest, pk: int) -> HttpResponse:
    form = WorkoutForm(request.POST)
    item = _workout(request, pk)
    if not form.is_valid():
        if request.headers.get("HX-Request"):
            return _alert(request, "#rename-error", "A workout needs a name.")
        messages.warning(request, "A workout needs a name.")
    else:
        planning.edit_workout(item, form.cleaned_data["name"], form.cleaned_data["note"])
        if request.headers.get("HX-Request"):  # in place: a reload would close the cards being edited
            response = render(request, "training/partials/workout_title.html", {"workout": item})
            trigger_client_event(response, "training-renamed")
            return response
    return redirect("training:workout", pk)


@require_http_methods(["POST"])
def workout_reorder(request: HttpRequest, pk: int) -> HttpResponse:
    workout = _workout(request, pk)
    direction = _direction(request)
    if direction is not None:
        try:
            planning.move_workout(workout, direction)
        except TrainingError as error:
            messages.warning(request, str(error))
    return _plan_at(f"program-{workout.program_id}")


@require_http_methods(["POST"])
def workout_delete(request: HttpRequest, pk: int) -> HttpResponse:
    planning.delete_workout(_workout(request, pk))
    return HttpResponseClientRedirect(reverse("training:plan"))


# ---- the workout editor ----


def _card(
    planned: PlannedExercise,
    *,
    is_first: bool,
    is_last: bool,
    editing: bool = False,
    errors: list[str] | None = None,
    rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """What `partials/exercise_card.html` shows: the saved sets, and what the editor starts from."""
    sets = list(planned.sets.all())
    return {
        "planned": planned,
        "seed_id": f"sets-{planned.pk}",
        "sets": sets,
        "is_first": is_first,
        "is_last": is_last,
        "editing": editing,
        "errors": errors or [],
        "rows": rows if rows is not None else [{"type": s.type, "min": s.reps_min, "max": s.reps_max} for s in sets],
    }


def _list_context(workout: Workout) -> dict[str, Any]:
    """What `partials/exercise_list.html` shows: the cards in order and the add form."""
    planned = list(workout.exercises.select_related("exercise").prefetch_related("sets"))
    cards = [_card(p, is_first=i == 0, is_last=i == len(planned) - 1) for i, p in enumerate(planned)]
    names = list(Exercise.objects.filter(archived=False).values_list("name", flat=True))
    return {"workout": workout, "cards": cards, "names": names, "add_form": AddExerciseForm()}


def _in_order(response: HttpResponse, workout: Workout) -> HttpResponse:
    order = list(workout.exercises.order_by("position").values_list("pk", flat=True))
    trigger_client_event(response, PLAN_ORDER, {"order": order})
    return response


def _alert(request: HttpRequest, slot: str, message: str) -> HttpResponse:
    """Say why in the editor's `slot`, leaving its cards as they are."""
    response = render(request, "training/partials/alert.html", {"message": message})
    return reswap(retarget(response, slot), "innerHTML")


def _plan_changed(response: HttpResponse) -> HttpResponse:
    """Tell the editor its sets changed, so its muscles reload."""
    trigger_client_event(response, PLAN_CHANGED)
    return response


def _muscles_context(request: HttpRequest, workout: Workout) -> dict[str, Any]:
    user = lifter(request)
    sets = involvement.workout_sets(user, [workout.pk]).get(workout.pk, {})
    body = body_of(user)
    return {"workout": workout, "involvement": involvement.involvement(sets, involvement.SESSION, body), "body": body}


@require_http_methods(["GET"])
def workout(request: HttpRequest, pk: int) -> HttpResponse:
    item = get_object_or_404(Workout.objects.of(lifter(request)).select_related("program"), pk=pk)
    return render(
        request,
        "training/workout.html",
        {**_list_context(item), **_muscles_context(request, item), "form": WorkoutForm(instance=item)},
    )


@require_http_methods(["GET"])
def workout_muscles(request: HttpRequest, pk: int) -> HttpResponse:
    """The editor's muscles alone, for it to reload after a change."""
    item = _workout(request, pk)
    return render(request, "training/partials/workout_muscles.html", _muscles_context(request, item))


@require_http_methods(["POST"])
def planned_add(request: HttpRequest, pk: int) -> HttpResponse:
    """Answers with the new card alone, open, to put after the others."""
    item = _workout(request, pk)
    form = AddExerciseForm(request.POST)
    if not form.is_valid():
        return _alert(request, "#add-error", "Name the exercise to add.")
    try:
        added = planning.plan_exercise(
            lifter(request),
            item,
            form.cleaned_data["name"],
            form.cleaned_data["kind"] or Exercise.Kind.WEIGHTED,
            load=form.cleaned_data["load"],
        )
    except TrainingError as error:
        return _alert(request, "#add-error", str(error))
    card = _card(added, is_first=added.position == 1, is_last=True, editing=True)
    response = render(request, "training/partials/exercise_card.html", {"card": card})
    trigger_client_event(response, "training-exercise-added", {"name": added.exercise.name})
    return _plan_changed(_in_order(response, item))


@require_http_methods(["POST"])
def planned_save(request: HttpRequest, pk: int) -> HttpResponse:
    planned = get_object_or_404(PlannedExercise.objects.of(lifter(request)).select_related("exercise"), pk=pk)
    is_first = planned.position == 1
    is_last = not PlannedExercise.objects.filter(workout_id=planned.workout_id, position__gt=planned.position).exists()
    rows, errors = set_rows_from(request.POST)
    if not errors:
        try:
            planning.save_planned_sets(planned, rows)
        except TrainingError as error:
            errors = [str(error)]
    if errors:
        sent = [
            {"type": t, "min": low, "max": high}
            for t, low, high in zip(
                request.POST.getlist("type"),
                request.POST.getlist("reps_min"),
                request.POST.getlist("reps_max"),
                strict=False,
            )
        ]
        card = _card(planned, is_first=is_first, is_last=is_last, editing=True, errors=errors, rows=sent)
    else:
        card = _card(planned, is_first=is_first, is_last=is_last)
    response = render(request, "training/partials/exercise_card.html", {"card": card})
    return response if errors else _plan_changed(response)


@require_http_methods(["POST"])
def planned_reorder(request: HttpRequest, pk: int) -> HttpResponse:
    planned = _planned(request, pk)
    direction = _direction(request)
    if direction is not None:
        try:
            planning.move_planned_exercise(planned, direction)
        except TrainingError as problem:
            return _in_order(_alert(request, "#list-error", str(problem)), planned.workout)
    return _in_order(reswap(HttpResponse(), "none"), planned.workout)


@require_http_methods(["POST"])
def planned_delete(request: HttpRequest, pk: int) -> HttpResponse:
    """Answers with nothing in the card's place."""
    planned = _planned(request, pk)
    planning.remove_planned_exercise(planned)
    return _plan_changed(_in_order(HttpResponse(), planned.workout))


# ---- the catalogue ----


@require_http_methods(["GET"])
def exercises(request: HttpRequest) -> HttpResponse:
    # the catalogue is shared: "in N workouts" counts yours, but only an exercise nobody uses can be deleted
    rows = list(
        Exercise.objects.annotate(
            workouts=Count(
                "planned__workout", filter=Q(planned__workout__program__user=lifter(request)), distinct=True
            ),
            in_plans=Exists(PlannedExercise.objects.filter(exercise=OuterRef("pk"))),
            in_logs=Exists(SessionExercise.objects.filter(Q(exercise=OuterRef("pk")) | Q(original=OuterRef("pk")))),
        ).prefetch_related("muscles")
    )
    catalogue = [_catalogue_row(e) for e in rows]
    bare = [row["exercise"] for row in catalogue if not row["roles"]]
    return render(
        request,
        "training/exercises.html",
        {
            "active": [row for row in catalogue if not row["exercise"].archived],
            "archived": [row for row in catalogue if row["exercise"].archived],
            "bare": len(bare),
            "suggestable": sum(bool(muscles.suggest(e.name)[0]) for e in bare),
        },
    )


def _catalogue_row(exercise: Exercise) -> dict[str, Any]:
    """What `partials/exercise_row.html` shows: the exercise and its muscles (from the prefetched rows)."""
    roles = {m.muscle: m.role for m in exercise.muscles.all()}
    return {
        "exercise": exercise,
        "roles": roles,
        "seed_id": f"muscles-{exercise.pk}",
        "summary": muscles.describe(roles),
    }


def _at_exercise(pk: int) -> HttpResponseRedirect:
    return HttpResponseRedirect(f"{reverse('training:exercises')}#exercise-{pk}")


def _roles(request: HttpRequest) -> dict[str, str]:
    """The muscles chosen with `partials/muscle_chips.html`, which posts a field for each, empty for the others."""
    posted = {muscle: request.POST.get(f"muscle_{muscle}", "") for muscle in Muscle.values}
    return {muscle: role for muscle, role in posted.items() if role in ExerciseMuscle.Role.values}


def _with_role(roles: dict[str, str], role: ExerciseMuscle.Role) -> list[str]:
    return [muscle for muscle, chosen in roles.items() if chosen == role]


@require_http_methods(["GET", "POST"])
@permission_required(ADD_EXERCISE, raise_exception=True)
def exercise_new(request: HttpRequest) -> HttpResponse:
    """A page of its own. Without a muscle chosen the exercise gets those its name suggests."""
    form, roles = NewExerciseForm(request.POST if request.method == "POST" else None), _roles(request)
    if form.is_valid():
        primary, secondary = (_with_role(roles, role) for role in ExerciseMuscle.Role) if roles else (None, None)
        try:
            exercise = planning.add_exercise(
                form.cleaned_data["name"], "", primary, secondary, load=form.cleaned_data["load"]
            )
        except TrainingError as error:
            form.add_error("name", str(error))
        else:
            return _at_exercise(exercise.pk)
    context = {"form": form, "roles": roles, "muscles": Muscle.choices}
    return render(request, "training/exercise_new.html", context, status=400 if form.errors else 200)


@require_http_methods(["GET", "POST"])
@permission_required(CHANGE_EXERCISE, raise_exception=True)
def exercise_edit(request: HttpRequest, pk: int) -> HttpResponse:
    """GET: the form, for the catalogue's row; POST: save it."""
    exercise = get_object_or_404(Exercise, pk=pk)
    if request.method == "GET":
        return render(request, "training/partials/rename_editor.html", {"exercise": exercise})
    form = ExerciseForm(request.POST, instance=exercise)
    if form.is_valid():
        try:
            with transaction.atomic():
                planning.check_kind_change(form.instance, form.cleaned_data["kind"])
                form.save()
        except TrainingError as error:
            messages.warning(request, str(error))
    else:
        messages.warning(request, " ".join(str(m) for errors in form.errors.values() for m in errors))
    return _at_exercise(pk)


@require_http_methods(["GET", "POST"])
@permission_required(CHANGE_EXERCISE, raise_exception=True)
def exercise_muscles(request: HttpRequest, pk: int) -> HttpResponse:
    """GET: the editor, for the catalogue's row. POST: save, one `muscle_<name>` field per muscle, "primary",
    "secondary" or empty."""
    exercise = get_object_or_404(Exercise, pk=pk)
    if request.method == "GET":
        context = {"row": _catalogue_row(exercise), "muscles": Muscle.choices}
        return render(request, "training/partials/muscle_editor.html", context)
    roles, role = _roles(request), ExerciseMuscle.Role
    try:
        muscles.set_muscles(exercise, _with_role(roles, role.PRIMARY), _with_role(roles, role.SECONDARY))
    except TrainingError as error:
        messages.warning(request, str(error))
    return _at_exercise(exercise.pk)


@require_http_methods(["POST"])
@permission_required(CHANGE_EXERCISE, raise_exception=True)
def exercise_muscles_fill(request: HttpRequest) -> HttpResponse:
    filled = muscles.fill_suggestions()
    messages.success(request, f"Suggested muscles for {filled} exercise{'s' if filled != 1 else ''}: check them below.")
    return redirect("training:exercises")


@require_http_methods(["POST"])
@permission_required(CHANGE_EXERCISE, raise_exception=True)
def exercise_archive(request: HttpRequest, pk: int) -> HttpResponse:
    exercise = get_object_or_404(Exercise, pk=pk)
    exercise.archived = request.POST.get("archived") == "1"
    exercise.save(update_fields=["archived"])
    return redirect("training:exercises")


@require_http_methods(["POST"])
@permission_required(DELETE_EXERCISE, raise_exception=True)
def exercise_delete(request: HttpRequest, pk: int) -> HttpResponse:
    try:
        planning.delete_exercise(get_object_or_404(Exercise, pk=pk))
    except TrainingError as error:
        messages.warning(request, str(error))
    return HttpResponseClientRedirect(reverse("training:exercises"))
