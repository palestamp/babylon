"""How long a saved word is remembered: FSRS-6, answered with two buttons (forgot, or knew it).

Plain values in and out, no Django and no database (`review.py` is the database side). A word's memory is two
numbers: **stability**, the days after which it is still 90% likely to be recalled, and **difficulty**, 1 to 10, how
slowly stability grows. The chance of recall falls with the days since the last review as a power curve

    R(t) = (1 + factor * t / S) ** -w20        with the factor chosen so that R(S) = 0.9

so, aiming at 90%, the next review is S days away. Knowing a word raises S, and raises it more the nearer it had come
to being forgotten; forgetting cuts S and raises the difficulty. The constants are FSRS-6's default weights, fitted on
many people's reviews, not on this one.

Formulas: https://github.com/open-spaced-repetition/awesome-fsrs/wiki/The-Algorithm. The reference package `fsrs`
counts a day as 24 hours where we count calendar days, so it isn't used (`tests/test_memory.py` holds values from it).
Only a day's first answer changes a memory (`review.py`), so FSRS's rules for several answers in one day are left
out."""

import math
from dataclasses import dataclass

W = (
    0.212,
    1.2931,
    2.3065,
    8.2956,
    6.4133,
    0.8334,
    3.0194,
    0.001,
    1.8722,
    0.1666,
    0.796,
    1.4835,
    0.0614,
    0.2629,
    1.6483,
    0.6014,
    1.8729,
    0.5425,
    0.0912,
    0.0658,
    0.1542,
)
RETENTION = 0.9  # the chance of recall at which a word comes back
DECAY = -W[20]
FACTOR = RETENTION ** (1 / DECAY) - 1
MIN_STABILITY = 0.001
MIN_DIFFICULTY, MAX_DIFFICULTY = 1.0, 10.0
MAX_INTERVAL = 365
FORGOT, KNEW, EASY = 1, 3, 4  # FSRS's grades: the two the buttons give, and the one difficulty drifts towards


@dataclass(frozen=True)
class Memory:
    stability: float
    difficulty: float


def recall(memory: Memory, days: float) -> float:
    """The chance the word is still known `days` after its last review."""
    return math.pow(1 + FACTOR * days / memory.stability, DECAY)


def interval(memory: Memory) -> int:
    """Days until the next review: recall falls to `RETENTION` after as many days as the stability."""
    return min(max(round(memory.stability), 1), MAX_INTERVAL)


def _first_difficulty(grade: int) -> float:
    return W[4] - math.exp(W[5] * (grade - 1)) + 1


def _clamped(difficulty: float) -> float:
    return min(max(difficulty, MIN_DIFFICULTY), MAX_DIFFICULTY)


def after(memory: Memory | None, days: int, *, knew: bool) -> Memory:
    """The memory after an answer given `days` after the last one; `memory` is None at the first review."""
    grade = KNEW if knew else FORGOT
    if memory is None:
        return Memory(max(W[grade - 1], MIN_STABILITY), _clamped(_first_difficulty(grade)))
    stability, difficulty = memory.stability, memory.difficulty
    forgotten = 1 - recall(memory, days)
    if knew:
        growth = math.exp(W[8]) * (11 - difficulty) * stability ** -W[9] * (math.exp(W[10] * forgotten) - 1)
        new_stability = stability * (1 + growth)
    else:
        relearnt = W[11] * difficulty ** -W[12] * ((stability + 1) ** W[13] - 1) * math.exp(W[14] * forgotten)
        new_stability = min(relearnt, stability / math.exp(W[17] * W[18]))  # never more than before
    # harder after forgetting, less the nearer to the top; and drifting back towards an easy word's
    damped = difficulty - W[6] * (grade - KNEW) * (MAX_DIFFICULTY - difficulty) / 9
    new_difficulty = W[7] * _first_difficulty(EASY) + (1 - W[7]) * damped
    return Memory(max(new_stability, MIN_STABILITY), _clamped(new_difficulty))
