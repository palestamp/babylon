"""The log's history: all finished sessions, and an exercise's last appearances (its own page, or inside a session's
card, so that numbers typed there stay)."""

from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from ..models import Exercise, SessionExercise
from ..services import history
from .common import lifter


def _number(text: str) -> int | None:
    return int(text) if text.isascii() and text.isdigit() and len(text) < 10 else None


@never_cache
@require_GET
def sessions(request: HttpRequest) -> HttpResponse:
    user = lifter(request)
    exercises = history.logged_exercises(user)
    asked = _number(request.GET.get("exercise", ""))
    chosen = next((exercise for exercise in exercises if exercise.pk == asked), None)
    before = history.Cursor.read(request.GET.get("before", ""))
    rows, older = history.sessions_page(user, before, chosen.pk if chosen else None)
    context = {"rows": rows, "older": older, "before": before, "exercises": exercises, "chosen": chosen}
    return render(request, "training/sessions.html", context)


@never_cache
@require_GET
def exercise_history(request: HttpRequest, pk: int) -> HttpResponse:
    """With `slot` (an exercise of a session), the visits that came from the same planned exercise are marked."""
    user = lifter(request)
    exercise = get_object_or_404(Exercise, pk=pk)  # the catalogue is shared; the visits are the person's own
    slot = _number(request.GET.get("slot", ""))
    item = SessionExercise.objects.of(user).filter(pk=slot, exercise=exercise).first() if slot else None
    before = history.Cursor.read(request.GET.get("before", ""))
    rows, older = history.visits(user, exercise.pk, before)
    context = {
        "exercise": exercise,
        "bodyweight": exercise.kind == Exercise.Kind.BODYWEIGHT,
        "visits": rows,
        "older": older,
        "before": before,
        "slot": item.pk if item else None,
        "planned": item.planned_id if item else None,
    }
    inside = bool(request.headers.get("HX-Request"))
    return render(request, "training/partials/visits.html" if inside else "training/exercise_history.html", context)
