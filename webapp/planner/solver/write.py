"""Writing the plan down: every step's parts in order, what is late or has no place, and why a part is where it is."""

from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import replace
from datetime import datetime, timedelta

from .chains import Server
from .explain import (
    BALANCED,
    NO_TIME_MATCHES,
    SPREAD,
    Times,
    counted,
    day_name,
    first_available,
    in_minutes,
    lateness,
    no_room_before,
    order_note,
    over_block_limit,
    quoted,
    too_tiring,
)
from .grid import GRID, NEVER, Piece
from .problem import StepSpec
from .result import Event, PartPlan, Placement, Plan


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
        ends, before = 0, ""  # when the steps so far end, and the last of them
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
                ends, before = max(piece.end for piece in pieces), self._name(step)
        if any(step.id in self.plan.late for step in steps):
            self._explain_lateness()

    def _part(self, step: StepSpec, piece: Piece, earlier: list[Piece], ends: int, before: str) -> PartPlan:
        """One part that has its time. `ends`: when the steps before it end; `before`: the last of those steps."""
        part = piece.plan
        if part is None:
            why = self._why(step, piece, earlier, ends, before)
            part = PartPlan(self.at.moment(piece.start), self.at.moment(piece.end), why=why)
        elif part.pinned and not part.done and piece.start < ends:
            part = replace(part, why=part.why + order_note(before, self.at.moment(ends), self._beside(piece.start)))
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
                why = self._too_long(step) or no_room_before(self.at.moment(held), self._beside(until))
                start, end = self.at.moment(until - squeezed), self.at.moment(until)
                found[step.id] = PartPlan(start, end, late=True, no_room=True, why=why)
        return found

    def _too_long(self, step: StepSpec) -> str:
        longest = self.chains.bounds.max_part
        if step.splittable or step.duration_minutes <= longest:
            return ""
        return over_block_limit(timedelta(minutes=longest))

    def _no_time(self, step: StepSpec) -> str:
        """Said of the first step without a place: the later ones only wait for it."""
        if step.id != next(s.id for s in self.chains.steps[self.pk] if s.id in self.laid.unplaced):
            return ""
        if step.id not in self.tasks:  # the project waits for one that has no time itself
            return f"{self._prerequisites()} must be completed first."
        begins = self.tasks[step.id].begins
        if not any(gap.end > begins for gap in self.chains.calendar.gaps(self.series)):
            return NO_TIME_MATCHES
        label = self.series.label
        return f"There isn't enough time in the “{label.name}” schedule." if label is not None else ""

    def _prerequisites(self) -> str:
        inputs = self.chains.inputs
        return quoted(sorted(inputs.title(need) or "Another project" for need in inputs.waits[self.pk]))

    def _name(self, step: StepSpec) -> str:
        return quoted([step.title]) if step.title else "The previous step"

    def _beside(self, start: int) -> Times:
        """How to say when something is, next to a block that starts then."""
        return Times(self.chains.inputs.now, self.at.moment(start), self.tz)

    def _place(self, step: StepSpec, parts: list[PartPlan]) -> None:
        stored = self.chains.inputs.parts.get(step.id, [])
        free = iter([part.id for part in stored if part.id not in {part.pk for part in parts}])
        parts = [part if part.pk is not None or part.done else replace(part, pk=next(free, None)) for part in parts]
        unplaced = step.id in self.laid.unplaced
        timed = [] if unplaced else [part for part in parts if not part.no_room]
        reasons = [
            p.why if len(parts) == 1 else f"{counted(in_minutes(p.length), 'minute')} couldn't be scheduled. {p.why}"
            for p in parts
            if p.no_room
        ]
        self.plan.placements[step.id] = Placement(
            min((part.start for part in timed), default=None),
            max((part.end for part in timed), default=None),
            unplaceable=unplaced,
            parts=tuple(parts),
            late=any(part.late for part in parts),
            reason=self._too_long(step) or self._no_time(step) if unplaced else " ".join(reasons),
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

    def _why(self, step: StepSpec, piece: Piece, earlier: list[Piece], ends: int, before: str) -> str:
        """What sets its earliest time, when it has that; otherwise the first thing in its way."""
        series, chains, times = self.series, self.chains, self._beside(piece.start)
        bounds = [(chains.now, first_available(piece.length))]
        if series.not_before:
            said = f"This project can't start before {times.start(series.not_before)}."
            bounds.append((self.at.minute_after(series.not_before), said))
        if step.not_before:
            said = f"This step can't start before {times.start(step.not_before)}."
            bounds.append((self.at.minute_after(step.not_before), said))
        if step.pinned_not_before:
            said = f"You chose to resume {times.resumes(step.pinned_not_before)}."
            bounds.append((self.at.minute_after(step.pinned_not_before), said))
        needs = chains.inputs.waits[self.pk]
        if needs:
            said = f"{self._prerequisites()} must be completed first."
            bounds.append((max(chains.end_of(need) for need in needs), said))
        if ends:
            bounds.append((ends, f"{before} must be completed first."))
        if earlier:  # it follows the part before it; only a wait you asked for, or another day, is news
            ended = max(p.end for p in earlier)
            if step.pinned_not_before:
                wait = self.at.minute_after(step.pinned_not_before)
                if ended < wait <= piece.start < wait + GRID:
                    return f"You chose to resume {times.resumes(step.pinned_not_before)}."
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
            yield f"This project isn't scheduled on {date:%A}s."
        yield self._label_closed(earliest, piece)
        if at.day(piece.start) != day:  # pushed to another day: how tiring that day is comes first
            yield self._tiring(step, day, piece)
        yield self._taken(piece, earliest)
        yield first_available(piece.length)

    def _label_closed(self, minute: int, piece: Piece) -> str:
        """The chain's label doesn't lie on this minute."""
        label, calendar, times = self.series.label, self.chains.calendar, self._beside(piece.start)
        if label is None:
            return ""
        if label.all_time:
            for other in label.outside:
                until = next((end for start, end in calendar.times(other) if start <= minute < end), None)
                if until is not None:
                    return f"Your {label.name} schedule excludes {other.name} until {times.until(self._moment(until))}."
            return ""
        ahead = next(((start, end) for start, end in calendar.times(label) if end > minute), None)
        if ahead is None or ahead[0] <= minute:
            return ""
        return f"Your {label.name} schedule begins {times.at(self._moment(ahead[0]))}."

    def _tiring(self, step: StepSpec, day: int, piece: Piece) -> str:
        """Why it isn't on an earlier day. Another day is only called lighter when it is."""
        chains = self.chains
        today = self.at.days[self.at.day(chains.now)]
        load = chains.calendar.load.get(day, 0)
        needs = self.tasks[step.id].smallest
        if self.series.draining and load + needs > (energy := chains.bounds.energy(day)):
            exact = needs == piece.length
            return too_tiring(day_name(self.at.days[day], today), energy - load, needs, exact=exact)
        if chains.hurries(piece, self.tasks):
            return ""  # no day is too tiring for it
        if self.series.draining and load:
            there = self.at.day(piece.start)
            lighter = chains.calendar.load.get(there, 0) - piece.length < load
            return f"{day_name(self.at.days[there], today)} has less draining work scheduled." if lighter else BALANCED
        if chains.is_spread(self.pk) and any(self.at.day(p.start) == day for p in self.laid.pieces):
            return SPREAD
        return ""

    def _taken(self, piece: Piece, minute: int) -> str:
        """What holds a minute, or the rest it falls in."""
        chains, title, times = self.chains, self.chains.inputs.title, self._beside(piece.start)
        around = [(e.start, e.end, e.rest if e.draining else 0, title(e.series)) for e in chains.calendar.events]
        near = chains.calendar.pieces.get(self.at.day(minute), [])
        around += [(p.start, p.end, p.free_after - p.end, title(p.chain)) for p in near if p is not piece]
        around = [(start, end, rest if piece.draining else 0, label) for start, end, rest, label in around]
        for inside in (True, False):  # in the activity itself, or only in the rest after it
            for start, end, rest, label in around:
                if start <= minute < end if inside else end <= minute < end + rest:
                    name = quoted([label]) if label else "another activity"
                    if rest:
                        return f"Rest after {name} ends {times.at(self._moment(end + rest))}."
                    return f"{name[:1].upper()}{name[1:]} is scheduled until {times.until(self._moment(end))}."
        return ""

    def _moment(self, minute: int) -> datetime:
        return self.at.moment(minute)

    # --- why it is late

    def _explain_lateness(self) -> None:
        deadline = self.series.deadline
        notes = self.plan.notes.setdefault(self.pk, [])
        if deadline is not None:
            todo, free = self.chains.time_before(self.pk, self.at.minute(deadline))
            if todo:
                notes.append(lateness(timedelta(minutes=todo), timedelta(minutes=free)))
        for step in self.chains.steps[self.pk]:
            due = self.chains.due(step)
            if step.id in self.plan.late and step.deadline is not None and due < NEVER:
                notes.append(f"{self._name(step)} is due {self._beside(self.chains.now).due(self._moment(due))}.")
        if not notes:
            del self.plan.notes[self.pk]
