"""A gym visit: starting it (from a workout it copies the workout), logging sets, deviating from the plan
(skip, swap, add) and finishing it. Nothing here ever writes to the plan. A finished session can still be
corrected: every change below works on an open or a finished session."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.db import transaction
from django.utils import timezone

from ..models import Exercise, SessionExercise, SessionSet, SetType, Workout, WorkoutSession
from .common import TrainingError, renumber

__all__ = [
    "Summary",
    "TrainingError",
    "add_session_exercise",
    "add_set",
    "delete_session",
    "finish_session",
    "log_set",
    "open_session",
    "remove_set",
    "set_skipped",
    "start_session",
    "summary",
    "swap_exercise",
    "unlog_set",
]


def open_session(user: User) -> WorkoutSession | None:
    """`user`'s session in progress, if any (each person has at most one)."""
    return WorkoutSession.objects.of(user).filter(finished_at__isnull=True).first()


def start_session(user: User, workout: Workout | None, now: datetime | None = None) -> WorkoutSession:
    """Start `user`'s gym visit. From a workout (theirs), the session gets its name, one exercise per planned
    exercise and one set per planned set (its type and reps target, nothing done). Without one it starts empty."""
    if workout is not None and workout.program.user_id != user.pk:
        raise TrainingError("That workout is someone else's.")
    with transaction.atomic():
        if open_session(user) is not None:
            raise TrainingError("A session is already open: finish it first.")
        session = WorkoutSession.objects.create(
            user=user, workout=workout, title=workout.name if workout else "", started_at=now or timezone.now()
        )
        if workout is None:
            return session
        planned = list(workout.exercises.prefetch_related("sets"))
        exercises = SessionExercise.objects.bulk_create(
            SessionExercise(session=session, position=place, exercise_id=item.exercise_id, planned=item)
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


def delete_session(session: WorkoutSession) -> None:
    """Delete a session and everything logged in it, open or finished (one started by mistake, say). Its sets
    leave the last-time hints, the muscle load and the rotation with it; nothing in the plan changes."""
    session.delete()


# ---- sets ----


def log_set(
    session_set: SessionSet,
    reps: int,
    weight: Decimal | None,
    now: datetime | None = None,
    *,
    reps_in_reserve: int | None = None,
) -> None:
    """Record what you did in this set (again, to correct it). For a bodyweight exercise `weight` is the added
    load, None for none; `reps_in_reserve` is how hard it was (0 failure, 4 four or more), None if not said.
    Logging a set of a skipped exercise means you did it after all."""
    with transaction.atomic():
        session_set.reps = reps
        session_set.weight = weight
        session_set.reps_in_reserve = reps_in_reserve
        session_set.done_at = session_set.done_at or now or timezone.now()
        session_set.save(update_fields=["reps", "weight", "reps_in_reserve", "done_at"])
        SessionExercise.objects.filter(pk=session_set.session_exercise_id, skipped=True).update(skipped=False)


def unlog_set(session_set: SessionSet) -> None:
    """Make a done set undone again; what was logged is cleared."""
    session_set.reps = session_set.weight = session_set.reps_in_reserve = session_set.done_at = None
    session_set.save(update_fields=["reps", "weight", "reps_in_reserve", "done_at"])


def add_set(session_exercise: SessionExercise) -> SessionSet:
    """One more set at the end, of the same type as the last one (working if there is none), with no target."""
    last = session_exercise.sets.order_by("-position").first()
    return SessionSet.objects.create(
        session_exercise=session_exercise,
        position=(last.position if last else 0) + 1,
        type=last.type if last else SetType.WORKING,
    )


def remove_set(session_set: SessionSet) -> None:
    """Remove a set you added and didn't do. A planned set stays (left undone it says you didn't do it)."""
    if session_set.done_at is not None:
        raise TrainingError("Undo the set first.")
    if session_set.target_reps_min is not None:
        raise TrainingError("A planned set stays: leave it undone, or skip the exercise.")
    exercise = session_set.session_exercise
    with transaction.atomic():
        session_set.delete()
        renumber(list(exercise.sets.all()))


# ---- exercises ----


def set_skipped(session_exercise: SessionExercise, skipped: bool) -> None:
    """Skip an exercise (or take the skip back). One with done sets isn't skipped: undo them first."""
    if skipped and session_exercise.sets.filter(done_at__isnull=False).exists():
        raise TrainingError("Some sets are done: undo them to skip the exercise.")
    session_exercise.skipped = skipped
    session_exercise.save(update_fields=["skipped"])


def swap_exercise(session_exercise: SessionExercise, exercise: Exercise) -> None:
    """Do `exercise` instead (the rack is taken). The sets and the link to the plan stay; last time now comes
    from the new exercise."""
    session_exercise.exercise = exercise
    session_exercise.save(update_fields=["exercise"])


def add_session_exercise(session: WorkoutSession, exercise: Exercise) -> SessionExercise:
    """An exercise the plan didn't have, at the end, with one working set to fill in."""
    with transaction.atomic():
        last = session.exercises.order_by("-position").values_list("position", flat=True).first() or 0
        added = SessionExercise.objects.create(session=session, position=last + 1, exercise=exercise)
        SessionSet.objects.create(session_exercise=added, position=1, type=SetType.WORKING)
    return added


# ---- the summary ----


@dataclass(frozen=True)
class Summary:
    """A session at a glance: sets done of the sets it has, and how it went against the plan."""

    done: int
    sets: int
    skipped: list[str]
    added: list[str]
    swapped: list[tuple[str, str]]  # (planned, done instead)
    duration: timedelta | None


def summary(session: WorkoutSession) -> Summary:
    """The summary of `session`, from the session alone (two queries). A free session (no title: it wasn't
    started from a workout) has nothing added; an exercise whose plan row was deleted since reads as added."""
    exercises = list(session.exercises.select_related("exercise", "planned__exercise"))
    counts = list(SessionSet.objects.filter(session_exercise__session=session).values_list("done_at", flat=True))
    return Summary(
        done=sum(1 for done_at in counts if done_at is not None),
        sets=len(counts),
        skipped=[e.exercise.name for e in exercises if e.skipped],
        added=[e.exercise.name for e in exercises if session.title and e.planned_id is None],
        swapped=[
            (e.planned.exercise.name, e.exercise.name)
            for e in exercises
            if e.planned is not None and e.planned.exercise_id != e.exercise_id
        ],
        duration=session.finished_at - session.started_at if session.finished_at else None,
    )
