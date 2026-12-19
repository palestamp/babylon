from datetime import UTC, datetime, timedelta
from decimal import Decimal

from django.contrib.auth.models import Permission, User

from training.models import (
    Exercise,
    PlannedExercise,
    PlannedSet,
    Program,
    SessionExercise,
    SessionSet,
    SetType,
    Workout,
    WorkoutSession,
)
from training.services.sessions import finish_session, start_session

MONDAY = datetime(2026, 12, 14, 18, tzinfo=UTC)

# (type, reps_min, reps_max)
PlannedSetSpec = tuple[SetType, int, int]
WARMUP_10: PlannedSetSpec = (SetType.WARMUP, 10, 10)
WORK_6_8: PlannedSetSpec = (SetType.WORKING, 6, 8)


def lifter(username: str = "lifter") -> User:
    """The person the tests train as, unless they say whose data it is (another `username` is someone else); every
    one of them may open training and change the catalogue, as the owner does (`test_roles` tries the tenant)."""
    user, created = User.objects.get_or_create(username=username)
    if created:
        codenames = ("open_training", "add_exercise", "change_exercise", "delete_exercise")
        user.user_permissions.add(
            *Permission.objects.filter(content_type__app_label="training", codename__in=codenames)
        )
    return user


def day(offset: int) -> datetime:
    """18:00 UTC, `offset` days after Monday 14 December 2026."""
    return MONDAY + timedelta(days=offset)


def make_exercise(name: str, kind: Exercise.Kind = Exercise.Kind.WEIGHTED) -> Exercise:
    return Exercise.objects.create(name=name, kind=kind)


def make_program(name: str = "Upper/Lower", *, active: bool = True, user: User | None = None) -> Program:
    return Program.objects.create(user=user or lifter(), name=name, active=active)


def make_workout(
    program: Program, name: str, plan: list[tuple[Exercise, list[PlannedSetSpec]]] | None = None
) -> Workout:
    """A workout appended to `program`'s rotation, with `plan`: exercises in order, each with its sets."""
    workout = Workout.objects.create(program=program, position=program.workouts.count() + 1, name=name)
    for place, (exercise, sets) in enumerate(plan or [], start=1):
        planned = PlannedExercise.objects.create(workout=workout, position=place, exercise=exercise)
        for set_place, (set_type, reps_min, reps_max) in enumerate(sets, start=1):
            PlannedSet.objects.create(
                planned_exercise=planned, position=set_place, type=set_type, reps_min=reps_min, reps_max=reps_max
            )
    return workout


def do(session_set: SessionSet, reps: int, weight: str | None, when: datetime | None = None) -> None:
    session_set.reps = reps
    session_set.weight = Decimal(weight) if weight is not None else None
    session_set.done_at = when or session_set.session_exercise.session.started_at
    session_set.save()


def add_exercise(session: WorkoutSession, exercise: Exercise, sets: int = 0) -> SessionExercise:
    """An exercise added in the gym: no planned link, sets without targets."""
    added = SessionExercise.objects.create(session=session, position=session.exercises.count() + 1, exercise=exercise)
    for place in range(1, sets + 1):
        SessionSet.objects.create(session_exercise=added, position=place)
    return added


def train(
    workout: Workout | None,
    when: datetime,
    done: dict[Exercise, list[tuple[int, str | None]]],
    user: User | None = None,
) -> WorkoutSession:
    """A finished session of `workout` at `when` (by the workout's owner; without one, `user` or the lifter): the
    listed exercises' first sets done as (reps, weight); sets beyond the plan are added; exercises not in the plan
    are added."""
    owner = workout.program.user if workout else user or lifter()
    session = start_session(owner, workout, now=when)
    for exercise, results in done.items():
        if not session.exercises.filter(exercise=exercise).exists():
            add_exercise(session, exercise)
        copy = session.exercises.get(exercise=exercise)
        sets = list(copy.sets.all())
        for place, (reps, weight) in enumerate(results, start=1):
            if place > len(sets):
                sets.append(SessionSet.objects.create(session_exercise=copy, position=place))
            do(sets[place - 1], reps, weight, when)
    finish_session(session, now=when + timedelta(hours=1))
    return session
