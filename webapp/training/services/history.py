"""The whole log, browsable: the finished sessions, and an exercise's last appearances. Read-only, the person's own;
newest first by (start, pk), and a page goes on from the last row of the one before."""

from dataclasses import dataclass
from datetime import datetime

from django.contrib.auth.models import User
from django.db.models import Count, Exists, OuterRef, Prefetch, Q

from ..models import Exercise, SessionExercise, SessionSet, WorkoutSession

SESSIONS = 20
VISITS = 5


@dataclass(frozen=True)
class Cursor:
    """Where an earlier page starts: after the row with this start time and pk (which may be gone by now)."""

    started_at: datetime
    pk: int

    def __str__(self) -> str:
        return f"{self.started_at.isoformat()}_{self.pk}"

    @classmethod
    def read(cls, text: str) -> Cursor | None:
        moment, _, pk = text.rpartition("_")
        try:
            found = cls(datetime.fromisoformat(moment), int(pk))
        except ValueError:
            return None
        return found if found.started_at.tzinfo else None


def _done_of(user: User) -> Exists:
    """Whether a session exercise (the outer row) has a done set."""
    return Exists(SessionSet.objects.of(user).filter(session_exercise=OuterRef("pk"), done_at__isnull=False))


def logged_exercises(user: User) -> list[Exercise]:
    """What the person has done at least a set of in a finished session, archived ones too."""
    done = SessionExercise.objects.of(user).filter(_done_of(user), session__finished_at__isnull=False)
    return list(Exercise.objects.filter(pk__in=done.values("exercise_id")).order_by("name"))


def sessions_page(
    user: User, before: Cursor | None = None, exercise: int | None = None
) -> tuple[list[WorkoutSession], Cursor | None]:
    """Finished sessions, each with its number of done sets (`done`), and where the earlier ones start."""
    found = WorkoutSession.objects.of(user).filter(finished_at__isnull=False)
    if exercise is not None:
        with_it = SessionExercise.objects.of(user).filter(_done_of(user), exercise_id=exercise, session=OuterRef("pk"))
        found = found.filter(Exists(with_it))
    if before is not None:
        found = found.filter(Q(started_at__lt=before.started_at) | Q(started_at=before.started_at, pk__lt=before.pk))
    rows: list[WorkoutSession] = list(
        found.annotate(done=Count("exercises__sets", filter=Q(exercises__sets__done_at__isnull=False))).order_by(
            "-started_at", "-pk"
        )[: SESSIONS + 1]
    )
    last = rows[SESSIONS - 1] if len(rows) > SESSIONS else None
    return rows[:SESSIONS], Cursor(last.started_at, last.pk) if last else None


def visits(user: User, exercise: int, before: Cursor | None = None) -> tuple[list[SessionExercise], Cursor | None]:
    """The person's appearances of an exercise in finished sessions with a done set, with every set of each."""
    found = SessionExercise.objects.of(user).filter(
        _done_of(user), exercise_id=exercise, session__finished_at__isnull=False
    )
    if before is not None:
        found = found.filter(
            Q(session__started_at__lt=before.started_at) | Q(session__started_at=before.started_at, pk__lt=before.pk)
        )
    rows = list(
        found.select_related("session", "original", "exercise")
        .prefetch_related(Prefetch("sets", queryset=SessionSet.objects.order_by("position")))
        .order_by("-session__started_at", "-pk")[: VISITS + 1]
    )
    last = rows[VISITS - 1] if len(rows) > VISITS else None
    return rows[:VISITS], Cursor(last.session.started_at, last.pk) if last else None
