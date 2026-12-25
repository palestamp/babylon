"""Writing the plan down: every step's parts in order, what is late or has no place, and why a part is where it is."""

from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import replace
from datetime import timedelta

from .chains import Server
from .explain import clock, in_minutes, lateness, no_room_before, order_note, over_block_limit
from .grid import GRID, NEVER, Piece
from .problem import StepSpec
from .result import Event, PartPlan, Placement, Plan
from .timeline import at_local


def write_down(chains: Server, events: Sequence[Event]) -> Plan:
    inputs = chains.inputs
    waiting = {pk: sorted(needs) for pk, needs in inputs.waits.items() if needs}
    plan = Plan(events=list(events), waiting_for=waiting, limits=inputs.limits)
    for pk in chains.order:
        ChainWriter(chains, plan, pk).write()
    plan.events.sort(key=lambda event: event.start)
    return plan


class ChainWriter:
    """Writes down one chain."""

    def __init__(self, chains: Server, plan: Plan, pk: int) -> None:
        self.chains, self.plan, self.pk = chains, plan, pk
        self.series = chains.inputs.series[pk]
        self.laid = chains.laid[pk]
        self.at, self.tz = chains.clock, chains.inputs.tz
        self.tasks = {task.step.id: task for task in chains.tasks(pk)}

    def write(self) -> None:
        steps = self.chains.steps[self.pk]
        no_place = self._no_place()
        ends, before = 0, 0  # when the steps so far end, and the position of the last of them
        for step in steps:
            pieces = [*self.chains.held[step.id], *(p for p in self.laid.pieces if p.step == step.id)]
            if step.done_at is None:
                pieces.sort(key=lambda piece: piece.start)
            parts = []
            for number, piece in enumerate(pieces):
                parts.append(self._part(step, piece, pieces[:number], ends, before))
            if step.id in no_place:
                held = self.at.moment(self.tasks[step.id].ends)
                parts.insert(sum(part.start < held for part in parts), no_place[step.id])
            self._place(step, parts)
            if pieces and max(piece.end for piece in pieces) > ends:
                ends, before = max(piece.end for piece in pieces), step.position
        if any(step.id in self.plan.late for step in steps):
            self._explain_lateness()

    def _part(self, step: StepSpec, piece: Piece, earlier: list[Piece], ends: int, before: int) -> PartPlan:
        """One part that has its time. `ends`: when the steps before it end; `before`: the last of those steps."""
        part = piece.plan
        if part is None:
            why = self._why(step, piece, earlier, ends, before)
            part = PartPlan(self.at.moment(piece.start), self.at.moment(piece.end), why=why)
        elif part.pinned and not part.done and piece.start < ends:
            part = replace(part, why=part.why + order_note(before, self.at.moment(ends), self.tz))
        return replace(part, late=not part.done and piece.end > self.chains.due(step))

    def _no_place(self) -> dict[int, PartPlan]:
        """Work that doesn't fit in front of what you placed by hand stands right before it, where you can see it."""
        behind: dict[int, int] = defaultdict(int)  # held work -> minutes already standing in front of it
        found = {}
        for step in reversed(self.chains.steps[self.pk]):
            squeezed = self.laid.squeezed.get(step.id)
            if squeezed:
                held = self.tasks[step.id].ends
                until = held - behind[held]
                behind[held] += squeezed
                why = self._too_long(step) or no_room_before(self.at.moment(held), self.tz)
                start, end = self.at.moment(until - squeezed), self.at.moment(until)
                found[step.id] = PartPlan(start, end, late=True, no_room=True, why=why)
        return found

    def _too_long(self, step: StepSpec) -> str:
        longest = self.chains.bounds.max_part
        if step.splittable or step.duration_minutes <= longest:
            return ""
        return over_block_limit(timedelta(minutes=longest))

    def _no_label_time(self) -> str:
        return f'no room in "{self.series.label.name}"' if self.series.label is not None else ""

    def _place(self, step: StepSpec, parts: list[PartPlan]) -> None:
        stored = self.chains.inputs.parts.get(step.id, [])
        free = iter([part.id for part in stored if part.id not in {part.pk for part in parts}])
        parts = [part if part.pk is not None or part.done else replace(part, pk=next(free, None)) for part in parts]
        unplaced = step.id in self.laid.unplaced
        timed = [] if unplaced else [part for part in parts if not part.no_room]
        reasons = [f"{in_minutes(p.length)} min: {p.why}" for p in parts if p.no_room]
        self.plan.placements[step.id] = Placement(
            min((part.start for part in timed), default=None),
            max((part.end for part in timed), default=None),
            unplaceable=unplaced,
            parts=tuple(parts),
            late=any(part.late for part in parts),
            reason=self._too_long(step) or self._no_label_time() if unplaced else "".join(reasons),
        )
        if unplaced:
            self.plan.unplaceable.append(step.id)
        if any(part.late for part in parts):
            self.plan.late.append(step.id)
        self.plan.events += [
            Event(
                self.pk,
                part.start,
                part.end,
                step_id=step.id,
                part=number,
                parts=len(parts),
                late=part.late,
                no_room=part.no_room,
                done=part.done,
                part_id=part.pk,
                pinned=part.pinned,
                why=part.why,
            )
            for number, part in enumerate(parts, start=1)
        ]

    # --- why a part is where it is

    def _why(self, step: StepSpec, piece: Piece, earlier: list[Piece], ends: int, before: int) -> str:
        """What sets its earliest time, when it has that; otherwise the first thing in its way."""
        series, chains = self.series, self.chains
        bounds = [(chains.now, "the first free time from now")]
        if series.not_before:
            bounds.append(
                (self.at.minute_after(series.not_before), f"the chain starts {clock(series.not_before, self.tz)}")
            )
        if step.not_before:
            bounds.append(
                (self.at.minute_after(step.not_before), f"the step is not before {clock(step.not_before, self.tz)}")
            )
        if step.pinned_not_before:
            moved = step.pinned_not_before
            bounds.append((self.at.minute_after(moved), f"you moved it: not before {clock(moved, self.tz)}"))
        needs = chains.inputs.waits[self.pk]
        if needs:
            titles = sorted(chains.inputs.title(need) or "another chain" for need in needs)
            bounds.append((max(chains.end_of(need) for need in needs), f"it waits for {', '.join(titles)}"))
        if ends:
            bounds.append((ends, f"right after step {before}"))
        if earlier:  # it follows the part before it; only a wait you asked for, or another day, is news
            ended = max(p.end for p in earlier)
            if step.pinned_not_before:
                wait = self.at.minute_after(step.pinned_not_before)
                if ended < wait <= piece.start < wait + GRID:
                    return f"you asked for it not before {clock(step.pinned_not_before, self.tz)}"
            last = self.at.day(ended)
            return self._tiring(step, last, piece) if self.at.day(piece.start) != last else ""
        earliest, reason = max(bounds, key=lambda bound: bound[0])
        if piece.start < earliest + GRID:
            return reason
        return next(filter(None, self._in_the_way(step, piece, earliest)))

    def _in_the_way(self, step: StepSpec, piece: Piece, earliest: int) -> Iterator[str]:
        series, at = self.series, self.at
        day = at.day(earliest)
        date = at.days[day]
        if str(date.weekday()) not in series.allowed_weekdays:
            yield f"{date:%A} is not one of this chain's days"
        if series.window_start and earliest < at.minute(at_local(date, series.window_start, self.tz)):
            yield f"this chain's window opens at {series.window_start:%H:%M}"
        if series.window_end and earliest >= at.minute(at_local(date, series.window_end, self.tz)):
            yield f"that day's window ended at {series.window_end:%H:%M}"
        yield self._label_closed(earliest)
        if at.day(piece.start) != day:  # pushed to another day: how tiring that day is comes first
            yield self._tiring(step, day, piece)
        yield self._taken(piece, earliest)
        yield f"the first free stretch of {piece.length} min"

    def _label_closed(self, minute: int) -> str:
        """The chain's label doesn't lie on this minute."""
        label, calendar = self.series.label, self.chains.calendar
        if label is None:
            return ""
        if label.all_time:
            for other in label.outside:
                until = next((end for start, end in calendar.times(other) if start <= minute < end), None)
                if until is not None:
                    return f'"{other.name}" until {self._time(until)}, and "{label.name}" leaves that out'
            return ""
        ahead = next(((start, end) for start, end in calendar.times(label) if end > minute), None)
        if ahead is None or ahead[0] <= minute:
            return ""
        return f'the next "{label.name}" starts {clock(self.at.moment(ahead[0]), self.tz)}'

    def _tiring(self, step: StepSpec, day: int, piece: Piece) -> str:
        chains, name = self.chains, f"{self.at.days[day]:%a}"
        load = chains.calendar.load.get(day, 0)
        shortest = self.tasks[step.id].smallest
        if self.series.draining and load + shortest > (energy := chains.bounds.energy(day)):
            return f"{name} has no room left in the {energy} min daily budget"
        if chains.hurries(piece, self.tasks):
            return ""  # no day is too tiring for it
        if self.series.draining and load:
            return f"{name} is tiring enough already"
        if chains.is_spread(self.pk) and any(self.at.day(p.start) == day for p in self.laid.pieces):
            return f"spread evenly: {name} already has its share"
        return ""

    def _taken(self, piece: Piece, minute: int) -> str:
        """What holds a minute, or the rest it falls in."""
        chains, title = self.chains, self.chains.inputs.title
        around = [(e.start, e.end, e.rest if e.draining else 0, title(e.series)) for e in chains.calendar.events]
        near = chains.calendar.pieces.get(self.at.day(minute), [])
        around += [(p.start, p.end, p.free_after - p.end, title(p.chain)) for p in near if p is not piece]
        for start, end, rest, label in around:
            if start <= minute < end:
                text = f"{label or 'something of higher priority'} until {self._time(end)}"
                return text + (f", then {rest} min rest" if rest and piece.draining else "")
        for _, end, rest, label in around:
            if piece.draining and end <= minute < end + rest:
                return f"resting after {label or 'the last block'} until {self._time(end + rest)}"
        return ""

    def _time(self, minute: int) -> str:
        return f"{self.at.moment(minute):%H:%M}"

    # --- why it is late

    def _explain_lateness(self) -> None:
        deadline = self.series.deadline
        notes = self.plan.notes.setdefault(self.pk, [])
        if deadline is not None:
            todo, free = self.chains.time_before(self.pk, self.at.minute(deadline))
            if todo:
                notes.append(lateness(timedelta(minutes=todo), timedelta(minutes=free), deadline, self.tz))
        for step in self.chains.steps[self.pk]:
            if step.id in self.plan.late and step.deadline is not None and self.chains.due(step) < NEVER:
                notes.append(f"step {step.position} is due {clock(self.at.moment(self.chains.due(step)), self.tz)}")
        if not notes:
            del self.plan.notes[self.pk]
