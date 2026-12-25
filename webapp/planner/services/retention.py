"""Forget the past: what ended more than `history_days` ago (a setting; 0 keeps everything) is deleted.

Nothing past changes, so keeping it only makes every undo snapshot (`history.capture`) bigger. Deleted:

* completed chains: every step finished, the last one before the cutoff. A chain in progress is never
  touched, not even its old finished steps;
* single events, and recurring ones whose last start (`until`) has passed, with everything of theirs;
* the changed occurrences (`Skip`) of the recurring events that go on;
* the past days' own budgets (`DayBudget`);
* undo snapshots older than that (undoing them would bring the old rows back).

Retimes stay: a "this and following" change still applies to the occurrences after the cutoff.
Run daily by the background worker (`planner/tasks.py`), or by hand with `manage.py purge_planner`."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import groupby

from django.db import transaction
from django.utils import timezone

from ..models import DayBudget, Revision, Series, Skip, Step, StepPart
from . import config
from .scheduler import replan


@dataclass(frozen=True)
class Purged:
    series: int = 0
    occurrences: int = 0
    revisions: int = 0
    days: int = 0

    def __str__(self) -> str:
        return (
            f"Deleted {self.series} series, {self.occurrences} changed occurrence(s), "
            f"{self.days} day budget(s) and {self.revisions} undo snapshot(s)."
        )


def cutoff(now: datetime | None = None) -> datetime | None:
    """The moment before which things are forgotten, or None when history is kept."""
    days = config.values()["history_days"]
    return None if days <= 0 else (now or timezone.now()) - timedelta(days=days)


def _ended(step: Step, parts: list[StepPart]) -> datetime | None:
    """When a finished step ended: its last part, else the span it was planned at, else when it was ticked."""
    ends = [part.end for part in parts] or [end for end in (step.end, step.done_at) if end is not None]
    return max(ends, default=None)


def _old_chains(before: datetime) -> list[int]:
    """Chains whose steps are all finished and whose last one ended before `before`. A chain still in progress
    is never touched, however old its finished steps are."""
    parts: dict[int, list[StepPart]] = {}
    for part in StepPart.objects.filter(step__done_at__isnull=False):
        parts.setdefault(part.step_id, []).append(part)
    steps = Step.objects.filter(series__kind=Series.Kind.CHAIN).order_by("series_id")
    old = []
    for series_id, chain in groupby(steps, key=lambda step: step.series_id):
        ends = [_ended(step, parts.get(step.pk, [])) if step.done_at is not None else None for step in chain]
        if all(end is not None and end < before for end in ends):
            old.append(series_id)
    return old


def _length(series: Series, skip: Skip | None = None) -> timedelta:
    minutes = (skip.duration_minutes if skip is not None else None) or series.duration_minutes or 0
    return timedelta(minutes=minutes)


def _old_events(before: datetime) -> list[int]:
    """Single events that ended before `before` (where you moved them included), and recurring ones that did
    for good."""
    old = []
    moved = {skip.series_id: skip for skip in Skip.objects.filter(series__kind=Series.Kind.SINGLE)}
    for series in Series.objects.filter(kind=Series.Kind.SINGLE, start__isnull=False):
        assert series.start is not None
        skip = moved.get(series.pk)
        start = max(series.start, (skip.moved_to if skip is not None else None) or series.start)
        if start + _length(series, skip) < before:
            old.append(series.pk)
    ends: dict[int, datetime] = {}  # recurring series -> when the last occurrence you moved ends
    for skip in Skip.objects.filter(series__kind=Series.Kind.RECURRING, moved_to__isnull=False).select_related(
        "series"
    ):
        assert skip.moved_to is not None
        end = skip.moved_to + _length(skip.series, skip)
        ends[skip.series_id] = max(end, ends.get(skip.series_id, end))
    for series in Series.objects.filter(kind=Series.Kind.RECURRING, until__isnull=False):
        assert series.until is not None
        ended = series.until + _length(series)
        if max(ended, ends.get(series.pk, ended)) < before:
            old.append(series.pk)
    return old


def _old_changes(before: datetime) -> list[int]:
    """Changed occurrences of recurring events that ended before `before`, both where the rule put them and
    where you moved them."""
    old = []
    for skip in Skip.objects.filter(series__kind=Series.Kind.RECURRING).select_related("series"):
        start = max(skip.original_start, skip.moved_to or skip.original_start)
        if start + _length(skip.series, skip) < before:
            old.append(skip.pk)
    return old


def purge(now: datetime | None = None) -> Purged:
    """Delete what ended before the cutoff, then re-plan. Nothing happens when history is kept."""
    before = cutoff(now)
    if before is None:
        return Purged()
    with transaction.atomic():
        series = _old_chains(before) + _old_events(before)
        Series.objects.filter(pk__in=series).delete()  # their steps, parts and changes go with them
        changes = _old_changes(before)
        Skip.objects.filter(pk__in=changes).delete()
        days, _ = DayBudget.objects.filter(date__lt=timezone.localdate(before)).delete()
        revisions, _ = Revision.objects.filter(created__lt=before).delete()
        purged = Purged(len(series), len(changes), revisions, days)
        if series or changes:
            replan(now)
    return purged
