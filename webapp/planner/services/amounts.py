"""Work counted in something else than minutes (`Step.amount` of `Step.unit`, like 100 pages): how much is left, and how
many minutes some of it stands for. The planner itself only knows minutes."""

from collections.abc import Iterable
from dataclasses import dataclass

from ..models import Step, StepPart
from ..solver import in_minutes


def _share(whole: int, part: int, of: int) -> int:
    """`part`/`of` of `whole`, rounded half up (as the week dialog's script does)."""
    return (2 * whole * part + of) // (2 * of)


@dataclass(frozen=True)
class Left:
    """What is left of a step, in its own unit and in minutes."""

    amount: int
    minutes: int
    unit: str

    def minutes_for(self, amount: int) -> int:
        return _share(self.minutes, amount, self.amount)

    def amount_for(self, minutes: int) -> int:
        """What finishing `minutes`, but not everything, stands for."""
        return min(_share(self.amount, minutes, self.minutes), self.amount - 1)


def work_left(step: Step, parts: Iterable[StepPart]) -> Left | None:
    """What is left of an open step after its finished `parts` (None: it is counted in minutes only). So the minutes of
    some pages follow from what is left of both, also after you changed the step's length on the way. A part finished
    before the step had this unit counts by its time."""
    if step.amount is None:
        return None
    finished = longest = amount = 0
    for part in parts:
        minutes = in_minutes(part.length)
        if part.done_at is None:
            longest = max(longest, minutes)  # a pinned part can be longer than what its step has left
            continue
        finished += minutes
        amount += _share(step.amount, minutes, step.duration_minutes or 1) if part.amount is None else part.amount
    return Left(max(step.amount - amount, 1), max(step.duration_minutes - finished, longest, 1), step.unit)
