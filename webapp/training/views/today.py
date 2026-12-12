"""Today: continue the open session, or start one (the active program's next workout first)."""

from django.db.models import Count, Prefetch, Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from ..models import PlannedExercise, Program, Workout, WorkoutSession
from ..services.rotation import next_workout
from ..services.sessions import open_session

RECENT_SESSIONS = 5


@require_http_methods(["GET"])
def home(request: HttpRequest) -> HttpResponse:
    recent = (
        WorkoutSession.objects.filter(finished_at__isnull=False)
        .annotate(done=Count("exercises__sets", filter=Q(exercises__sets__done_at__isnull=False)))
        .order_by("-started_at")[:RECENT_SESSIONS]
    )
    context: dict[str, object] = {"current": open_session(), "recent": list(recent)}
    if context["current"] is None:
        planned = PlannedExercise.objects.select_related("exercise")
        program = (
            Program.objects.filter(active=True)
            .prefetch_related(
                Prefetch("workouts", queryset=Workout.objects.prefetch_related(Prefetch("exercises", queryset=planned)))
            )
            .first()
        )
        suggested = next_workout(program) if program else None
        context |= {
            "program": program,
            "suggested": suggested,
            "others": [w for w in program.workouts.all() if w != suggested] if program else [],
        }
    return render(request, "training/home.html", context)
