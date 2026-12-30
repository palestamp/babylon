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


@dataclass(frozen=True)
class Overview:
    now: datetime
    weeks: list[date]  # Mondays, oldest first; the last one is this week
    rows: list[MuscleRow]  # in `Muscle` order
    has_muscles: bool  # any exercise has muscles at all


def exercise_muscles() -> dict[int, list[tuple[str, bool]]]:
    """{exercise id: [(muscle, primary), ...]} for every exercise."""
    table: dict[int, list[tuple[str, bool]]] = defaultdict(list)
    for exercise_id, muscle, role in ExerciseMuscle.objects.values_list("exercise_id", "muscle", "role"):
        table[exercise_id].append((muscle, role == ExerciseMuscle.Role.PRIMARY))
    return table


def doses(user: User, since: datetime, muscles: dict[int, list[tuple[str, bool]]]) -> list[recovery.Dose]:
    """The doses of every working set `user` did since `since`."""
    visit = "session_exercise__session__"
    sets = (
        SessionSet.objects.of(user)
        .filter(done_at__gte=since, type=SetType.WORKING)
        .values_list(
            "done_at", "reps_in_reserve", "session_exercise__exercise_id", f"{visit}started_at", f"{visit}finished_at"
        )
    )
    # a set ticked after its visit was finished (a late correction, before these were stamped with the finish) was
    # lifted no later than that
    return recovery.doses(
        [
            (min(done, finished) if finished else done, rir, exercise, started)
            for done, rir, exercise, started, finished in sets
        ],
        muscles,
    )


def overview(user: User, now: datetime | None = None) -> Overview:
    """`user`'s muscles page: each muscle's recovery, this week's and last week's sets, and its last 8 weeks."""
    now = now or timezone.now()
    tz = timezone.get_current_timezone()
    this_monday = recovery.week_start(now, tz)
    weeks = [this_monday - timedelta(weeks=n) for n in range(HISTORY_WEEKS - 1, -1, -1)]
    first = timezone.make_aware(datetime.combine(weeks[0], datetime.min.time()), tz)
    muscles = exercise_muscles()
    window = doses(user, min(first, now - RECOVERY_WINDOW), muscles)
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
        )
        for m in Muscle.values
    ]
    return Overview(now=now, weeks=weeks, rows=rows, has_muscles=bool(muscles))


@dataclass(frozen=True)
class Readiness:
    """A workout's muscles that are still recovering (primary or secondary), soonest ready first."""

    recovering: list[tuple[str, datetime]]  # (label, ready at)
    has_muscles: bool


def readiness(user: User, workouts: list[Workout], now: datetime | None = None) -> dict[int, Readiness]:
    """{workout id: Readiness} by `user`'s log. The workouts' planned exercises (with their exercise) must be
    prefetched."""
    now = now or timezone.now()
    muscles = exercise_muscles()
    states = recovery.states(doses(user, now - RECOVERY_WINDOW, muscles), now)
    labels = dict(Muscle.choices)
    result = {}
    for workout in workouts:
        worked = {m for item in workout.exercises.all() for m, _ in muscles.get(item.exercise_id, ())}
        recovering: list[tuple[datetime, str]] = []
        for m in worked:
            ready_at = states[m].ready_at
            if ready_at is not None:
                recovering.append((ready_at, labels[m]))
        result[workout.pk] = Readiness([(label, at) for at, label in sorted(recovering)], bool(worked))
    return result
