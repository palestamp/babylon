"""How much a plan works each muscle: a workout's planned working sets, counted like the log (`recovery.SECONDARY`:
1 for a primary muscle, 0.5 for a secondary one), and a program's as the sum over one pass through its rotation.
Warm-ups count nothing; weight isn't planned, so this is sets, not load. Two queries for every workout at once."""

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from django.contrib.auth.models import User
from django.db.models import Count

from ..models import Muscle, PlannedSet, SetType
from . import body_map, recovery
from .muscle_load import exercise_muscles


@dataclass(frozen=True)
class Scale:
    """How sets are shaded: `bands` are the upper bounds of levels 1, 2 and 3 (more is level 4), `labels` name the
    four levels in the legend, `unit` says what is counted."""

    bands: tuple[float, float, float]
    labels: tuple[str, str, str, str]
    unit: str


# A session: up to the reference session's 6 sets (`recovery.REFERENCE_SETS`) and beyond. A rotation, usually about
# a week: the weekly grid's bands (sets come in halves, so 4.5 is the last count under 5).
SESSION = Scale((2.0, 4.0, float(recovery.REFERENCE_SETS)), ("up to 2", "up to 4", "up to 6", "more"), "sets a session")
ROTATION = Scale((4.5, 9.5, 20.0), ("under 5", "5 to 9½", "10 to 20", "over 20"), "sets a rotation")
TOP = 5  # muscles named in the summary

Sets = dict[str, float]  # {muscle: fractional sets}


@dataclass(frozen=True)
class Involvement:
    sets: Sets  # only muscles with sets
    figures: list[body_map.Figure]
    top: list[tuple[str, float]]  # (label, sets), most first
    scale: Scale

    @property
    def legend(self) -> list[tuple[int, str]]:
        return list(enumerate(self.scale.labels, start=1))

    @property
    def empty(self) -> bool:
        return not self.sets


def workout_sets(user: User, workout_ids: Iterable[int] | None = None) -> dict[int, Sets]:
    """{workout id: {muscle: sets}} for the given workouts of `user`'s (all theirs when None); a workout with no
    sets is absent."""
    working = PlannedSet.objects.of(user).filter(type=SetType.WORKING)
    if workout_ids is not None:
        working = working.filter(planned_exercise__workout_id__in=list(workout_ids))
    counts = working.values_list("planned_exercise__workout_id", "planned_exercise__exercise_id").annotate(
        n=Count("id")
    )
    muscles = exercise_muscles()
    table: dict[int, Sets] = defaultdict(lambda: defaultdict(float))
    for workout_id, exercise_id, n in counts:
        for muscle, primary in muscles.get(exercise_id, ()):
            table[workout_id][muscle] += n * (1.0 if primary else recovery.SECONDARY)
    return {pk: dict(sets) for pk, sets in table.items()}


def total(parts: Iterable[Mapping[str, float]]) -> Sets:
    """The sum of several workouts' sets."""
    summed: Sets = defaultdict(float)
    for part in parts:
        for muscle, count in part.items():
            summed[muscle] += count
    return dict(summed)


def level(count: float, scale: Scale) -> int:
    """0 for nothing, then 1-4 by the scale's bands."""
    if count <= 0:
        return 0
    return 1 + sum(count > bound for bound in scale.bands)


def involvement(sets: Mapping[str, float], scale: Scale, body: str) -> Involvement:
    """The map (of `body`'s drawing) and the summary of `sets`, shaded on `scale`."""
    labels = dict(Muscle.choices)
    sets = {m: count for m, count in sets.items() if count > 0}
    levels = {m: level(count, scale) for m, count in sets.items()}
    titles = {m: f"{labels[m].capitalize()}: {count:g} set{'' if count == 1 else 's'}" for m, count in sets.items()}
    ranked = sorted(sets.items(), key=lambda item: (-item[1], Muscle.values.index(item[0])))
    return Involvement(
        sets=dict(sets),
        figures=body_map.figures(body, levels, titles),
        top=[(labels[m], count) for m, count in ranked[:TOP]],
        scale=scale,
    )
