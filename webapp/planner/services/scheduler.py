"""Places every event on the calendar by priority.

`plan()` is a pure function over loaded rows (no queries, nothing written): series are served in order of
priority, each taking the time it needs.

* A single or recurring occurrence that collides with something of higher priority is *suppressed*: it
  stays on the list but takes no time.
* A chain step goes to the earliest free slot inside its chain's weekdays and daily window, after the
  previous step. Steps are never skipped or reordered, so moving one moves the whole tail.
* A step marked splittable may instead be cut into parts that fill several gaps, when that finishes it
  sooner than the earliest single slot. Finished parts stay where they are; only the rest is placed.

`replan()` runs `plan()` over the database and stores the new step times. Call it after every change.
"""

import logging
import math
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, time, timedelta, tzinfo
from typing import Any

from dateutil.rrule import rrulestr
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from ..models import Series, Skip, Step, StepPart

logger = logging.getLogger(__name__)

DEFAULT_HORIZON = timedelta(days=365)
LOOKBACK = timedelta(days=30)  # past occurrences kept for display
SLOT_SECONDS = 300  # step starts are rounded up to 5 minutes
MAX_PARTS = 8  # a step is never cut into more pieces than this


@dataclass(frozen=True)
class Occurrence:
    series: Series
    start: datetime
    end: datetime
    suppressed: bool = False
    step: Step | None = None
    part: int = 1  # of a step: 1-based number of this part...
    parts: int = 1  # ...out of this many
    late: bool = False  # a step that ends after its deadline


@dataclass(frozen=True)
class PartPlan:
    start: datetime
    end: datetime
    done: bool = False
    pk: int | None = None  # the stored part this one reuses, if any


@dataclass(frozen=True)
class Placement:
    start: datetime | None  # first part's start
    end: datetime | None  # last part's end
    unplaceable: bool = False
    parts: tuple[PartPlan, ...] = ()
    late: bool = False


@dataclass
class Plan:
    occurrences: list[Occurrence] = field(default_factory=list)  # by start; chain steps included
    placements: dict[int, Placement] = field(default_factory=dict)  # step pk -> where it went
    unplaceable: list[Step] = field(default_factory=list)  # steps that fit nowhere within the horizon
    late: list[Step] = field(default_factory=list)  # steps placed after their deadline
    clashes: list[tuple[Occurrence, Occurrence]] = field(default_factory=list)  # draining, too close together
    waiting_for: dict[int, list[int]] = field(default_factory=dict)  # chain id -> the chains it waits for


@dataclass
class Snapshot:
    series: list[Series]
    steps: list[Step]
    skips: list[Skip]
    parts: list[StepPart]
    dependencies: list[tuple[int, int]]  # (chain, chain it waits for)


class _Busy:
    """Disjoint intervals already taken, sorted by start (so also by end)."""

    def __init__(self) -> None:
        self.starts: list[datetime] = []
        self.ends: list[datetime] = []
        self.draining: list[bool] = []
        self._inflated: tuple[timedelta, _Busy] | None = None

    def add(self, start: datetime, end: datetime, draining: bool = False) -> None:
        index = bisect_right(self.starts, start)
        self.starts.insert(index, start)
        self.ends.insert(index, end)
        self.draining.insert(index, draining)
        self._inflated = None

    def inflated(self, gap: timedelta) -> _Busy:
        """A copy where every draining interval is widened by `gap` on both sides (overlaps merged)."""
        if gap <= timedelta() or not any(self.draining):
            return self
        if self._inflated is not None and self._inflated[0] == gap:
            return self._inflated[1]
        spans = sorted(
            (s - gap, e + gap) if draining else (s, e)
            for s, e, draining in zip(self.starts, self.ends, self.draining, strict=True)
        )
        merged: list[list[datetime]] = []
        for start, end in spans:
            if merged and start < merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end])
        wider = _Busy()
        wider.starts = [span[0] for span in merged]
        wider.ends = [span[1] for span in merged]
        wider.draining = [False] * len(merged)
        self._inflated = (gap, wider)
        return wider

    def conflict_end(self, start: datetime, end: datetime) -> datetime | None:
        """End of the first taken interval overlapping [start, end), else None."""
        index = bisect_right(self.ends, start)
        if index < len(self.starts) and self.starts[index] < end:
            return self.ends[index]
        return None

    def next_overlap(self, after: datetime) -> tuple[datetime, datetime] | None:
        """The first taken interval that ends after `after`."""
        index = bisect_right(self.ends, after)
        if index < len(self.starts):
            return self.starts[index], self.ends[index]
        return None


def _local_naive(moment: datetime, tz: tzinfo) -> datetime:
    return moment.astimezone(tz).replace(tzinfo=None)


def _ceil(moment: datetime) -> datetime:
    """Round up to the next slot boundary."""
    seconds = math.ceil(moment.timestamp() / SLOT_SECONDS) * SLOT_SECONDS
    return datetime.fromtimestamp(seconds, UTC)


def _occurrence_starts(series: Series, lo: datetime, hi: datetime, tz: tzinfo) -> Iterator[datetime]:
    """Starts (UTC) of a single or recurring series whose occurrence overlaps [lo, hi]."""
    assert series.start is not None
    length = timedelta(minutes=series.duration_minutes or 0)
    if series.until is not None:
        hi = min(hi, series.until)
    if series.kind == Series.Kind.SINGLE or not series.rrule:
        candidates: Iterable[datetime] = [series.start.astimezone(UTC)]
    else:
        # Expand in local wall-clock time so an occurrence keeps its hour across daylight saving changes.
        try:
            rule = rrulestr(series.rrule, dtstart=_local_naive(series.start, tz))
        except ValueError, TypeError:
            logger.warning("series %s has an invalid recurrence rule %r", series.pk, series.rrule)
            return
        naive = rule.between(_local_naive(lo - length, tz), _local_naive(hi, tz), inc=True)
        candidates = (moment.replace(tzinfo=tz).astimezone(UTC) for moment in naive)
    for start in candidates:
        if start + length > lo and start <= hi:
            yield start


def _gaps(
    busy: _Busy, series: Series, earliest: datetime, last: datetime, tz: tzinfo
) -> Iterator[tuple[datetime, datetime]]:
    """Free intervals, in order, inside the chain's allowed weekdays and daily window."""
    allowed = set(series.allowed_weekdays)
    day = earliest.astimezone(tz).date()
    last_day = last.astimezone(tz).date()
    while day <= last_day:
        if str(day.weekday()) in allowed:
            opens = datetime.combine(day, series.window_start or time.min, tzinfo=tz).astimezone(UTC)
            if series.window_end:
                closes = datetime.combine(day, series.window_end, tzinfo=tz).astimezone(UTC)
            else:
                closes = datetime.combine(day + timedelta(days=1), time.min, tzinfo=tz).astimezone(UTC)
            cursor = max(earliest, opens)
            while cursor < closes:
                taken = busy.next_overlap(cursor)
                if taken is None or taken[0] >= closes:
                    yield cursor, closes
                    break
                if taken[0] > cursor:
                    yield cursor, taken[0]
                cursor = taken[1]
        day += timedelta(days=1)


def _find_slot(
    busy: _Busy, series: Series, earliest: datetime, length: timedelta, last: datetime, tz: tzinfo
) -> datetime | None:
    """The first start at or after `earliest` where `length` fits in one free gap."""
    for start, end in _gaps(busy, series, earliest, last, tz):
        if end - start >= length:
            return start
    return None


def _find_parts(
    busy: _Busy,
    series: Series,
    earliest: datetime,
    remaining: timedelta,
    min_part: timedelta,
    last: datetime,
    tz: tzinfo,
    spacing: timedelta = timedelta(),
) -> list[tuple[datetime, datetime]] | None:
    """Fill the earliest gaps with pieces of at least `min_part` until `remaining` is covered.

    `spacing` is kept between one piece and the next (the recovery time of a draining step)."""
    zero = timedelta()
    parts: list[tuple[datetime, datetime]] = []
    for free_start, gap_end in _gaps(busy, series, earliest, last, tz):
        gap_start = max(free_start, parts[-1][1] + spacing) if parts else free_start
        size = gap_end - gap_start
        if size < min(min_part, remaining):
            continue
        take = min(size, remaining)
        if zero < remaining - take < min_part:
            take = remaining - min_part  # leave a piece that is still worth a slot
            if take < min_part:
                continue
        parts.append((gap_start, gap_start + take))
        remaining -= take
        if remaining <= zero:
            return parts
        if len(parts) >= MAX_PARTS:
            return None
    return None


def _take(busy: _Busy, start: datetime, end: datetime, draining: bool = False) -> None:
    """Reserve time that is already fixed (a finished part), unless something of higher priority holds it."""
    if busy.conflict_end(start, end) is None:
        busy.add(start, end, draining)


def _span(parts: Iterable[PartPlan]) -> tuple[datetime, datetime] | None:
    ordered = list(parts)
    return (ordered[0].start, ordered[-1].end) if ordered else None


def _placement(parts: list[PartPlan], stored: list[StepPart]) -> Placement:
    parts = [PartPlan(p.start, p.end, p.done, stored[i].pk if i < len(stored) else None) for i, p in enumerate(parts)]
    span = _span(parts)
    return Placement(span[0] if span else None, span[1] if span else None, parts=tuple(parts))


def _record(series: Series, step: Step, placement: Placement, result: Plan) -> None:
    result.placements[step.pk] = placement
    if placement.late:
        result.late.append(step)
    for number, part in enumerate(placement.parts, start=1):
        result.occurrences.append(
            Occurrence(
                series, part.start, part.end, step=step, part=number, parts=len(placement.parts), late=placement.late
            )
        )


def _place_chain(
    series: Series,
    steps: list[Step],
    stored: dict[int, list[StepPart]],
    busy: _Busy,
    now: datetime,
    last: datetime,
    tz: tzinfo,
    result: Plan,
    floor: datetime | None = None,
    blocked: bool = False,
    recovery: timedelta = timedelta(),
) -> None:
    """Place a chain's steps in order. `floor`: the chain cannot start before this (the chains it waits for
    end then); `blocked`: one of those chains fits nowhere, so neither does this one."""
    gap = timedelta(minutes=series.min_gap_minutes)
    previous_end: datetime | None = None
    failed = blocked
    for step in sorted(steps, key=lambda s: s.position):
        if failed:
            result.placements[step.pk] = Placement(None, None, unplaceable=True)
            result.unplaceable.append(step)
            continue
        own = stored.get(step.pk, [])
        if step.done_at is not None:
            # A finished step keeps the time it had; it only takes it if nothing of higher priority has it.
            fixed = [PartPlan(p.start, p.end, True) for p in own]
            if not fixed and step.start is not None and step.end is not None:
                fixed = [PartPlan(step.start, step.end, True)]
            for part in fixed:
                _take(busy, part.start, part.end, series.draining)
            placement = _placement(fixed, own)
            _record(series, step, placement, result)
            if placement.end is not None:
                previous_end = placement.end
            continue

        finished = [PartPlan(p.start, p.end, True) for p in own if p.done_at is not None]
        for part in finished:
            _take(busy, part.start, part.end, series.draining)
        remaining = step.length - sum((p.end - p.start for p in finished), timedelta())
        if remaining <= timedelta():
            placement = _placement(finished, own)
            _record(series, step, placement, result)
            previous_end = placement.end
            continue

        earliest = max(
            now,
            series.not_before or now,
            step.not_before or now,
            step.pinned_not_before or now,
            floor or now,
        )
        if previous_end is not None:
            earliest = max(earliest, previous_end + gap)
        if finished:
            earliest = max(earliest, finished[-1].end)
        earliest = _ceil(earliest)

        # a draining step keeps its distance from everything draining that is already placed
        view = busy.inflated(recovery) if series.draining else busy
        spacing = recovery if series.draining else timedelta()
        whole = _find_slot(view, series, earliest, remaining, last, tz)
        chosen: list[tuple[datetime, datetime]] | None = None if whole is None else [(whole, whole + remaining)]
        if step.splittable:
            pieces = _find_parts(
                view, series, earliest, remaining, timedelta(minutes=step.min_part_minutes), last, tz, spacing
            )
            # cut the step only when that finishes it strictly sooner than the earliest single slot
            if pieces is not None and (chosen is None or pieces[-1][1] < chosen[-1][1]):
                chosen = pieces
        if chosen is None:
            failed = True
            result.placements[step.pk] = _placement_without_time(finished, own)
            result.unplaceable.append(step)
            continue
        for start, end in chosen:
            busy.add(start, end, series.draining)
        placement = _placement([*finished, *(PartPlan(s, e) for s, e in chosen)], own)
        deadline = min((d for d in (step.deadline, series.deadline) if d is not None), default=None)
        if deadline is not None and placement.end is not None and placement.end > deadline:
            placement = replace(placement, late=True)
        _record(series, step, placement, result)
        previous_end = placement.end


def _placement_without_time(finished: list[PartPlan], stored: list[StepPart]) -> Placement:
    """A step that fits nowhere: no span, but its finished parts stay stored."""
    placement = _placement(finished, stored)
    return Placement(None, None, unplaceable=True, parts=placement.parts)


def _order(series_list: list[Series], waits: dict[int, set[int]]) -> list[Series]:
    """Series in the order they are served: by priority, but a chain only after the chains it waits for.

    A chain that others wait for takes the highest priority among them, so it is not starved by series that
    rank between the two. A dependency cycle is broken at the best-ranked series and logged.
    """
    by_id = {series.pk: series for series in series_list}
    effective = {pk: series.priority for pk, series in by_id.items()}
    changed = True
    while changed:
        changed = False
        for pk, needs in waits.items():
            for need in needs:
                if effective[need] < effective[pk]:
                    effective[need] = effective[pk]
                    changed = True

    def rank(pk: int) -> tuple[int, Any, int]:
        return -effective[pk], by_id[pk].created_at, pk

    pending = {pk: set(needs) for pk, needs in waits.items()}
    ordered: list[Series] = []
    remaining = set(by_id)
    while remaining:
        ready = [pk for pk in remaining if not pending[pk] & remaining]
        if not ready:
            pick = min(remaining, key=rank)
            logger.warning("planner: dependency cycle involving series %s, ignoring what it waits for", pick)
            pending[pick] = set()
            continue
        pick = min(ready, key=rank)
        ordered.append(by_id[pick])
        remaining.remove(pick)
    return ordered


def plan(
    series_list: Iterable[Series],
    steps: Iterable[Step],
    skips: Iterable[Skip],
    now: datetime,
    horizon: timedelta = DEFAULT_HORIZON,
    parts: Iterable[StepPart] = (),
    dependencies: Iterable[tuple[int, int]] = (),
    recovery: timedelta = timedelta(),
) -> Plan:
    tz = timezone.get_current_timezone()
    lo, hi = now - LOOKBACK, now + horizon
    skipped = {(skip.series_id, skip.original_start) for skip in skips}
    steps_by_series: dict[int, list[Step]] = defaultdict(list)
    for step in steps:
        steps_by_series[step.series_id].append(step)
    parts_by_step: dict[int, list[StepPart]] = defaultdict(list)
    for part in sorted(parts, key=lambda p: p.index):
        parts_by_step[part.step_id].append(part)

    all_series = list(series_list)
    chains = {series.pk for series in all_series if series.kind == Series.Kind.CHAIN}
    waits: dict[int, set[int]] = {series.pk: set() for series in all_series}
    for chain, needs in dependencies:
        if chain in chains and needs in chains and chain != needs:
            waits[chain].add(needs)
    result = Plan(waiting_for={pk: sorted(needs) for pk, needs in waits.items() if needs})

    busy = _Busy()
    chain_end: dict[int, datetime] = {}  # when each placed chain's last step ends
    chain_failed: set[int] = set()  # chains with a step that fits nowhere
    for series in _order(all_series, waits):
        if series.kind == Series.Kind.CHAIN:
            floor = max((chain_end[need] for need in waits[series.pk] if need in chain_end), default=None)
            blocked = any(need in chain_failed for need in waits[series.pk])
            own_steps = steps_by_series[series.pk]
            _place_chain(series, own_steps, parts_by_step, busy, now, hi, tz, result, floor, blocked, recovery)
            placed = [result.placements[step.pk] for step in own_steps]
            if any(placement.unplaceable for placement in placed):
                chain_failed.add(series.pk)
            ends = [placement.end for placement in placed if placement.end is not None]
            if ends:
                chain_end[series.pk] = max(ends)
            continue
        length = timedelta(minutes=series.duration_minutes or 0)
        for start in _occurrence_starts(series, lo, hi, tz):
            if (series.pk, start) in skipped:
                continue
            end = start + length
            suppressed = busy.conflict_end(start, end) is not None
            if not suppressed:
                busy.add(start, end, series.draining)
            result.occurrences.append(Occurrence(series, start, end, suppressed=suppressed))
    result.occurrences.sort(key=lambda occurrence: occurrence.start)
    if recovery > timedelta():
        # fixed events can't move: say where two draining ones leave less than the recovery time
        draining = [o for o in result.occurrences if o.series.draining and not o.suppressed]
        result.clashes = [(a, b) for a, b in zip(draining, draining[1:], strict=False) if b.start - a.end < recovery]
    return result


def load() -> Snapshot:
    return Snapshot(
        list(Series.objects.all()),
        list(Step.objects.all()),
        list(Skip.objects.all()),
        list(StepPart.objects.all()),
        list(Series.depends_on.through.objects.values_list("from_series_id", "to_series_id")),
    )


def current(now: datetime | None = None) -> tuple[Snapshot, Plan]:
    """The plan for what is stored now, without saving it (for pages)."""
    snapshot = load()
    result = plan(
        snapshot.series,
        snapshot.steps,
        snapshot.skips,
        now or timezone.now(),
        parts=snapshot.parts,
        dependencies=snapshot.dependencies,
        recovery=timedelta(minutes=settings.PLANNER_RECOVERY_MINUTES),
    )
    return snapshot, result


def replan(now: datetime | None = None) -> list[Step]:
    """Re-place everything and save what changed; returns the steps whose parts or time changed."""
    with transaction.atomic():
        snapshot, result = current(now)
        stored: dict[int, list[StepPart]] = defaultdict(list)
        for part in sorted(snapshot.parts, key=lambda p: p.index):
            stored[part.step_id].append(part)

        changed: list[Step] = []
        summary: list[Step] = []
        to_update: list[StepPart] = []
        to_create: list[StepPart] = []
        to_delete: list[int] = []
        for step in snapshot.steps:
            placement = result.placements.get(step.pk)
            if placement is None:
                continue
            existing = stored[step.pk]
            touched = False
            for index, wanted in enumerate(placement.parts):
                if index < len(existing):
                    part = existing[index]
                    if (part.start, part.end) != (wanted.start, wanted.end):
                        part.start, part.end = wanted.start, wanted.end
                        to_update.append(part)
                        touched = True
                else:
                    to_create.append(
                        StepPart(step=step, index=index, start=wanted.start, end=wanted.end, done_at=step.done_at)
                    )
                    touched = True
            if len(existing) > len(placement.parts):
                to_delete.extend(part.pk for part in existing[len(placement.parts) :])
                touched = True
            if (step.start, step.end, step.unplaceable, step.late) != (
                placement.start,
                placement.end,
                placement.unplaceable,
                placement.late,
            ):
                step.start, step.end = placement.start, placement.end
                step.unplaceable, step.late = placement.unplaceable, placement.late
                summary.append(step)
                touched = True
            if touched:
                changed.append(step)
        if to_update:
            StepPart.objects.bulk_update(to_update, ["start", "end"])
        if to_create:
            StepPart.objects.bulk_create(to_create)
        if to_delete:
            StepPart.objects.filter(pk__in=to_delete).delete()
        if summary:
            Step.objects.bulk_update(summary, ["start", "end", "unplaceable", "late"])
    return changed
