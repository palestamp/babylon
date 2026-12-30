"""Load and recovery per muscle: plain values in and out, no database (`muscle_load.py` is the database side).

The load on a muscle is counted in sets: each done working set counts 1 for the exercise's primary muscles and a
half for its secondary ones ("fractional" sets, which best predicted growth and strength in the 2024 Pelland et
al. dose-response meta-regression). Weekly volume is those sets per calendar week; about 10-20 a week is the
range most evidence points to.

Recovery is an estimate, and says so. Each set leaves fatigue on its muscles that decays exponentially (the
fatigue half of the Banister fitness-fatigue model):

    fatigue(now) = sum of dose * exp(-(now - done_at) / tau)

where a set's dose is its role (1 or 0.5) times its effort (from reps in reserve: a set to failure leaves twice
the fatigue of one with two reps left, as failure delays recovery by a day or two). A muscle is ready once its
fatigue is down to one set's worth, which happens at `now + tau * ln(fatigue)`; sessions in a row simply add up.

Each muscle has one constant, the hours a reference session (6 sets at 2 reps in reserve) needs to recover:
multi-joint, lower-body work recovers slowest. From it, `tau = hours / ln(6)`. The constants are estimates drawn
from the studies (24-72 h, longer after failure), not measurements of you.
"""

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo

# Hours a reference session takes to recover, per muscle (keys are `models.Muscle` values; a test checks).
RECOVERY_HOURS: dict[str, float] = {
    "quads": 72,
    "hamstrings": 72,
    "glutes": 72,
    "lower_back": 72,
    "chest": 60,
    "lats": 60,
    "upper_back": 48,
    "front_delts": 48,
    "triceps": 48,
    "biceps": 36,
    "side_delts": 36,
    "rear_delts": 36,
    "forearms": 36,
    "calves": 36,
    "abs": 36,
}
REFERENCE_SETS = 6.0  # the reference session: 6 sets at 2 reps in reserve
READY_AT = 1.0  # fatigue left, in sets, below which a muscle counts as ready
SECONDARY = 0.5  # what a set counts for a secondary muscle
# Effort by reps in reserve (0 is failure, 4 is 4 or more); not recorded counts as 2.
EFFORT = {0: 2.0, 1: 1.4, 2: 1.0, 3: 0.75, 4: 0.5}
UNRECORDED_EFFORT = 1.0
LEVELS = 4  # shades of fatigue on the body map, 0 (ready) to 4


@dataclass(frozen=True)
class Dose:
    """What one done working set left on one muscle: `sets` (1, or a half for a secondary muscle) times
    `effort`."""

    muscle: str
    at: datetime
    sets: float
    effort: float = UNRECORDED_EFFORT
    week_of: datetime | None = None  # when the visit started, if that says which week it counts in (`at` if None)

    @property
    def fatigue(self) -> float:
        return self.sets * self.effort


@dataclass(frozen=True)
class MuscleState:
    muscle: str
    fatigue: float  # in sets' worth
    ready_at: datetime | None  # None: ready now
    level: int  # 0 ready .. LEVELS just after a reference session or more
    last_trained: datetime | None

    @property
    def ready(self) -> bool:
        return self.ready_at is None


def tau_hours(muscle: str) -> float:
    """The muscle's decay time constant, in hours."""
    return RECOVERY_HOURS[muscle] / math.log(REFERENCE_SETS / READY_AT)


def effort(reps_in_reserve: int | None) -> float:
    return UNRECORDED_EFFORT if reps_in_reserve is None else EFFORT[min(reps_in_reserve, max(EFFORT))]


type DoneRow = tuple[datetime | None, int | None, int] | tuple[datetime | None, int | None, int, datetime]


def doses(sets: Iterable[DoneRow], muscles: Mapping[int, Sequence[tuple[str, bool]]]) -> list[Dose]:
    """The doses of done working sets, given as (done_at, reps_in_reserve, exercise id[, visit start]), on the
    muscles of each exercise, given as (muscle, primary) pairs. An exercise without muscles leaves no load, nor a
    set not done."""
    return [
        Dose(muscle, at, 1.0 if primary else SECONDARY, effort(rir), started[0] if started else None)
        for at, rir, exercise_id, *started in sets
        if at is not None
        for muscle, primary in muscles.get(exercise_id, ())
    ]


def state(muscle: str, all_doses: Iterable[Dose], now: datetime) -> MuscleState:
    """How fatigued `muscle` is at `now`, and when it will be ready. Doses after `now` are ignored."""
    tau = tau_hours(muscle)
    fatigue = 0.0
    last: datetime | None = None
    for dose in all_doses:
        if dose.muscle != muscle or dose.at > now:
            continue
        fatigue += dose.fatigue * math.exp(-(now - dose.at).total_seconds() / 3600 / tau)
        last = dose.at if last is None or dose.at > last else last
    if fatigue <= READY_AT:
        return MuscleState(muscle, fatigue, None, 0, last)
    hours_left = tau * math.log(fatigue / READY_AT)
    level = min(LEVELS, math.ceil(LEVELS * hours_left / RECOVERY_HOURS[muscle]))
    return MuscleState(muscle, fatigue, now + timedelta(hours=hours_left), level, last)


def states(all_doses: Sequence[Dose], now: datetime) -> dict[str, MuscleState]:
    """`state` of every muscle, in `RECOVERY_HOURS` order."""
    return {muscle: state(muscle, all_doses, now) for muscle in RECOVERY_HOURS}


def week_start(moment: datetime, tz: tzinfo) -> date:
    """The Monday of `moment`'s local week."""
    day = moment.astimezone(tz).date()
    return day - timedelta(days=day.weekday())


def weekly_sets(all_doses: Iterable[Dose], weeks: Sequence[date], tz: tzinfo) -> dict[str, dict[date, float]]:
    """Sets per muscle per local week (keyed by its Monday), for the `weeks` given; a visit counts wholly in the
    week it started. Effort doesn't change the count. Every muscle and week is present, 0 when nothing was done."""
    table = {muscle: dict.fromkeys(weeks, 0.0) for muscle in RECOVERY_HOURS}
    for dose in all_doses:
        week = week_start(dose.week_of or dose.at, tz)
        if week in table[dose.muscle]:
            table[dose.muscle][week] += dose.sets
    return table
