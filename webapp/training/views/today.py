"""Today: continue the open session, or start one (the active program's next workout first, with which of its
muscles are still recovering)."""

from django.db.models import Count, Prefetch, Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from ..models import PlannedExercise, Program, Workout, WorkoutSession
from ..services.muscle_load import readiness
from ..services.rotation import next_workout
from ..services.sessions import next_set, open_session
from .common import lifter

RECENT_SESSIONS = 5


@require_http_methods(["GET"])
def home(request: HttpRequest) -> HttpResponse:
    user = lifter(request)
    recent = (
        WorkoutSession.objects.of(user)
        .filter(finished_at__isnull=False)
        .annotate(done=Count("exercises__sets", filter=Q(exercises__sets__done_at__isnull=False)))
        .order_by("-started_at", "-pk")[:RECENT_SESSIONS]
    )
    context: dict[str, object] = {"current": open_session(user), "recent": list(recent)}
    current = open_session(user)
    if current is not None:
        context["resume"] = next_set(current)
    if context["current"] is None:
        planned = PlannedExercise.objects.select_related("exercise")
        program = (
            Program.objects.of(user)
            .filter(active=True)
            .prefetch_related(
                Prefetch("workouts", queryset=Workout.objects.prefetch_related(Prefetch("exercises", queryset=planned)))
            )
            .first()
        )
        suggested = next_workout(program) if program else None
        workouts = list(program.workouts.all()) if program else []
        now = timezone.now()
        ready = readiness(user, workouts, now) if workouts else {}
        context |= {
            "now": now,
            "program": program,
            "suggested": suggested,
            "suggested_readiness": ready.get(suggested.pk) if suggested else None,
            "others": [(w, ready[w.pk]) for w in workouts if w != suggested],
        }
    return render(request, "training/home.html", context)
