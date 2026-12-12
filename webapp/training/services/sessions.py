"""Starting and finishing a gym visit. Starting from a workout copies it; nothing here ever writes to the plan."""

from datetime import datetime

from django.db import transaction
from django.utils import timezone

from ..models import SessionExercise, SessionSet, Workout, WorkoutSession


class TrainingError(Exception):
    """A change the rules refuse; the message is for the person."""


def open_session() -> WorkoutSession | None:
    """The session in progress, if any (there is at most one)."""
    return WorkoutSession.objects.filter(finished_at__isnull=True).first()


def start_session(workout: Workout | None, now: datetime | None = None) -> WorkoutSession:
    """Start a gym visit. From a workout, the session gets its name, one exercise per planned exercise (with its
    cue) and one set per planned set (its type and reps target, nothing done). Without one it starts empty."""
    with transaction.atomic():
        if WorkoutSession.objects.filter(finished_at__isnull=True).exists():
            raise TrainingError("A session is already open: finish it first.")
        session = WorkoutSession.objects.create(
            workout=workout, title=workout.name if workout else "", started_at=now or timezone.now()
        )
        if workout is None:
            return session
        planned = list(workout.exercises.prefetch_related("sets"))
        exercises = SessionExercise.objects.bulk_create(
            SessionExercise(session=session, position=place, exercise_id=item.exercise_id, planned=item, note=item.note)
            for place, item in enumerate(planned, start=1)
        )
        SessionSet.objects.bulk_create(
            SessionSet(
                session_exercise=copy,
                position=place,
                type=planned_set.type,
                target_reps_min=planned_set.reps_min,
                target_reps_max=planned_set.reps_max,
            )
            for copy, item in zip(exercises, planned, strict=True)
            for place, planned_set in enumerate(item.sets.all(), start=1)
        )
    return session


def finish_session(session: WorkoutSession, now: datetime | None = None) -> None:
    """End the visit. Sets left undone stay in it: they are what was planned and not done."""
    if session.finished_at is not None:
        raise TrainingError("This session is already finished.")
    session.finished_at = max(now or timezone.now(), session.started_at)
    session.save(update_fields=["finished_at"])
