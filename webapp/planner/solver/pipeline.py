"""The top of the solver: serve every series in priority order, then search for an order that misses fewer
deadlines."""

import logging
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta, tzinfo
from typing import Any

from .chain import ChainPlacer, finished_parts, finished_step, pinned_parts
from .explain import PINNED, explain_lateness
from .problem import LOOKBACK, Limits, OccurrenceChange, PartSpec, Problem, Retime, SeriesSpec, StepSpec
from .recurrence import Slot, is_moved, occurrence_length, slots
from .result import Event, Plan
from .timeline import Board

logger = logging.getLogger(__name__)


@dataclass
class Inputs:
    """A problem indexed for serving, so that the same series can be served in different orders."""

    series: dict[int, SeriesSpec]
    steps: dict[int, list[StepSpec]]  # series id -> its steps
    step_by_id: dict[int, StepSpec]
    parts: dict[int, list[PartSpec]]  # step id -> its stored parts, by index
    occurrence_changes: dict[tuple[int, datetime], OccurrenceChange]  # (series id, rule start) -> your change
    retimes: list[Retime]  # "this and following" changes of time
    waits: dict[int, set[int]]  # chain id -> the chains it waits for
    chains: set[int]  # ids of the chains
    now: datetime
    lo: datetime  # the first occurrence worth listing
    hi: datetime  # the horizon: nothing is placed after this
    tz: tzinfo
    limits: Limits

    def title(self, series_id: int) -> str:
        series = self.series.get(series_id)
        return series.title if series is not None else ""


def prepare(problem: Problem) -> Inputs:
    steps: dict[int, list[StepSpec]] = defaultdict(list)
    for step in problem.steps:
        steps[step.series_id].append(step)
    parts: dict[int, list[PartSpec]] = defaultdict(list)
    for part in sorted(problem.parts, key=lambda p: p.index):
        parts[part.step_id].append(part)
    chains = {series.id for series in problem.series if series.is_chain}
    waits: dict[int, set[int]] = {series.id: set() for series in problem.series}
    for chain, needs in problem.dependencies:
        if chain in chains and needs in chains and chain != needs:
            waits[chain].add(needs)
    return Inputs(
        series={series.id: series for series in problem.series},
        steps=steps,
        step_by_id={step.id: step for step in problem.steps},
        parts=parts,
        occurrence_changes={(change.series_id, change.original_start): change for change in problem.changes},
        retimes=list(problem.retimes),
        waits=waits,
        chains=chains,
        now=problem.now,
        lo=problem.now - LOOKBACK,
        hi=problem.now + problem.horizon,
        tz=problem.tz,
        limits=problem.limits,
    )


def solve(problem: Problem) -> Plan:
    """Place everything: see the package docstring for the steps."""
    inputs = prepare(problem)
    order = serving_order(list(problem.series), inputs.waits)
    return meet_deadlines(order, serve(order, inputs), inputs)


# --- 1. the order of service


def serving_order(series_list: list[SeriesSpec], waits: dict[int, set[int]]) -> list[SeriesSpec]:
    """Series in the order they are served: by priority, but a chain only after the chains it waits for.

    A chain that others wait for takes the highest priority among them, so it is not starved by series that
    rank between the two. A dependency cycle is broken at the best-ranked series and logged.
    """
    by_id = {series.id: series for series in series_list}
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
    ordered: list[SeriesSpec] = []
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


# --- 2. serving one order


def reserve_fixed_time(board: Board, order: list[SeriesSpec], inputs: Inputs) -> None:
    """Time nobody may move goes on the board first: finished work, the parts you pinned and the occurrences
    you moved. Unpinned chain work is placed around it; it never suppresses an event (see `Board`)."""
    limits = inputs.limits
    for series in order:
        if not series.is_chain:
            continue
        for step in inputs.steps[series.id]:
            own = inputs.parts.get(step.id, [])
            if step.done_at is not None:
                fixed = [(p.start, p.end) for p in finished_step(step, own).parts]
            else:
                fixed = [(p.start, p.end) for p in finished_parts(own)]
                fixed += [(p.start, p.end) for p in pinned_parts(step, own)]
            for start, end in fixed:
                board.pin(start, end, series.draining, limits, series.title)
    moved = {pk for (pk, original), change in inputs.occurrence_changes.items() if is_moved(change, original)}
    for series in order:
        if series.id not in moved or series.is_chain:
            continue
        for slot in slots(series, inputs.lo, inputs.hi, inputs.tz, inputs.retimes):
            change = inputs.occurrence_changes.get((series.id, slot.key))
            if change is not None and change.moved_to is not None and is_moved(change, slot.key):
                start = change.moved_to
                length = occurrence_length(slot, change)
                board.pin(start, start + length, series.draining, limits, series.title, charge=False)


def place_occurrence(
    series: SeriesSpec, slot: Slot, change: OccurrenceChange | None, board: Board, limits: Limits
) -> Event | None:
    """One occurrence of a single or recurring series: cancelled (None), moved by you (pinned: already on the
    board), suppressed when what was placed before it holds all of its time, or taking its time. When that
    holds only some of it, the occurrence keeps the rest and reports the overlap: you decide whether to
    shorten it, move it or leave it (the planner never guesses)."""
    if change is not None and change.moved_to is None:
        return None
    length = occurrence_length(slot, change)
    moved_to = change.moved_to if change is not None and is_moved(change, slot.key) else None
    start = moved_to or slot.start
    end = start + length
    taken = board.claimed.taken_within(start, end) if moved_to is None else []
    suppressed = sum((stop - begin for begin, stop, _ in taken), timedelta()) >= length
    overlaps: tuple[tuple[datetime, datetime, str], ...] = ()
    if suppressed:
        why = f"overridden by {taken[0][2] or 'something of higher priority'}"
    elif moved_to is not None:
        why = PINNED
    else:
        overlaps = tuple((begin, stop, label or "something of higher priority") for begin, stop, label in taken)
        why = "; ".join(
            f"overlaps {label} {begin.astimezone(board.tz):%H:%M}-{stop.astimezone(board.tz):%H:%M}"
            for begin, stop, label in overlaps
        )
        cursor = start
        for begin, stop, _ in taken:  # fixed events use no budget; the overlap is already held
            if cursor < begin:
                board.claim(cursor, begin, series.draining, limits, series.title, charge=False)
            cursor = stop
        if cursor < end:
            board.claim(cursor, end, series.draining, limits, series.title, charge=False)
    return Event(
        series.id,
        start,
        end,
        suppressed=suppressed,
        moved_from=slot.start if moved_to is not None else None,
        key=slot.key,
        natural_minutes=round(slot.length.total_seconds() / 60),
        change_id=change.id if change is not None else None,
        pinned=moved_to is not None,
        why=why,
        overlaps=overlaps,
    )


def serve(order: list[SeriesSpec], inputs: Inputs) -> Plan:
    """Place every series in this order: each takes the time it needs from what the ones before it left."""
    board = Board(inputs.tz)
    reserve_fixed_time(board, order, inputs)
    result = Plan(
        order=[series.id for series in order],
        waiting_for={pk: sorted(needs) for pk, needs in inputs.waits.items() if needs},
        limits=inputs.limits,
    )
    chain_end: dict[int, datetime] = {}  # when each placed chain's last step ends
    chain_failed: set[int] = set()  # chains with a step that fits nowhere
    for series in order:
        if not series.is_chain:
            for slot in slots(series, inputs.lo, inputs.hi, inputs.tz, inputs.retimes):
                change = inputs.occurrence_changes.get((series.id, slot.key))
                event = place_occurrence(series, slot, change, board, inputs.limits)
                if event is not None:
                    result.events.append(event)
            continue
        needs = inputs.waits[series.id]
        own_steps = inputs.steps[series.id]
        ChainPlacer(
            series,
            inputs.parts,
            board,
            inputs.now,
            inputs.hi,
            inputs.limits,
            result,
            waits_until=max((chain_end[need] for need in needs if need in chain_end), default=None),
            waits_for_titles=[inputs.title(need) for need in sorted(needs)],
            blocked=any(need in chain_failed for need in needs),
        ).place(own_steps)
        placed = [result.placements[step.id] for step in own_steps]
        if any(placement.unplaceable for placement in placed):
            chain_failed.add(series.id)
        ends = [placement.end for placement in placed if placement.end is not None]
        if ends:
            chain_end[series.id] = max(ends)
    result.events.sort(key=lambda event: event.start)
    return result


# --- 3. deadlines before priority


def score(result: Plan) -> tuple[int, int]:
    """Smaller is better: steps that fit nowhere, then steps that end after their deadline."""
    return len(result.unplaceable), len(result.late)


def prerequisites(pk: int, waits: dict[int, set[int]]) -> set[int]:
    """The chains `pk` waits for, directly or through others."""
    found: set[int] = set()
    frontier = set(waits[pk])
    while frontier:
        found |= frontier
        frontier = {need for chain in frontier for need in waits[chain]} - found
    return found


def orders_moving_up(
    order: list[SeriesSpec], group: set[int], blockers: set[int], inputs: Inputs
) -> Iterator[tuple[list[str], list[SeriesSpec]]]:
    """Orders where `group` (kept in its own order) is served just before the chain ahead of it, then the one
    before that, and so on, with the titles that moved. It stops at a fixed event, which outranks the group, and
    at a blocker."""
    members = [series for series in order if series.id in group]
    ahead = order.index(members[0])
    while ahead > 0 and order[ahead - 1].id in inputs.chains and order[ahead - 1].id not in blockers:
        ahead -= 1
        yield (
            [series.title for series in members],
            [*order[:ahead], *members, *(series for series in order[ahead:] if series.id not in group)],
        )


def late_chains(result: Plan, inputs: Inputs) -> set[int]:
    return {inputs.step_by_id[step].series_id for step in result.late}


def orders_to_try(
    order: list[SeriesSpec], late: Plan, inputs: Inputs
) -> Iterator[tuple[int, list[str], list[SeriesSpec]]]:
    """Orders in which a late chain is served earlier, nearest move first: the chain alone (past chains it
    does not wait for), or together with every chain it waits for. Yields the late chain, what moved, the order."""
    position = {series.id: index for index, series in enumerate(order)}
    for chain in sorted(late_chains(late, inputs), key=position.__getitem__):
        needs = prerequisites(chain, inputs.waits)
        for movers, moved in orders_moving_up(order, {chain}, needs, inputs):
            yield chain, movers, moved
        if needs:
            for movers, moved in orders_moving_up(order, {chain, *needs}, set(), inputs):
                yield chain, movers, moved


def late_names(result: Plan, inputs: Inputs) -> str:
    """The first late steps, for people: "Series – Step"."""
    steps = [inputs.step_by_id[pk] for pk in result.late[:3]]
    return ", ".join(f"{inputs.title(step.series_id)} – {step.title}" for step in steps)


def meet_deadlines(order: list[SeriesSpec], result: Plan, inputs: Inputs) -> Plan:
    """Deadlines come before priority: while a step would end after its deadline, try serving its chain
    earlier, and keep the first order that leaves fewer steps late (or unplaceable). Equal keeps priority."""
    best = result
    tries = 0
    tried: dict[int, list[str]] = {}  # late chain -> orders that tied instead of improving
    improved = True
    while best.late and improved and tries < inputs.limits.tries:
        improved = False
        for chain, movers, candidate_order in orders_to_try(order, best, inputs):
            if tries >= inputs.limits.tries:
                break
            tries += 1
            candidate = serve(candidate_order, inputs)
            if score(candidate) < score(best):
                order, best, improved = candidate_order, candidate, True
                tried = {}
                break
            if score(candidate) == score(best) and set(candidate.late) != set(best.late):
                text = f"Putting {' and '.join(movers)} first would make {late_names(candidate, inputs)} late instead."
                if text not in tried.setdefault(chain, []) and len(tried[chain]) < 2:
                    tried[chain].append(text)
    if best.late:
        overdue = {  # not the chains that are only late for a pin: their deadline is no problem
            inputs.step_by_id[pk].series_id
            for pk in best.late
            if any(part.late and not part.no_room for part in best.placements[pk].parts)
        }
        deadlines = {pk: s.deadline for pk, s in inputs.series.items() if s.deadline is not None and pk in overdue}
        explain_lateness(best, late_chains(best, inputs), tried, deadlines, inputs.tz)
    return best
