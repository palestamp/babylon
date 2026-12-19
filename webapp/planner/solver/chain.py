"""Placing the steps of one chain, in order, around the time already taken.

Per step, in position order:

* a **finished** step keeps the time it had (history);
* an **open** step keeps its finished parts, its **pinned** parts (`pinned_parts`) and, with a freeze
  horizon, its **frozen** ones; the rest of it is searched for (`search.choose`) from its earliest start:
  after the step before it, its own and its chain's "not before", and the end of the chains it waits for.
  The work in front of a pin, in its step or an earlier one, never goes after it (`outline`): what doesn't fit
  has no room, and is late.

Finished and pinned time was reserved before any series was served (`pipeline.reserve_fixed_time`), so here
it is only recorded. Once a step fits nowhere, every later step of the chain is unplaceable too.
"""

import math
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta, tzinfo
from itertools import takewhile

from .explain import (
    clock,
    free_time,
    minutes,
    no_room_before,
    order_note,
    over_block_limit,
    why_held,
    why_later,
)
from .problem import MAX_SPREAD_DAYS, SLOT, Limits, PartSpec, SeriesSpec, StepSpec
from .result import Event, PartPlan, Placement, Plan
from .search import SearchRules, choose, too_long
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
    """A placement from its parts, in step order. Finished, pinned and frozen ones name their stored part; the
    others reuse the stored parts that are left, so a pin always stays on its own row."""
    named = {part.pk for part in parts}
    spare = iter([p.id for p in stored if p.id not in named and p.done_at is None and not p.pinned])
    numbered = tuple(part if part.pk is not None else replace(part, pk=next(spare, None)) for part in parts)
    timed = [part for part in numbered if not part.no_room]
    return Placement(
        min((part.start for part in timed), default=None),
        max((part.end for part in timed), default=None),
        parts=numbered,
    )


def without_time(kept: list[PartPlan], stored: Sequence[PartSpec], reason: str = "") -> Placement:
    """A step that fits nowhere: no span, but the parts it keeps stay stored. When you pinned some, so does
    everything in front of them: the order of the parts is what says which work comes before a pin."""
    last_pin = max((i for i, part in enumerate(stored) if part.pinned and part.done_at is None), default=None)
    if last_pin is not None:
        kept = [
            PartPlan(p.start, p.end, p.done_at is not None, p.id, p.pinned, no_room=p.done_at is None and not p.pinned)
            for p in stored[: last_pin + 1]
        ]
    return Placement(None, None, unplaceable=True, parts=assemble(kept, stored).parts, reason=reason)


def mark_late(placement: Placement, step: StepSpec, series: SeriesSpec) -> Placement:
    """Flag the parts that end after the step's deadline (those without room already are late); the step is late
    when any part is."""
    deadline = deadline_of(step, series)
    parts = tuple(
        replace(part, late=True) if deadline is not None and part.end > deadline else part for part in placement.parts
    )
    squeezed = [part for part in parts if part.no_room]
    reason = f"{minutes(total(squeezed))} min: {squeezed[0].why}" if squeezed else placement.reason
    return replace(placement, parts=parts, late=any(part.late for part in parts), reason=reason)


def pinned_parts(step: StepSpec, own: Sequence[PartSpec]) -> list[PartSpec]:
    """The pinned parts of an open step, whatever comes before them. A pin never makes a step longer: a part is
    cut to what is left of the step (it keeps its start), and one with nothing left is dropped."""
    left = work_left(step, own)
    pinned: list[PartSpec] = []
    for part in own:
        if part.done_at is not None or not part.pinned:
            continue
        if left <= timedelta():
            break
        length = min(part.length, left)
        pinned.append(replace(part, end=part.start + length))
        left -= length
    return pinned


@dataclass(frozen=True)
class Stretch:
    """The unpinned work of an open step in front of one of its pinned parts, or (`pin` None) after the last."""

    work: timedelta
    stored: list[PartSpec]  # the parts that held it in the last plan
    pin: PartSpec | None
    due: datetime | None = None  # when the next pinned time of the chain begins: this work never goes after it
    behind: timedelta = timedelta()  # the work that comes after this and before that same pin


def stretches(step: StepSpec, own: Sequence[PartSpec]) -> list[Stretch]:
    """An open step cut at its pins. What was in front of a pin stays in front of it, as much as the step still
    needs; everything else (a step made longer, say) goes after the last one."""
    pinned = pinned_parts(step, own)
    held = {part.id: part for part in pinned}
    spare = max(work_left(step, own) - total(pinned), timedelta())
    found: list[Stretch] = []
    before: list[PartSpec] = []
    for part in own:
        if part.id in held:
            work = min(total(before), spare)
            spare -= work
            found.append(Stretch(work, before, held[part.id]))
            before = []
        elif part.done_at is None and not part.pinned:
            before.append(part)
    return [*found, Stretch(spare, before, None)]


def outline(ordered: Sequence[StepSpec], parts: Mapping[int, Sequence[PartSpec]]) -> dict[int, list[Stretch]]:
    """The stretches of every open step of a chain, each knowing the pin it must be done by: the first one after
    it, in its own step or a later one."""
    found: dict[int, list[Stretch]] = {}
    due: datetime | None = None
    behind = timedelta()
    for step in reversed(ordered):
        if step.done_at is not None:
            continue
        backwards: list[Stretch] = []
        for stretch in reversed(stretches(step, parts.get(step.id, []))):
            if stretch.pin is not None and (due is None or stretch.pin.start < due):
                due, behind = stretch.pin.start, timedelta()
            backwards.append(replace(stretch, due=due, behind=behind))
            behind += stretch.work
        found[step.id] = backwards[::-1]
    return found


def earliest_of(*moments: datetime | None) -> datetime | None:
    return min((m for m in moments if m is not None), default=None)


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
    return [PartPlan(p.start, p.end, True, pk=p.id) for p in own if p.done_at is not None]


def finished_step(step: StepSpec, own: Sequence[PartSpec]) -> Placement:
    """A finished step keeps the time it had (its parts, or the span it was planned at if it has none)."""
    fixed = [PartPlan(p.start, p.end, True, pk=p.id) for p in own]
    if not fixed and step.start is not None and step.end is not None:
        fixed = [PartPlan(step.start, step.end, True)]
    return assemble(fixed, own)


@dataclass
class ChainProgress:
    """What changes while a chain's steps are placed one after another."""

    previous_end: datetime | None = None  # where the last placed step ends: the next one starts after it
    previous_position: int = 0
    failed: bool = False  # a step fits nowhere, so neither does any later one
    missed: datetime | None = None  # a pin some work had no room before: nothing after that work goes there either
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
    outline: dict[int, list[Stretch]] = field(init=False)  # open step id -> its stretches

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
        ordered = sorted(steps, key=lambda s: s.position)
        self.outline = outline(ordered, self.parts)
        for step in ordered:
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

    def _held(self, part: PartSpec) -> PartPlan:
        """A pinned or frozen part, at the time it has."""
        progress = self.progress
        why = why_held(part, self.limits) + order_note(part, progress.previous_end, progress.previous_position, self.tz)
        return PartPlan(part.start, part.end, pk=part.id, pinned=part.pinned, why=why)

    def _place_open(self, step: StepSpec, own: Sequence[PartSpec]) -> Placement:
        """Stretch by stretch: the work in front of each pin, then the pin, then the rest."""
        progress = self.progress
        kept = finished_parts(own)  # already on the board, like the pinned ones
        if progress.failed:
            return without_time(kept, own)
        for stretch in self.outline[step.id]:
            frozen = self._keep_frozen(step, stretch, kept)
            kept += frozen
            left = stretch.work - total(frozen)
            if left > timedelta():
                progress.settled = False
                found, why = self._search(step, kept, left, stretch)
                if not found:
                    progress.failed = True
                    return without_time(kept, own, why)
                kept += found
            if stretch.pin is not None:
                kept.append(self._held(stretch.pin))
        return mark_late(assemble(kept, own), step, self.series)

    def _keep_frozen(self, step: StepSpec, stretch: Stretch, kept: Sequence[PartPlan]) -> list[PartPlan]:
        if not self.progress.settled:
            return []
        due = stretch.due
        in_time = list(takewhile(lambda p: not p.no_room and (due is None or p.end <= due), stretch.stored))
        follows = max((m for m in (self.progress.previous_end, *(p.end for p in kept)) if m is not None), default=None)
        frozen = frozen_parts(step, in_time, stretch.work, self.series, self.now, follows, self.timeline, self.limits)
        self._claim(frozen)
        return [self._held(part) for part in frozen]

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
        ends = [part.end for part in kept if not part.no_room]
        if ends:
            bounds.append((max(ends), "right after its earlier part"))
        moment, reason = max(bounds, key=lambda bound: bound[0])
        return ceil_to_slot(moment), reason

    def _search(
        self, step: StepSpec, kept: Sequence[PartPlan], remaining: timedelta, stretch: Stretch
    ) -> tuple[list[PartPlan], str]:
        """Find time for `remaining` of a stretch: its parts, or none and why. With a pin after it (`due`) there are
        always parts: those that fit before the pin, and the others without room."""
        series, due = self.series, stretch.due
        if due is not None and due == self.progress.missed:
            return self._without_room(step, remaining, stretch, due), ""
        earliest, reason = self._earliest_start(step, kept)
        rested = self.timeline.rested() if series.draining else self.timeline
        rules = self.rules
        limit = earliest_of(due, deadline_of(step, series))
        chosen, left = choose(rested, step, earliest, remaining, rules, due)
        if rules.pace is not None and (left or (limit is not None and chosen[-1][1] > limit)):
            rules = rules.without_pacing()
            unpaced, unpaced_left = choose(rested, step, earliest, remaining, rules, due)
            if unpaced_left <= left:
                chosen, left = unpaced, unpaced_left
        if left and due is None:
            return [], over_block_limit(rules.block) if rules.block and too_long(step, remaining, rules.block) else ""
        parts = [PartPlan(start, end) for start, end in chosen]
        self._claim(parts)
        if parts:
            first = parts[0]
            if first.start > earliest + SLOT:
                reason = why_later(
                    self.timeline, rested, earliest, first.start, first.end - first.start, self.limits, rules
                )
            parts[0] = replace(first, why=reason)  # a later part simply follows the free time after the first
        if left and due is not None:
            self.progress.missed = due
            parts += self._without_room(step, left, stretch, due)
        return parts, ""

    def _without_room(self, step: StepSpec, left: timedelta, stretch: Stretch, due: datetime) -> list[PartPlan]:
        """The last `left` of a stretch, which doesn't fit before the pin at `due`, cut where its parts were (so
        each stays the part it was). It takes no time: the pieces stand right before the pin, and before the work
        queued behind them, where you can see them."""
        block = self.rules.block
        if block is not None and left > block and not step.splittable:
            why = over_block_limit(block)
        else:
            why = no_room_before(due, self.tz)
        lengths = [part.length for part in stretch.stored] if step.splittable else []
        unseen = stretch.work - sum(lengths, timedelta())  # work that had no part yet
        while unseen > timedelta():
            lengths.append(min(unseen, block) if block is not None and step.splittable else unseen)
            unseen -= lengths[-1]
        shortest = timedelta(minutes=step.min_part_minutes)
        begin = due - stretch.behind - stretch.work  # where the stretch would begin if it ended at the pin
        upto = stretch.work - left  # how much of it is covered: at first, by the parts that do fit
        reached = timedelta()
        pieces: list[PartPlan] = []
        for length in lengths:
            reached = min(reached + length, stretch.work)
            if reached <= upto or (reached < stretch.work and reached - upto < shortest):
                continue  # placed already, or too little to stand alone: it goes with the next one
            pieces.append(PartPlan(begin + upto, begin + reached, late=True, no_room=True, why=why))
            upto = reached
        return pieces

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
                no_room=part.no_room,
                done=part.done,
                part_id=part.pk,
                pinned=part.pinned,
                why=part.why,
            )
            for number, part in enumerate(placement.parts, start=1)
        )
