"""Priority levels: the series as rows, one row per priority level, several series on the same level.

Levels are kept dense: after every change the rows are renumbered so the lowest row is 1 and the top row is the
number of rows. Only the order of the rows matters to the planner."""

from itertools import groupby
from operator import attrgetter

from django.db import transaction
from django.db.models import Q

from ..models import Series
from .scheduler import replan


def levels() -> list[list[Series]]:
    """The rows, highest priority first. Within a row the older series comes first (it wins a tie). Time of a label
    competes with nothing, so it isn't among them."""
    label_time = Q(label__isnull=False) & ~Q(kind=Series.Kind.CHAIN)
    by_row = Series.objects.exclude(label_time).order_by("-priority", "created_at", "pk")
    return [list(row) for _, row in groupby(by_row, key=attrgetter("priority"))]


def place(series: Series, join: int | None = None, gap: int | None = None) -> None:
    """Move `series` onto row `join` (counted from the top), or into a new row at position `gap` (0 is above the
    top row, the number of rows is below the bottom one). Re-numbers the levels and re-plans."""
    rows = levels()
    if (join is None) == (gap is None):
        raise ValueError("give either a row to join or a gap to open")
    if join is not None and not 0 <= join < len(rows):
        raise ValueError("no such row")
    if gap is not None and not 0 <= gap <= len(rows):
        raise ValueError("no such gap")
    rows = [[s for s in row if s.pk != series.pk] for row in rows]
    if join is not None:
        rows[join].append(series)
    elif gap is not None:
        rows.insert(gap, [series])
    renumber([row for row in rows if row])


def renumber(rows: list[list[Series]]) -> None:
    """Give the rows the priorities N, N-1, ... 1 (top first), writing only what changed."""
    changed = []
    for wanted, row in enumerate(reversed(rows), start=1):
        for series in row:
            if series.priority != wanted:
                series.priority = wanted
                changed.append(series)
    with transaction.atomic():
        if changed:
            Series.objects.bulk_update(changed, ["priority"])
        replan()
