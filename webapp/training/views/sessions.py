"""A session's pages: start, log, deviate, finish. Logging happens on a phone in the gym, so every tick is saved
at once: a set's actions answer HTMX with its row (numbers typed in other rows stay), an exercise's actions with
its card, adding an exercise with the list. Starting and finishing change the page: a post and a redirect."""

from typing import Any

from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods
from django_htmx.http import HttpResponseClientRedirect

from ..forms import REPS_IN_RESERVE_CHOICES, AddExerciseForm, LogSetForm
from ..models import Exercise, SessionExercise, SessionSet, Workout, WorkoutSession
from ..services import sessions
from ..services.last_time import last_sets
from ..services.planning import find_or_create_exercise
from ..services.sessions import TrainingError
from ..templatetags.training_extras import kg


def _row(
    session_set: SessionSet,
    last: SessionSet | None,
    kind: str,
    *,
    error: str = "",
    values: dict[str, str] | None = None,
) -> dict[str, Any]:
    """What `partials/session_set.html` shows for one set. `values` are what was typed, kept after an error."""
    return {
        "set": session_set,
        "last": last,
        "bodyweight": kind == Exercise.Kind.BODYWEIGHT,
        "error": error,
        "values": values
        or {
            "weight": kg(session_set.weight),
            "reps": "" if session_set.reps is None else str(session_set.reps),
            "reps_in_reserve": "" if session_set.reps_in_reserve is None else str(session_set.reps_in_reserve),
        },
        "reps_in_reserve_choices": REPS_IN_RESERVE_CHOICES,
    }


def _card(item: SessionExercise, last: dict[int, SessionSet], *, error: str = "") -> dict[str, Any]:
    """What `partials/session_exercise.html` shows for one exercise of the session."""
    planned = item.planned
    return {
        "item": item,
        "rows": [_row(s, last.get(s.pk), item.exercise.kind) for s in item.sets.all()],
        "swapped_from": planned.exercise.name if planned and planned.exercise_id != item.exercise_id else "",
        "added": bool(item.session.title) and item.planned_id is None,
        "error": error,
    }


def _exercises(session: WorkoutSession) -> list[SessionExercise]:
    return list(session.exercises.select_related("exercise", "planned__exercise", "session").prefetch_related("sets"))


def _list_context(session: WorkoutSession, **extra: Any) -> dict[str, Any]:
    last = last_sets(session)
    names = list(Exercise.objects.filter(archived=False).values_list("name", flat=True))
    cards = [_card(item, last) for item in _exercises(session)]
    return {"session": session, "cards": cards, "names": names, "add_form": AddExerciseForm(), **extra}


def _render_card(request: HttpRequest, item: SessionExercise, error: str = "") -> HttpResponse:
    fresh = next(e for e in _exercises(item.session) if e.pk == item.pk)
    card = _card(fresh, last_sets(item.session), error=error)
    return render(request, "training/partials/session_exercise.html", {"card": card, "session": item.session})


def _render_row(request: HttpRequest, session_set: SessionSet, **row: Any) -> HttpResponse:
    item = session_set.session_exercise
    last = last_sets(item.session).get(session_set.pk)
    context = {"row": _row(session_set, last, item.exercise.kind, **row), "session": item.session}
    return render(request, "training/partials/session_set.html", context)


def _set(pk: int) -> SessionSet:
    return get_object_or_404(
        SessionSet.objects.select_related("session_exercise__exercise", "session_exercise__session"), pk=pk
    )


def _item(pk: int) -> SessionExercise:
    return get_object_or_404(SessionExercise.objects.select_related("exercise", "session"), pk=pk)


# ---- the session ----


@require_http_methods(["POST"])
def session_start(request: HttpRequest) -> HttpResponse:
    chosen = request.POST.get("workout", "")
    workout = get_object_or_404(Workout, pk=int(chosen)) if chosen.isdigit() else None
    try:
        session = sessions.start_session(workout)
    except TrainingError as error:
        messages.warning(request, str(error))
        return redirect("training:home")
    return redirect("training:session", session.pk)


@require_http_methods(["GET"])
def session(request: HttpRequest, pk: int) -> HttpResponse:
    item = get_object_or_404(WorkoutSession, pk=pk)
    context = _list_context(item)
    context["summary"] = sessions.summary(item) if item.finished_at else None
    return render(request, "training/session.html", context)


@require_http_methods(["POST"])
def session_finish(request: HttpRequest, pk: int) -> HttpResponse:
    try:
        sessions.finish_session(get_object_or_404(WorkoutSession, pk=pk))
    except TrainingError as error:
        messages.warning(request, str(error))
    return redirect("training:session", pk)


@require_http_methods(["POST"])
def session_discard(request: HttpRequest, pk: int) -> HttpResponse:
    try:
        sessions.discard_session(get_object_or_404(WorkoutSession, pk=pk))
    except TrainingError as error:
        messages.warning(request, str(error))
        return HttpResponseClientRedirect(reverse("training:session", args=[pk]))
    return HttpResponseClientRedirect(reverse("training:home"))


@require_http_methods(["POST"])
def session_exercise_add(request: HttpRequest, pk: int) -> HttpResponse:
    item = get_object_or_404(WorkoutSession, pk=pk)
    form = AddExerciseForm(request.POST)
    template = "training/partials/session_list.html"
    if not form.is_valid():
        return render(request, template, _list_context(item, add_error="Name the exercise to add."))
    try:
        exercise = find_or_create_exercise(form.cleaned_data["name"], form.cleaned_data["kind"] or "weighted")
    except TrainingError as error:
        return render(request, template, _list_context(item, add_error=str(error)))
    sessions.add_session_exercise(item, exercise)
    return render(request, template, _list_context(item))


# ---- an exercise of the session: answers with its card ----


@require_http_methods(["POST"])
def session_exercise_skip(request: HttpRequest, pk: int) -> HttpResponse:
    item = _item(pk)
    try:
        sessions.set_skipped(item, request.POST.get("skipped") == "1")
    except TrainingError as error:
        return _render_card(request, item, str(error))
    return _render_card(request, item)


@require_http_methods(["POST"])
def session_exercise_swap(request: HttpRequest, pk: int) -> HttpResponse:
    item = _item(pk)
    form = AddExerciseForm(request.POST)
    if not form.is_valid():
        return _render_card(request, item, "Name the exercise to do instead.")
    try:
        exercise = find_or_create_exercise(form.cleaned_data["name"], form.cleaned_data["kind"] or "weighted")
    except TrainingError as error:
        return _render_card(request, item, str(error))
    sessions.swap_exercise(item, exercise)
    return _render_card(request, item)


@require_http_methods(["POST"])
def set_add(request: HttpRequest, pk: int) -> HttpResponse:
    item = _item(pk)
    sessions.add_set(item)
    return _render_card(request, item)


@require_http_methods(["POST"])
def set_remove(request: HttpRequest, pk: int) -> HttpResponse:
    session_set = _set(pk)
    item = session_set.session_exercise
    try:
        sessions.remove_set(session_set)
    except TrainingError as error:
        return _render_card(request, item, str(error))
    return _render_card(request, item)


# ---- a set: answers with its row ----


@require_http_methods(["POST"])
def set_log(request: HttpRequest, pk: int) -> HttpResponse:
    session_set = _set(pk)
    form = LogSetForm(request.POST, kind=session_set.session_exercise.exercise.kind)
    if not form.is_valid():
        typed = {key: request.POST.get(key, "") for key in ("weight", "reps", "reps_in_reserve")}
        return _render_row(request, session_set, error=form.problem(), values=typed)
    data = form.cleaned_data
    sessions.log_set(session_set, data["reps"], data["weight"], reps_in_reserve=data["reps_in_reserve"])
    return _render_row(request, session_set)


@require_http_methods(["POST"])
def set_unlog(request: HttpRequest, pk: int) -> HttpResponse:
    session_set = _set(pk)
    sessions.unlog_set(session_set)
    return _render_row(request, session_set)
