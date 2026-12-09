"""Forget the past: what ended more than `history_days` ago (a setting; 0 keeps everything) is deleted.

Nothing past changes, so keeping it only makes every undo snapshot (`history.capture`) bigger. Deleted:

* finished chain steps at the front of their chain (steps finish in order), with their parts; the steps left
  are numbered 1..N again, and a chain whose steps all went goes too. The finished parts of a step that is
  still open stay: they say how much of it is done;
* single events, and recurring ones whose last start (`until`) has passed, with everything of theirs;
* the changed occurrences (`Skip`) of the recurring events that go on;
* undo snapshots older than that (undoing them would bring the old rows back).

Retimes stay: a "this and following" change still applies to the occurrences after the cutoff.
Run daily by `manage.py purge_planner` (the Docker entrypoint does it)."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import groupby

from django.db import transaction
from django.utils import timezone

from ..models import Revision, Series, Skip, Step, StepPart
from . import config
from .editing import _renumber
from .scheduler import replan


@dataclass(frozen=True)
class Purged:
    series: int = 0
    steps: int = 0
    occurrences: int = 0
    revisions: int = 0

    def __str__(self) -> str:
        return (
            f"Deleted {self.series} series, {self.steps} step(s), {self.occurrences} changed occurrence(s) "
            f"and {self.revisions} undo snapshot(s)."
        )


def cutoff(now: datetime | None = None) -> datetime | None:
    """The moment before which things are forgotten, or None when history is kept."""
    days = config.values()["history_days"]
    return None if days <= 0 else (now or timezone.now()) - timedelta(days=days)


def _ended(step: Step, parts: list[StepPart]) -> datetime | None:
    """When a finished step ended: its last part, else the span it was planned at, else when it was ticked."""
    ends = [part.end for part in parts] or [end for end in (step.end, step.done_at) if end is not None]
    return max(ends, default=None)


def _old_steps(before: datetime) -> tuple[list[int], set[int]]:
    """The finished steps at the front of each chain that ended before `before`, and the chains they belong to."""
    steps = Step.objects.filter(series__kind=Series.Kind.CHAIN).order_by("series_id", "position")
    parts: dict[int, list[StepPart]] = {}
    for part in StepPart.objects.filter(step__done_at__isnull=False):
        parts.setdefault(part.step_id, []).append(part)
    old: list[int] = []
    chains: set[int] = set()
    for series_id, chain in groupby(steps, key=lambda step: step.series_id):
        for step in chain:
            ended = _ended(step, parts.get(step.pk, []))
            if step.done_at is None or ended is None or ended >= before:
                break
            old.append(step.pk)
            chains.add(series_id)
    return old, chains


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
    for series in Series.objects.filter(kind=Series.Kind.RECURRING, until__isnull=False):
        assert series.until is not None
        if series.until + _length(series) < before:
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
        steps, chains = _old_steps(before)
        Step.objects.filter(pk__in=steps).delete()
        emptied = list(Series.objects.filter(pk__in=chains, steps__isnull=True).values_list("pk", flat=True))
        for series_id in chains.difference(emptied):
            _renumber(list(Step.objects.filter(series_id=series_id).order_by("position")))
        events = _old_events(before)
        series = emptied + events
        Series.objects.filter(pk__in=series).delete()
        changes = _old_changes(before)
        Skip.objects.filter(pk__in=changes).delete()
        revisions, _ = Revision.objects.filter(created__lt=before).delete()
        purged = Purged(len(series), len(steps), len(changes), revisions)
        if steps or series or changes:
            replan(now)
    return purged
