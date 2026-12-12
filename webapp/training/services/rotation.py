"""Which workout is next: derived from what you did, nothing stored."""

from ..models import Program, Workout, WorkoutSession


def next_workout(program: Program) -> Workout | None:
    """The workout after the one of your latest finished session from `program` (by position, wrapping to the
    first): it follows what you did, so doing C instead of B makes A next. Free sessions and sessions whose
    workout was deleted don't count. The first workout if none counts yet; None for a program without workouts."""
    workouts = list(program.workouts.all())
    if not workouts:
        return None
    last = (
        WorkoutSession.objects.filter(workout__program=program, finished_at__isnull=False)
        .order_by("-started_at", "-pk")
        .values_list("workout_id", flat=True)
        .first()
    )
    ids = [workout.pk for workout in workouts]
    if last is None:
        return workouts[0]
    return workouts[(ids.index(last) + 1) % len(workouts)]
