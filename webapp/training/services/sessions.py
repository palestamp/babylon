"""A gym visit: starting it (from a workout it copies the workout), logging sets, deviating from the plan
(skip, swap, add) and finishing it. Nothing here ever writes to the plan. A finished session can still be
corrected: every change below works on an open or a finished session."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from ..models import Exercise, SessionExercise, SessionSet, SetType, Workout, WorkoutSession
from .common import Conflict, TrainingError, renumber

__all__ = [
    "Conflict",
    "Progress",
    "Summary",
    "TrainingError",
    "add_session_exercise",
    "add_set",
    "change_end",
    "check_swappable",
    "delete_session",
    "discard_empty",
    "finish_session",
    "left_open",
    "has_done_sets",
    "log_set",
    "next_set",
    "open_session",
    "origin",
    "progress",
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
        planned = list(workout.exercises.select_related("exercise").prefetch_related("sets"))
        exercises = SessionExercise.objects.bulk_create(
            SessionExercise(
                session=session,
                position=place,
                exercise_id=item.exercise_id,
                planned=item,
                original_id=item.exercise_id,
                load=item.exercise.convention,
            )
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


# this long without a set and an open session was forgotten rather than still going
LEFT_OPEN = timedelta(hours=3)


def left_open(started: datetime, last_set: datetime | None, now: datetime | None = None) -> bool:
    return (now or timezone.now()) - (last_set or started) >= LEFT_OPEN


def _end(session: WorkoutSession, ended: datetime, now: datetime) -> datetime:
    """A chosen end time, checked (to the minute, as a page sends it)."""
    if not session.started_at.replace(second=0, microsecond=0) <= ended <= now:
        raise TrainingError("A session ends after it starts, and not later than now.")
    return max(ended, session.started_at)


def finish_session(session: WorkoutSession, now: datetime | None = None, *, ended: datetime | None = None) -> None:
    """End the visit, now or when it `ended`. Sets left undone stay in it: they are what was planned and not done."""
    now = now or timezone.now()
    with transaction.atomic():
        if not WorkoutSession.objects.filter(pk=session.pk, finished_at__isnull=True).exists():
            raise TrainingError("This session is already finished.")
        session.finished_at = _end(session, ended, now) if ended else max(now, session.started_at)
        session.save(update_fields=["finished_at"])


def change_end(session: WorkoutSession, ended: datetime, now: datetime | None = None) -> None:
    """Correct when a finished session ended."""
    with transaction.atomic():
        if not WorkoutSession.objects.filter(pk=session.pk, finished_at__isnull=False).exists():
            raise TrainingError("Finish the session first.")
        session.finished_at = _end(session, ended, now or timezone.now())
        session.save(update_fields=["finished_at"])


def has_done_sets(session: WorkoutSession) -> bool:
    return SessionSet.objects.filter(session_exercise__session=session, done_at__isnull=False).exists()


def discard_empty(session: WorkoutSession) -> None:
    """Delete a session with nothing done, as offered for an accidental start: one with a set by now stays."""
    with transaction.atomic():
        if has_done_sets(session):
            raise TrainingError("Sets have been done in this session since, so it stays.")
        session.delete()


def delete_session(session: WorkoutSession) -> None:
    """Delete a session and everything logged in it, open or finished (one started by mistake, say). Its sets
    leave the last-time hints, the muscle load and the rotation with it; nothing in the plan changes."""
    session.delete()


# ---- sets ----
#
# A page can be behind: another tab or device, a second tap. So every change reads the row again inside its
# transaction (SQLite's are IMMEDIATE, so nothing is written in between) and judges that, not what was passed in.


def _set(session_set: SessionSet) -> SessionSet:
    current = SessionSet.objects.select_related("session_exercise__session").filter(pk=session_set.pk).first()
    if current is None:
        raise Conflict("That set has been removed since this page was shown.")
    return current


def _item(session_exercise: SessionExercise) -> SessionExercise:
    current = SessionExercise.objects.filter(pk=session_exercise.pk).first()
    if current is None:
        raise Conflict("That exercise has been removed since this page was shown.")
    return current


def log_set(
    session_set: SessionSet,
    reps: int,
    weight: Decimal | None,
    now: datetime | None = None,
    *,
    reps_in_reserve: int | None = None,
    shown_exercise: int | None = None,
) -> bool:
    """Record what you did in this set (again, to correct it). What `weight` means is the session
    exercise's `load`; for a bodyweight exercise None is none; `reps_in_reserve` is how hard it was (0 failure, 4 four or more), None if not said.
    Logging a set of a skipped exercise means you did it after all. `shown_exercise` is the pk of the exercise the
    numbers were typed under: a swap since then refuses them. Returns whether the set was only now done, not corrected."""
    with transaction.atomic():
        current = _set(session_set)
        if shown_exercise is not None and current.session_exercise.exercise_id != shown_exercise:
            raise Conflict("This exercise was swapped since this page was shown: check the set and log it again.")
        session_set.reps = reps
        session_set.weight = weight
        session_set.reps_in_reserve = reps_in_reserve
        # a set filled in after the visit was lifted during it: its end is the nearest we know
        finished = current.session_exercise.session.finished_at
        session_set.done_at = current.done_at or finished or now or timezone.now()
        session_set.save(update_fields=["reps", "weight", "reps_in_reserve", "done_at"])
        SessionExercise.objects.filter(pk=current.session_exercise_id, skipped=True).update(skipped=False)
    return current.done_at is None


def unlog_set(session_set: SessionSet) -> None:
    """Make a done set undone again; what was logged is cleared."""
    with transaction.atomic():
        _set(session_set)
        session_set.reps = session_set.weight = session_set.reps_in_reserve = session_set.done_at = None
        session_set.save(update_fields=["reps", "weight", "reps_in_reserve", "done_at"])


def add_set(session_exercise: SessionExercise) -> SessionSet:
    """One more set at the end, of the same type as the last one (working if there is none), with no target."""
    with transaction.atomic():
        item = _item(session_exercise)
        last = item.sets.order_by("-position").first()
        return SessionSet.objects.create(
            session_exercise=item,
            position=(last.position if last else 0) + 1,
            type=last.type if last else SetType.WORKING,
        )


def remove_set(session_set: SessionSet) -> None:
    """Remove a set you added and didn't do. A planned set stays (left undone it says you didn't do it)."""
    with transaction.atomic():
        current = _set(session_set)
        if current.done_at is not None:
            raise TrainingError("Undo the set first.")
        if current.target_reps_min is not None:
            raise TrainingError("A planned set stays: leave it undone, or skip the exercise.")
        exercise = current.session_exercise
        current.delete()
        renumber(list(exercise.sets.all()))


# ---- exercises ----


def _has_done_sets(item: SessionExercise) -> bool:
    return item.sets.filter(done_at__isnull=False).exists()


def set_skipped(session_exercise: SessionExercise, skipped: bool) -> None:
    """Skip an exercise (or take the skip back). One with done sets isn't skipped: undo them first."""
    with transaction.atomic():
        if skipped and _has_done_sets(_item(session_exercise)):
            raise TrainingError("Some sets are done: undo them to skip the exercise.")
        session_exercise.skipped = skipped
        session_exercise.save(update_fields=["skipped"])


def check_swappable(session_exercise: SessionExercise) -> None:
    """Refuse a swap once a set is done: what was lifted would count for another exercise."""
    if _has_done_sets(session_exercise):
        raise TrainingError("Some sets are done: add an exercise for the rest, or undo them to swap.")


def swap_exercise(session_exercise: SessionExercise, exercise: Exercise) -> None:
    """Do `exercise` instead (the rack is taken). The sets and the link to the plan stay; last time now comes
    from the new exercise."""
    with transaction.atomic():
        check_swappable(_item(session_exercise))
        session_exercise.exercise = exercise
        session_exercise.load = exercise.convention
        session_exercise.save(update_fields=["exercise", "load"])


def add_session_exercise(session: WorkoutSession, exercise: Exercise) -> SessionExercise:
    """An exercise the plan didn't have, at the end, with one working set to fill in."""
    with transaction.atomic():
        last = session.exercises.order_by("-position").values_list("position", flat=True).first() or 0
        added = SessionExercise.objects.create(
            session=session, position=last + 1, exercise=exercise, load=exercise.convention
        )
        SessionSet.objects.create(session_exercise=added, position=1, type=SetType.WORKING)
    return added


# ---- the summary ----


@dataclass(frozen=True)
class Progress:
    item: SessionExercise
    done: int
    sets: int


def progress(session: WorkoutSession) -> list[Progress]:
    """Sets done of each exercise that isn't skipped, in order (one query)."""
    items = (
        SessionExercise.objects.filter(session=session, skipped=False)
        .select_related("exercise")
        .annotate(total=Count("sets"), done=Count("sets", filter=Q(sets__done_at__isnull=False)))
        .order_by("position")
    )
    return [Progress(item, item.done, item.total) for item in items]


def next_set(session: WorkoutSession) -> SessionSet | None:
    """The first set still to do, in the session's order."""
    sets = SessionSet.objects.filter(
        session_exercise__session=session, session_exercise__skipped=False, done_at__isnull=True
    )
    return sets.order_by("session_exercise__position", "position").first()


@dataclass(frozen=True)
class Summary:
    """A session at a glance: sets done of the sets it has (a skipped exercise's don't count), and how it went against
    the plan."""

    done: int
    sets: int
    skipped: list[str]
    added: list[str]
    swapped: list[tuple[str, str]]  # (planned, done instead)
    duration: timedelta | None


def origin(item: SessionExercise, planned_sets: bool) -> tuple[bool, str]:
    """Where an exercise of a session came from: whether it was added in the gym, and what it was done instead of
    ("" if nothing). `planned_sets`: some set of it has a reps target, which only the plan gives. A session from before
    `original` was kept, whose plan row is gone, says neither. A free session (no title) has nothing added."""
    if item.original is None:
        return bool(item.session.title) and item.planned_id is None and not planned_sets, ""
    return False, item.original.name if item.original_id != item.exercise_id else ""


def summary(session: WorkoutSession) -> Summary:
    """The summary of `session`, from the session alone (two queries)."""
    exercises = list(session.exercises.select_related("exercise", "original"))
    sets = list(
        SessionSet.objects.filter(session_exercise__session=session).values_list(
            "done_at", "session_exercise_id", "target_reps_min"
        )
    )
    planned = {item for _, item, target in sets if target is not None}
    for item in exercises:
        item.session = session
    origins = [(item.exercise.name, origin(item, item.pk in planned)) for item in exercises]
    skipped = {item.pk for item in exercises if item.skipped}
    return Summary(
        done=sum(1 for done_at, _, _ in sets if done_at is not None),
        sets=sum(1 for _, item, _ in sets if item not in skipped),
        skipped=[e.exercise.name for e in exercises if e.skipped],
        added=[name for name, (added, _) in origins if added],
        swapped=[(before, name) for name, (_, before) in origins if before],
        duration=session.finished_at - session.started_at if session.finished_at else None,
    )
