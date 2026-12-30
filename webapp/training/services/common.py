"""What the plan and the log services share: the error they raise and keeping places dense."""

from collections.abc import Sequence

from ..models import PlannedExercise, SessionExercise, SessionSet, Workout


class TrainingError(Exception):
    """A change the rules refuse; the message is for the person."""


class Conflict(TrainingError):
    """The row changed (another tab or device, a double tap) since the page showed it."""


def renumber[T: (Workout, PlannedExercise, SessionExercise, SessionSet)](rows: Sequence[T]) -> None:
    """Give `rows` (all the children of one parent, in their new order) the places 1..n. Two passes, so no two
    rows ever share a place on the way (each parent's places are unique)."""
    if not rows:
        return
    model = type(rows[0])
    offset = max(row.position for row in rows) + len(rows) + 1
    for number, row in enumerate(rows):
        model.objects.filter(pk=row.pk).update(position=offset + number)
    for number, row in enumerate(rows, start=1):
        model.objects.filter(pk=row.pk).update(position=number)
        row.position = number
