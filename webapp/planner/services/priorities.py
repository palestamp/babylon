"""Priority levels: the series as rows, one row per priority level, several series on the same level.

Levels are kept dense: after every change the rows are renumbered so the lowest row is 1 and the top row is the
number of rows. Only the order of the rows matters to the planner."""

from django.db import transaction

from ..models import Series
from .scheduler import replan


def levels() -> list[list[Series]]:
    """The rows, highest priority first. Within a row the older series comes first (it wins a tie)."""
    rows: dict[int, list[Series]] = {}
    for series in Series.objects.order_by("created_at", "pk"):
        rows.setdefault(series.priority, []).append(series)
    return [rows[priority] for priority in sorted(rows, reverse=True)]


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
    arranged: list[list[Series]] = []
    for index, row in enumerate(rows):
        if gap == index:
            arranged.append([series])
        kept = [s for s in row if s.pk != series.pk]
        if join == index:
            kept.append(series)
        if kept:
            arranged.append(kept)
    if gap == len(rows):
        arranged.append([series])
    renumber(arranged)


def renumber(rows: list[list[Series]]) -> None:
    """Give the rows the priorities N, N-1, ... 1 (top first), writing only what changed."""
    changed = []
    for index, row in enumerate(rows):
        for series in row:
            wanted = len(rows) - index
            if series.priority != wanted:
                series.priority = wanted
                changed.append(series)
    with transaction.atomic():
        if changed:
            Series.objects.bulk_update(changed, ["priority"])
        replan()
