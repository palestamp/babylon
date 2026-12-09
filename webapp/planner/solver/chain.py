"""Placing the steps of one chain, in order, around the time already taken.

Per step, in position order:

* a **finished** step keeps the time it had (history);
* an **open** step keeps its finished parts, its **pinned** parts (`pinned_parts`) and, with a freeze
  horizon, its **frozen** ones; the rest of it is searched for (`search.choose`) from its earliest start:
  after the step before it, its own and its chain's "not before", and the end of the chains it waits for.

Finished and pinned time was reserved before any series was served (`pipeline.reserve_fixed_time`), so here
it is only recorded. Once a step fits nowhere, every later step of the chain is unplaceable too.
"""

import math
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta, tzinfo

from .explain import clock, free_time, minutes, order_note, why_held, why_later
from .problem import MAX_SPREAD_DAYS, SLOT, Limits, PartSpec, SeriesSpec, StepSpec
from .result import Event, PartPlan, Placement, Plan
from .search import SearchRules, Span, choose, too_long
from .timeline import Board, Timeline, at_local, ceil_to_slot, local_day


def total(spans: Sequence[PartPlan] | Sequence[PartSpec]) -> timedelta:
    return sum((part.end - part.start for part in spans), timedelta())


def work_left(step: StepSpec, parts: Sequence[PartSpec]) -> timedelta:
    """The step's length less the parts already finished."""
    return step.length - total([part for part in parts if part.done_at is not None])


def deadline_of(step: StepSpec, series: SeriesSpec) -> datetime | None:
    """The step's deadline: its own or its chain's, whichever is earlier."""
    return min((d for d in (step.deadline, series.deadline) if d is not None), default=None)


def assemble(parts: list[PartPlan], stored: Sequence[PartSpec]) -> Placement:
    """A placement from its parts, each reusing the stored part at its index."""
    numbered = [replace(p, pk=stored[i].id if i < len(stored) else None) for i, p in enumerate(parts)]
    if not numbered:
        return Placement(None, None)
    return Placement(numbered[0].start, numbered[-1].end, parts=tuple(numbered))


def without_time(kept: list[PartPlan], stored: Sequence[PartSpec], reason: str = "") -> Placement:
    """A step that fits nowhere: no span, but the parts it keeps stay stored."""
    return Placement(None, None, unplaceable=True, parts=assemble(kept, stored).parts, reason=reason)


def mark_late(placement: Placement, step: StepSpec, series: SeriesSpec) -> Placement:
    """Flag the parts that end after the step's deadline; the step is late when its last part is."""
    deadline = deadline_of(step, series)
    if deadline is None or placement.end is None or placement.end <= deadline:
        return placement
    parts = tuple(replace(part, late=part.end > deadline) for part in placement.parts)
    return replace(placement, late=True, parts=parts)


def pinned_parts(step: StepSpec, own: Sequence[PartSpec]) -> list[PartSpec]:
    """The pinned parts of an open step that count: the unfinished parts from the first one on, while they are
    pinned. A pin never makes a step longer: a part is cut to what is left of the step (it keeps its start),
    and one with nothing left is dropped."""
    left = work_left(step, own)
    pinned: list[PartSpec] = []
    for part in own:
        if part.done_at is not None:
            continue
        if not part.pinned or left <= timedelta():
            break
        length = min(part.length, left)
        pinned.append(replace(part, end=part.start + length))
        left -= length
    return pinned


def frozen_parts(
    step: StepSpec,
    after: Sequence[PartSpec],
    left: timedelta,
    series: SeriesSpec,
    now: datetime,
    follows: datetime | None,
    timeline: Timeline,
    limits: Limits,
) -> list[PartSpec]:
    """The parts `after` the pinned ones that keep their stored time because they are within the freeze
    horizon: in order, each after the one before it (the first after `follows`), and only where nothing else
    now sits. `left`: the work the step still needs beyond its finished and pinned parts."""
    if limits.freeze <= timedelta():
        return []
    frozen: list[PartSpec] = []
    used = timedelta()
    earliest = max(
        (d for d in (series.not_before, step.not_before, step.pinned_not_before) if d is not None), default=None
    )
    for part in after:
        if used + part.length > left:
            break
        in_order = (follows is None or part.start >= follows) and (not frozen or part.start >= frozen[-1].end)
        allowed = earliest is None or part.start >= earliest
        near = part.end > now and part.start < now + limits.freeze
        if not (in_order and allowed and near and timeline.conflict_end(part.start, part.end) is None):
            break
        frozen.append(part)
        used += part.length
    return frozen


def pacing(
    series: SeriesSpec,
    steps: Sequence[StepSpec],
    parts: Mapping[int, Sequence[PartSpec]],
    now: datetime,
    waits_until: datetime | None,
    tz: tzinfo,
) -> Callable[[date, Mapping[date, int]], bool] | None:
    """For a chain spread over its deadline: whether a day may still take another of its steps, given how many
    start on each day so far.

    A day takes up to `ceil(steps left / allowed days left)`: the steps are those, from the start of the spread,
    that haven't begun on an earlier day, and the days run from this one to the deadline. So the work is
    front-loaded and the last day gets what is left, following the plan changes nothing, and a day that could
    not be used raises the cap of the days after it. None: the chain isn't spread.

    The spread starts today (so the plan stays put during the day), or later if the chain may not start
    before that."""
    if not series.spread or series.deadline is None:
        return None
    midnight = at_local(local_day(now, tz), time.min, tz)
    first = local_day(max(m for m in (midnight, series.not_before, waits_until) if m is not None), tz)
    count = 0  # steps from `first` on: the unfinished ones, and those finished since
    for step in steps:
        own = parts.get(step.id, [])
        if step.done_at is None:
            count += 1
            continue
        began = own[0].start if own else step.start
        count += began is not None and local_day(began, tz) >= first
    allowed: list[date] = []
    day = first
    for _ in range(MAX_SPREAD_DAYS):
        if at_local(day, time.min, tz) >= series.deadline:
            break
        if str(day.weekday()) in series.allowed_weekdays:
            allowed.append(day)
        day += timedelta(days=1)

    def may_take(day: date, per_day: Mapping[date, int]) -> bool:
        left = len(allowed) - bisect_left(allowed, day)
        if left <= 0:
            return True  # after the deadline: nothing to pace
        started = sum(n for earlier, n in per_day.items() if first <= earlier < day)
        return per_day.get(day, 0) < max(1, math.ceil((count - started) / left))

    return may_take


def finished_parts(own: Sequence[PartSpec]) -> list[PartPlan]:
    """The finished parts of a step: history, they keep their time."""
    return [PartPlan(p.start, p.end, True) for p in own if p.done_at is not None]


def finished_step(step: StepSpec, own: Sequence[PartSpec]) -> Placement:
    """A finished step keeps the time it had (its parts, or the span it was planned at if it has none)."""
    fixed = [PartPlan(p.start, p.end, True) for p in own]
    if not fixed and step.start is not None and step.end is not None:
        fixed = [PartPlan(step.start, step.end, True)]
    return assemble(fixed, own)


@dataclass
class ChainProgress:
    """What changes while a chain's steps are placed one after another."""

    previous_end: datetime | None = None  # where the last placed step ends: the next one starts after it
    previous_position: int = 0
    failed: bool = False  # a step fits nowhere, so neither does any later one
    settled: bool = True  # every step so far is finished or fully kept, so a later part may be frozen
    starts_per_day: dict[date, int] = field(default_factory=lambda: defaultdict(int))  # for pacing

    def advance(self, step: StepSpec, placement: Placement, tz: tzinfo) -> None:
        if placement.start is not None:
            self.starts_per_day[local_day(placement.start, tz)] += 1
        if placement.end is not None:
            self.previous_end = placement.end
            self.previous_position = step.position


@dataclass
class ChainPlacer:
    """Places one chain's steps on `board` and records them in `result`."""

    series: SeriesSpec
    parts: Mapping[int, Sequence[PartSpec]]  # step id -> its stored parts, by index
    board: Board
    now: datetime
    horizon: datetime
    limits: Limits
    result: Plan
    waits_until: datetime | None = None  # the chains it waits for end then
    waits_for_titles: Sequence[str] = ()
    blocked: bool = False  # a chain it waits for fits nowhere
    progress: ChainProgress = field(init=False)
    rules: SearchRules = field(init=False)

    @property
    def tz(self) -> tzinfo:
        return self.board.tz

    @property
    def timeline(self) -> Timeline:
        """Everything taken so far: what the chain is placed around."""
        return self.board.busy

    def place(self, steps: Sequence[StepSpec]) -> None:
        self.progress = ChainProgress(failed=self.blocked)
        pace = pacing(self.series, steps, self.parts, self.now, self.waits_until, self.tz)
        per_day = self.progress.starts_per_day
        self.rules = SearchRules.for_chain(
            self.series,
            self.timeline,
            self.limits,
            self.horizon,
            (lambda day: pace(day, per_day)) if pace is not None else None,
        )
        self._note_capacity(steps)
        for step in sorted(steps, key=lambda s: s.position):
            own = self.parts.get(step.id, [])
            placement = finished_step(step, own) if step.done_at is not None else self._place_open(step, own)
            if placement.unplaceable:
                self.result.placements[step.id] = placement
                self.result.unplaceable.append(step.id)
                continue
            self._record(step, placement)
            self.progress.advance(step, placement, self.tz)

    def _note_capacity(self, steps: Sequence[StepSpec]) -> None:
        """Work left against the free time before the chain's deadline (to explain lateness)."""
        series = self.series
        if series.deadline is None:
            return
        todo = sum(
            (work_left(step, self.parts.get(step.id, [])) for step in steps if step.done_at is None), timedelta()
        )
        if todo <= timedelta():
            return
        begin = ceil_to_slot(max(self.now, series.not_before or self.now, self.waits_until or self.now))
        free = (
            free_time(self.timeline, series, begin, series.deadline, self.tz, self.limits)
            if begin < series.deadline
            else timedelta()
        )
        self.result.capacity[series.id] = (todo, free)

    def _claim(self, spans: Sequence[PartPlan] | Sequence[PartSpec]) -> None:
        for span in spans:
            self.board.claim(span.start, span.end, self.series.draining, self.limits, self.series.title)

    def _place_open(self, step: StepSpec, own: Sequence[PartSpec]) -> Placement:
        progress = self.progress
        finished = finished_parts(own)  # already on the board, like the pinned ones
        if progress.failed:
            return without_time(finished, own)
        pinned = pinned_parts(step, own)
        unfinished = [part for part in own if part.done_at is None]
        frozen = (
            frozen_parts(
                step,
                unfinished[len(pinned) :],
                work_left(step, own) - total(pinned),
                self.series,
                self.now,
                max((m for m in (progress.previous_end, pinned[-1].end if pinned else None) if m), default=None),
                self.timeline,
                self.limits,
            )
            if progress.settled
            else []
        )
        self._claim(frozen)
        kept = [
            *finished,
            *(
                PartPlan(
                    p.start,
                    p.end,
                    pinned=p.pinned,
                    why=why_held(p, self.limits)
                    + order_note(p, progress.previous_end, progress.previous_position, self.tz),
                )
                for p in [*pinned, *frozen]
            ),
        ]
        remaining = step.length - total(kept)
        progress.settled = progress.settled and remaining <= timedelta()
        if remaining <= timedelta():
            return mark_late(assemble(kept, own), step, self.series)
        return self._search(step, own, kept, remaining)

    def _earliest_start(self, step: StepSpec, kept: Sequence[PartPlan]) -> tuple[datetime, str]:
        """The earliest the rest of the step may start, and the reason that is binding."""
        series, tz = self.series, self.tz
        bounds = [(self.now, "the first free time from now")]
        if series.not_before:
            bounds.append((series.not_before, f"the chain starts {clock(series.not_before, tz)}"))
        if step.not_before:
            bounds.append((step.not_before, f"the step is not before {clock(step.not_before, tz)}"))
        if step.pinned_not_before:
            bounds.append((step.pinned_not_before, f"you moved it: not before {clock(step.pinned_not_before, tz)}"))
        if self.waits_until:
            bounds.append((self.waits_until, f"it waits for {', '.join(self.waits_for_titles or ['another chain'])}"))
        if self.progress.previous_end is not None:
            bounds.append((self.progress.previous_end, f"right after step {self.progress.previous_position}"))
        if kept:
            bounds.append((kept[-1].end, "right after its earlier part"))
        moment, reason = max(bounds, key=lambda bound: bound[0])
        return ceil_to_slot(moment), reason

    def _search(self, step: StepSpec, own: Sequence[PartSpec], kept: list[PartPlan], remaining: timedelta) -> Placement:
        """Find time for what is left of an open step."""
        series = self.series
        earliest, reason = self._earliest_start(step, kept)
        rested = self.timeline.rested() if series.draining else self.timeline
        rules = self.rules
        chosen = choose(rested, step, earliest, remaining, rules)
        if rules.pace is not None and (chosen is None or self._ends_late(step, chosen)):
            rules = rules.without_pacing()
            chosen = choose(rested, step, earliest, remaining, rules) or chosen
        if chosen is None:
            self.progress.failed = True
            why = ""
            if too_long(step, remaining, rules.block):
                assert rules.block is not None
                why = (
                    f"longer than the {minutes(rules.block)}-minute limit for one block: allow splitting or shorten it"
                )
            return without_time(kept, own, why)
        self._claim([PartPlan(start, end) for start, end in chosen])
        first_start, first_end = chosen[0]
        if first_start > earliest + SLOT:
            reason = why_later(
                self.timeline, rested, earliest, first_start, first_end - first_start, self.limits, rules
            )
        # a later part simply follows the free time after the first
        whys = [reason, *[""] * (len(chosen) - 1)]
        placement = assemble([*kept, *(PartPlan(s, e, why=w) for (s, e), w in zip(chosen, whys, strict=True))], own)
        return mark_late(placement, step, series)

    def _ends_late(self, step: StepSpec, chosen: list[Span]) -> bool:
        deadline = deadline_of(step, self.series)
        return deadline is not None and chosen[-1][1] > deadline

    def _record(self, step: StepSpec, placement: Placement) -> None:
        self.result.placements[step.id] = placement
        if placement.late:
            self.result.late.append(step.id)
        self.result.events.extend(
            Event(
                self.series.id,
                part.start,
                part.end,
                step_id=step.id,
                part=number,
                parts=len(placement.parts),
                late=part.late,
                done=part.done,
                part_id=part.pk,
                pinned=part.pinned,
                why=part.why,
            )
            for number, part in enumerate(placement.parts, start=1)
        )
