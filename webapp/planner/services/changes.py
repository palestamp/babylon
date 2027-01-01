"""What a change did to the plan, as a page tells it: the steps as they were stored before, against how they are
stored after. (The tools say it their own way, see `scheduler.describe_moves`.)"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime

from django.utils import timezone
from django.utils.formats import date_format

from ..models import Step
from ..solver import counted, day_name


@dataclass(frozen=True)
class State:
    project: str
    step: str  # "2. Ch7"
    start: datetime | None
    end: datetime | None
    late: bool
    unplaceable: bool
    done: bool


@dataclass(frozen=True)
class Row:
    """A step that moved, or has trouble it didn't have."""

    project: str
    step: str
    before: str
    after: str
    moved: bool
    trouble: str  # "now late", "now unscheduled", or ""
    to_day: date | None = None  # a step that moved to another day: which


def states() -> dict[int, State]:
    """Every step as it is stored (one query)."""
    fields = ("pk", "series__title", "position", "title", "start", "end", "late", "unplaceable", "done_at")
    return {
        pk: State(project, f"{position}. {title}", start, end, late, unplaceable, done is not None)
        for pk, project, position, title, start, end, late, unplaceable, done in Step.objects.values_list(*fields)
    }


def _when(moment: datetime) -> str:
    return date_format(timezone.localtime(moment), "D j M, H:i")


def _where(state: State) -> str:
    return _when(state.start) if state.start is not None else "Unscheduled"


def _other_day(old: State | None, new: State) -> date | None:
    if old is None or old.start is None or new.start is None:
        return None
    day = timezone.localdate(new.start)
    return day if day != timezone.localdate(old.start) else None


def compare(before: Mapping[int, State], after: Mapping[int, State]) -> list[Row]:
    """Each step once, by where it is now. A new step hasn't moved, and one just ticked off isn't news."""
    found: list[tuple[datetime | None, Row]] = []
    for pk, new in after.items():
        old = before.get(pk)
        if new.done and not (old and old.done):
            continue
        moved = old is not None and old.start != new.start
        trouble = ""
        if new.unplaceable and not (old and old.unplaceable):
            trouble = "now unscheduled"
        elif new.late and not new.unplaceable and not (old and old.late):
            trouble = "now late"
        if not moved and not trouble:
            continue
        where = _where(new)
        if trouble and not moved and new.end is not None:
            where += f", ends {_when(new.end)}"  # the start says nothing: it is the end that got late
        row = Row(new.project, new.step, _where(old) if old else "New", where, moved, trouble, _other_day(old, new))
        found.append((new.start, row))
    return [row for _, row in sorted(found, key=lambda item: (item[0] is None, item[0] or datetime.min, item[1].step))]


def headline(rows: list[Row]) -> list[str]:
    """ "3 steps rescheduled" ("2 steps moved to Tuesday" when all went to one other day), "1 step now late": what there
    is of these."""
    moved = [row for row in rows if row.moved]
    days = {row.to_day for row in moved}
    day = days.pop() if len(days) == 1 else None
    how = f"moved to {day_name(day, timezone.localdate())}" if day is not None else "rescheduled"
    said = [f"{counted(len(moved), 'step')} {how}"] if moved else []
    for trouble in ("now late", "now unscheduled"):
        count = sum(row.trouble == trouble for row in rows)
        if count:
            said.append(f"{counted(count, 'step')} {trouble}")
    return said
