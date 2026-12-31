"""A session's pages: start, log, deviate, finish. Logging happens on a phone in the gym, so every tick is saved
at once, and numbers typed but not ticked stay on the page: a set's actions answer HTMX with its row (adding and removing
a set too), adding an exercise with its card, skip and swap with the card they change; a refusal is only its message.
What counts sets (progress, a finished session's summary) comes along out-of-band. Starting and finishing change the
page: a post and a redirect."""

from datetime import datetime
from typing import Any

from django.contrib import messages
from django.db.models import Max
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from django_htmx.http import HttpResponseClientRedirect, reswap, retarget, trigger_client_event

from ..forms import REPS_IN_RESERVE_CHOICES, AddExerciseForm, LogSetForm
from ..models import Exercise, SessionExercise, SessionSet, Workout, WorkoutSession, kind_of
from ..services import loads, profile, sessions
from ..services.last_time import last_sets
from ..services.rotation import rotation_effect
from ..services.sessions import Conflict, TrainingError
from .common import exercise_named, lifter

type Refused = tuple[int, str, dict[str, str]]  # a set's pk, why its log wasn't saved, what was typed


def _row(
    session_set: SessionSet,
    last: SessionSet | None,
    load: str,
    *,
    error: str = "",
    values: dict[str, str] | None = None,
) -> dict[str, Any]:
    """What `partials/session_set.html` shows for one set. `values` are what was typed, kept after an error."""
    return {
        "set": session_set,
        "exercise": session_set.session_exercise.exercise_id,
        "last": last,
        "load": load,  # what its kg mean (services/loads.py), and how the input says it
        "field": loads.FIELDS[load],
        "error": error,
        "values": values
        or {
            "weight": loads.kg(session_set.weight),
            "reps": "" if session_set.reps is None else str(session_set.reps),
            "reps_in_reserve": "" if session_set.reps_in_reserve is None else str(session_set.reps_in_reserve),
        },
        "reps_in_reserve_choices": REPS_IN_RESERVE_CHOICES,
    }


def _card(
    item: SessionExercise, last: dict[int, SessionSet], *, error: str = "", refused: Refused | None = None
) -> dict[str, Any]:
    """What `partials/session_exercise.html` shows for one exercise of the session. `refused` is a log of one of its
    sets that wasn't saved: the set says why and keeps what was typed."""
    sets = list(item.sets.all())
    rows = []
    for s in sets:
        s.session_exercise = item
        error_here, typed = (refused[1], refused[2]) if refused and s.pk == refused[0] else ("", None)
        rows.append(_row(s, last.get(s.pk), item.convention, error=error_here, values=typed))
    added, swapped_from = sessions.origin(item, any(s.target_reps_min is not None for s in sets))
    if refused and not any(s.pk == refused[0] for s in sets):
        error = refused[1]
    return {"item": item, "rows": rows, "swapped_from": swapped_from, "added": added, "error": error}


def _exercises(session: WorkoutSession) -> list[SessionExercise]:
    return list(session.exercises.select_related("exercise", "original", "session").prefetch_related("sets"))


def _list_context(session: WorkoutSession, **extra: Any) -> dict[str, Any]:
    last = last_sets(session)
    names = list(Exercise.objects.filter(archived=False).values_list("name", flat=True))
    cards = [_card(item, last) for item in _exercises(session)]
    for card in cards:  # an exercise you are done with, while others are still to do
        sets = [row["set"] for row in card["rows"]]
        unfinished = session.finished_at is None and not card["item"].skipped
        card["folded"] = unfinished and bool(sets) and all(s.done_at for s in sets)
    return {"session": session, "cards": cards, "names": names, "add_form": AddExerciseForm(), **extra}


def _render_card(
    request: HttpRequest, item: SessionExercise, error: str = "", *, refused: Refused | None = None
) -> HttpResponse:
    fresh = next(e for e in _exercises(item.session) if e.pk == item.pk)
    card = _card(fresh, last_sets(item.session), error=error, refused=refused)
    return render(request, "training/partials/session_exercise.html", {"card": card, "session": item.session})


def _progress_context(session: WorkoutSession) -> dict[str, Any]:
    """What `partials/session_progress.html` shows for an open session."""
    progress = sessions.progress(session)
    return {"progress": progress, "done": sum(p.done for p in progress), "sets": sum(p.sets for p in progress)}


def _with_counts(request: HttpRequest, response: HttpResponse, session: WorkoutSession) -> HttpResponse:
    """Add what counts the session's sets, to replace what the page shows (`hx-swap-oob`)."""
    if session.finished_at:
        context = _summary_context(session) | {"oob": True}
        response.write(render_to_string("training/partials/session_summary.html", context, request))
    else:
        context = _progress_context(session) | {"oob": True}
        response.write(render_to_string("training/partials/session_progress.html", context, request))
    return response


def _refuse(request: HttpRequest, item: SessionExercise, message: str) -> HttpResponse:
    """Say why in the card, leaving the rest of it as it is."""
    response = render(request, "training/partials/alert.html", {"message": message})
    return reswap(retarget(response, f"#card-error-{item.pk}"), "innerHTML")


def _render_row(request: HttpRequest, session_set: SessionSet, **row: Any) -> HttpResponse:
    item = session_set.session_exercise
    last = last_sets(item.session).get(session_set.pk)
    context = {"row": _row(session_set, last, item.convention, **row), "session": item.session}
    response = render(request, "training/partials/session_set.html", context)
    return response if row else _with_counts(request, response, item.session)  # `row`: nothing was saved


def _set(request: HttpRequest, pk: int) -> SessionSet:
    """A set of the signed-in person's (404 for anyone else's)."""
    sets = SessionSet.objects.of(lifter(request))
    return get_object_or_404(sets.select_related("session_exercise__exercise", "session_exercise__session"), pk=pk)


def _conflict(request: HttpRequest, item: SessionExercise, pk: int, error: Conflict) -> HttpResponse:
    """A set's action that found things changed: its whole card, afresh, in place of the row that asked."""
    typed = {key: request.POST.get(key, "") for key in ("weight", "reps", "reps_in_reserve")}
    refused = (pk, str(error), typed) if "reps" in request.POST else None
    response = _render_card(request, item, "" if refused else str(error), refused=refused)
    return reswap(retarget(response, f"#session-exercise-{item.pk}"), "outerHTML")


def _gone(request: HttpRequest, pk: int) -> HttpResponse:
    """A set that isn't there: the card the page says it was in (`item`), so that the page catches up."""
    item = request.POST.get("item", "")
    if not item.isdigit():
        raise Http404
    return _conflict(request, _item(request, int(item)), pk, Conflict("That set has been removed."))


def _item(request: HttpRequest, pk: int) -> SessionExercise:
    """An exercise of one of the signed-in person's sessions (404 for anyone else's)."""
    items = SessionExercise.objects.of(lifter(request))
    return get_object_or_404(items.select_related("exercise", "session"), pk=pk)


def _session(request: HttpRequest, pk: int) -> WorkoutSession:
    """One of the signed-in person's sessions (404 for anyone else's)."""
    return get_object_or_404(WorkoutSession.objects.of(lifter(request)), pk=pk)


# ---- the session ----


@require_http_methods(["POST"])
def session_start(request: HttpRequest) -> HttpResponse:
    user = lifter(request)
    chosen = request.POST.get("workout", "")
    workout = get_object_or_404(Workout.objects.of(user), pk=int(chosen)) if chosen.isdigit() else None
    try:
        session = sessions.start_session(user, workout)
    except TrainingError as error:
        messages.warning(request, str(error))
        return redirect("training:home")
    return redirect("training:session", session.pk)


def _summary_context(item: WorkoutSession) -> dict[str, Any]:
    """What `partials/session_summary.html` shows for a finished session."""
    summary = sessions.summary(item)
    return {
        "session": item,
        "summary": summary,
        "effect": rotation_effect(item) if not summary.done else None,
        "now": timezone.now(),
    }


def _moment(value: str) -> datetime:
    """A `datetime-local` input's value, in local time."""
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        raise TrainingError("Say when the session ended.") from None
    return moment if timezone.is_aware(moment) else timezone.make_aware(moment)


@require_http_methods(["GET"])
def session(request: HttpRequest, pk: int) -> HttpResponse:
    item = _session(request, pk)
    context = _list_context(item)
    if not item.finished_at:
        context |= _progress_context(item)
    if item.finished_at:
        context |= _summary_context(item)
    else:
        context["summary"] = None
        context |= {"rest": profile.rest_of(lifter(request)), "rests": profile.RESTS}
        done = [row["set"].done_at for card in context["cards"] for row in card["rows"] if row["set"].done_at]
        last = max(done, default=None)
        context |= {"left_open": sessions.left_open(item.started_at, last), "last_set": last, "now": timezone.now()}
    return render(request, "training/session.html", context)


@require_http_methods(["POST"])
def session_finish(request: HttpRequest, pk: int) -> HttpResponse:
    item = _session(request, pk)
    end = request.POST.get("end", "now")  # "last": the last set done; "chosen": `ended`
    try:
        ended = None
        if end == "chosen":
            ended = _moment(request.POST.get("ended", ""))
        elif end == "last":
            done = SessionSet.objects.filter(session_exercise__session=item, done_at__isnull=False)
            ended = done.aggregate(last=Max("done_at"))["last"]
        nothing_done = item.finished_at is None and not sessions.has_done_sets(item)
        if nothing_done and request.POST.get("empty") != "keep":
            context = {
                "session": item,
                "effect": rotation_effect(item),
                "end": end,
                "ended": request.POST.get("ended", ""),
            }
            return render(request, "training/finish_empty.html", context)
        sessions.finish_session(item, ended=ended)
    except TrainingError as error:
        messages.warning(request, str(error))
    return redirect("training:session", pk)


@require_http_methods(["POST"])
def session_end(request: HttpRequest, pk: int) -> HttpResponse:
    try:
        sessions.change_end(_session(request, pk), _moment(request.POST.get("ended", "")))
    except TrainingError as error:
        messages.warning(request, str(error))
    return redirect("training:session", pk)


@require_http_methods(["POST"])
def session_delete(request: HttpRequest, pk: int) -> HttpResponse:
    item = _session(request, pk)
    if request.POST.get("empty_only"):
        try:
            sessions.discard_empty(item)
        except TrainingError as error:
            messages.warning(request, str(error))
            return HttpResponseClientRedirect(reverse("training:session", args=[pk]))
    else:
        sessions.delete_session(item)
    return HttpResponseClientRedirect(reverse("training:home"))


@require_http_methods(["POST"])
def session_exercise_add(request: HttpRequest, pk: int) -> HttpResponse:
    """Answers with the new card alone, to put after the others."""
    item = _session(request, pk)
    form = AddExerciseForm(request.POST)
    error = "" if form.is_valid() else "Name the exercise to add."
    if not error:
        try:
            exercise = exercise_named(request, form.cleaned_data)
        except TrainingError as problem:
            error = str(problem)
    if error:
        response = render(request, "training/partials/alert.html", {"message": error})
        return reswap(retarget(response, "#add-error"), "innerHTML")
    added = sessions.add_session_exercise(item, exercise)
    response = _render_card(request, _item(request, added.pk))
    trigger_client_event(response, "training-exercise-added", {"name": exercise.name})
    return _with_counts(request, response, item)


# ---- an exercise of the session: skip and swap answer with its card ----


@require_http_methods(["POST"])
def session_exercise_skip(request: HttpRequest, pk: int) -> HttpResponse:
    item = _item(request, pk)
    try:
        sessions.set_skipped(item, request.POST.get("skipped") == "1")
    except TrainingError as error:
        return _refuse(request, item, str(error))
    return _with_counts(request, _render_card(request, item), item.session)


@require_http_methods(["POST"])
def session_exercise_swap(request: HttpRequest, pk: int) -> HttpResponse:
    item = _item(request, pk)
    form = AddExerciseForm(request.POST)
    if not form.is_valid():
        return _refuse(request, item, "Name the exercise to do instead.")
    try:
        sessions.check_swappable(item)  # before a name adds to the catalogue
        exercise = exercise_named(request, form.cleaned_data)
        sessions.swap_exercise(item, exercise)
    except TrainingError as error:
        return _refuse(request, item, str(error))
    return _with_counts(request, _render_card(request, item), item.session)


@require_http_methods(["POST"])
def set_add(request: HttpRequest, pk: int) -> HttpResponse:
    """Answers with the new row alone, to put after the others."""
    item = _item(request, pk)
    try:
        added = sessions.add_set(item)
    except TrainingError as error:
        return _refuse(request, item, str(error))
    added.session_exercise = item
    return _render_row(request, added)


@require_http_methods(["POST"])
def set_remove(request: HttpRequest, pk: int) -> HttpResponse:
    """Answers with nothing in the row's place; the page renumbers the ones after it."""
    try:
        session_set = _set(request, pk)
    except Http404:
        return _gone(request, pk)
    item = session_set.session_exercise
    try:
        sessions.remove_set(session_set)
    except TrainingError as error:
        return _refuse(request, item, str(error))
    return _with_counts(request, HttpResponse(), item.session)


# ---- a set: answers with its row, or with its card when the row is out of date ----


@require_http_methods(["POST"])
def set_log(request: HttpRequest, pk: int) -> HttpResponse:
    try:
        session_set = _set(request, pk)
    except Http404:
        return _gone(request, pk)
    item = session_set.session_exercise
    shown = request.POST.get("exercise", "")
    shown_exercise = int(shown) if shown.isdigit() else None
    form = LogSetForm(request.POST, kind=kind_of(item.convention))
    try:
        if shown_exercise not in (None, item.exercise_id):  # the numbers were checked against another kind
            raise Conflict("This exercise was swapped since this page was shown: check the set and log it again.")
        if not form.is_valid():
            typed = {key: request.POST.get(key, "") for key in ("weight", "reps", "reps_in_reserve")}
            return _render_row(request, session_set, error=form.problem(), values=typed)
        data = form.cleaned_data
        newly_done = sessions.log_set(
            session_set,
            data["reps"],
            data["weight"],
            reps_in_reserve=data["reps_in_reserve"],
            shown_exercise=shown_exercise,
        )
    except Conflict as error:
        return _conflict(request, item, pk, error)
    response = _render_row(request, session_set)
    if newly_done and not item.session.finished_at:  # the rest starts (training.js); a correction leaves it alone
        named = f"{item.exercise.name}, set {session_set.position}"
        trigger_client_event(response, "training-set-done", {"set": pk, "name": named})
    return response


@require_http_methods(["POST"])
def set_unlog(request: HttpRequest, pk: int) -> HttpResponse:
    try:
        session_set = _set(request, pk)
    except Http404:
        return _gone(request, pk)
    try:
        sessions.unlog_set(session_set)
    except Conflict as error:
        return _conflict(request, session_set.session_exercise, pk, error)
    response = _render_row(request, session_set)
    trigger_client_event(response, "training-set-undone", {"set": pk})
    return response


@require_http_methods(["POST"])
def rest(request: HttpRequest) -> HttpResponse:
    """Choose how long the rest timer runs; empty: no timer."""
    chosen = request.POST.get("rest", "")
    try:
        profile.set_rest(lifter(request), int(chosen) if chosen.isdigit() else None)
    except TrainingError as error:
        return HttpResponse(str(error), status=400, content_type="text/plain")
    return HttpResponse(status=204)
