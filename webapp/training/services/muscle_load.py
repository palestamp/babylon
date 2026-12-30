"""Load and recovery per muscle, read from the log (`recovery.py` does the arithmetic).

The log is what you did: a set counts for the exercise it was done with (`SessionExercise.exercise`, after a
swap), only once it is done, and only as a working set. Two queries, whatever the history: the done sets of the
window and every exercise's muscles."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from django.contrib.auth.models import User
from django.utils import timezone

from ..models import ExerciseMuscle, Muscle, SessionSet, SetType, Workout
from . import recovery

HISTORY_WEEKS = 8
# the decay is negligible after this: a dose older than the window can't keep a muscle from being ready
RECOVERY_WINDOW = timedelta(days=21)
WEEKLY_RANGE = (10, 20)  # sets per muscle per week most evidence points to


@dataclass(frozen=True)
class MuscleRow:
    muscle: str
    label: str
    state: recovery.MuscleState
    this_week: float
    last_week: float
    history: list[float]  # one per week of `Overview.weeks`, oldest first
    recent: bool  # a working set of the recovery window: without one there is nothing to estimate from


@dataclass(frozen=True)
class Overview:
    now: datetime
    weeks: list[date]  # Mondays, oldest first; the last one is this week
    rows: list[MuscleRow]  # in `Muscle` order
    has_muscles: bool  # any exercise has muscles at all
    logged: bool  # any working set of theirs in the recovery window
    unmapped: list[tuple[int, str]]  # (pk, name) of exercises in them that no muscle is known for
    unrated: int  # how many of the rest have no reps in reserve


def exercise_muscles() -> dict[int, list[tuple[str, bool]]]:
    """{exercise id: [(muscle, primary), ...]} for every exercise."""
    table: dict[int, list[tuple[str, bool]]] = defaultdict(list)
    for exercise_id, muscle, role in ExerciseMuscle.objects.values_list("exercise_id", "muscle", "role"):
        table[exercise_id].append((muscle, role == ExerciseMuscle.Role.PRIMARY))
    return table


@dataclass(frozen=True)
class Done:
    """One done working set, as far as load goes."""

    at: datetime
    reps_in_reserve: int | None
    exercise: int
    name: str
    started: datetime


def done_sets(user: User, since: datetime) -> list[Done]:
    """Every working set `user` did since `since`."""
    visit = "session_exercise__session__"
    exercise = "session_exercise__exercise"
    sets = (
        SessionSet.objects.of(user)
        .filter(done_at__gte=since, type=SetType.WORKING)
        .values_list(
            "done_at",
            "reps_in_reserve",
            f"{exercise}_id",
            f"{exercise}__name",
            f"{visit}started_at",
            f"{visit}finished_at",
        )
    )
    # a set ticked after its visit was finished (a late correction, before these were stamped with the finish) was
    # lifted no later than that
    return [
        Done(min(done, finished) if finished else done, rir, pk, name, started)
        for done, rir, pk, name, started, finished in sets
    ]


def doses(sets: list[Done], muscles: dict[int, list[tuple[str, bool]]]) -> list[recovery.Dose]:
    return recovery.doses([(s.at, s.reps_in_reserve, s.exercise, s.started) for s in sets], muscles)


def overview(user: User, now: datetime | None = None) -> Overview:
    """`user`'s muscles page: each muscle's recovery, this week's and last week's sets, and its last 8 weeks."""
    now = now or timezone.now()
    tz = timezone.get_current_timezone()
    this_monday = recovery.week_start(now, tz)
    weeks = [this_monday - timedelta(weeks=n) for n in range(HISTORY_WEEKS - 1, -1, -1)]
    first = timezone.make_aware(datetime.combine(weeks[0], datetime.min.time()), tz)
    muscles = exercise_muscles()
    sets = done_sets(user, min(first, now - RECOVERY_WINDOW))
    window = doses(sets, muscles)
    recent = [s for s in sets if s.at >= now - RECOVERY_WINDOW]
    states = recovery.states(window, now)
    weekly = recovery.weekly_sets(window, weeks, tz)
    labels = dict(Muscle.choices)
    rows = [
        MuscleRow(
            muscle=m,
            label=labels[m],
            state=states[m],
            this_week=weekly[m][weeks[-1]],
            last_week=weekly[m][weeks[-2]],
            history=[weekly[m][week] for week in weeks],
            recent=(last := states[m].last_trained) is not None and last >= now - RECOVERY_WINDOW,
        )
        for m in Muscle.values
    ]
    return Overview(
        now=now,
        weeks=weeks,
        rows=rows,
        has_muscles=bool(muscles),
        logged=bool(recent),
        unmapped=sorted({(s.exercise, s.name) for s in recent if s.exercise not in muscles}, key=lambda e: e[1]),
        unrated=sum(1 for s in recent if s.reps_in_reserve is None and s.exercise in muscles),
    )


@dataclass(frozen=True)
class Readiness:
    """What the log can say about a workout's muscles (primary or secondary)."""

    recovering: list[tuple[str, datetime]]  # (label, ready at), soonest first
    unknown: list[str]  # labels of muscles without a recent set
    worked: int  # how many muscles its mapped exercises work
    exercises: int
    unmapped: list[tuple[int, str]]  # (pk, name) of its exercises no muscle is known for

    @property
    def mapped(self) -> int:
        return self.exercises - len(self.unmapped)


def readiness(user: User, workouts: list[Workout], now: datetime | None = None) -> dict[int, Readiness]:
    """{workout id: Readiness} by `user`'s log. The workouts' planned exercises (with their exercise) must be
    prefetched."""
    now = now or timezone.now()
    muscles = exercise_muscles()
    states = recovery.states(doses(done_sets(user, now - RECOVERY_WINDOW), muscles), now)
    labels = dict(Muscle.choices)
    result = {}
    for workout in workouts:
        planned = list(workout.exercises.all())
        worked = {m for item in planned for m, _ in muscles.get(item.exercise_id, ())}
        recovering: list[tuple[datetime, str]] = []
        for m in worked:
            ready_at = states[m].ready_at
            if ready_at is not None:
                recovering.append((ready_at, labels[m]))
        result[workout.pk] = Readiness(
            recovering=[(label, at) for at, label in sorted(recovering)],
            unknown=[labels[m] for m in Muscle.values if m in worked and states[m].last_trained is None],
            worked=len(worked),
            exercises=len(planned),
            unmapped=sorted(
                {(i.exercise_id, i.exercise.name) for i in planned if i.exercise_id not in muscles}, key=lambda e: e[1]
            ),
        )
    return result
