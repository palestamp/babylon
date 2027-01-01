"""What fixing a block at a time would run into, said before it is done: events and other fixed blocks under it, the day's
energy, and the rest around it. Saves nothing and plans nothing: work that the planner may still move is left out, as it
makes room by itself."""

from collections.abc import Iterator
from datetime import datetime, time, timedelta

from django.utils import timezone

from ..models import StepPart
from ..solver import day_name, in_minutes, quoted
from ..solver.grid import Clock
from .scheduler import Occurrence, Plan
from .windows import lasting


def _called(occurrence: Occurrence) -> str:
    return quoted([occurrence.step.title if occurrence.step is not None else occurrence.series.title])


def _held(plan: Plan, part: StepPart) -> list[Occurrence]:
    """What keeps its time whatever the planner does next, besides the block itself."""
    return [
        o
        for o in plan.occurrences
        if o.takes_time and (o.step is None or o.pinned or o.done) and (o.step is None or o.part_pk != part.pk)
    ]


def _conflicts(held: list[Occurrence], start: datetime, end: datetime) -> Iterator[str]:
    for other in held:
        shared = min(end, other.end) - max(start, other.start)
        if shared > timedelta():
            yield f"This block will overlap {_called(other)} by {lasting(in_minutes(shared))}."


def _energy(plan: Plan, held: list[Occurrence], start: datetime, end: datetime) -> Iterator[str]:
    zone = timezone.get_current_timezone()
    first, last = (timezone.localdate(moment) for moment in (start, end))
    clock = Clock(datetime.combine(first, time.min, zone), last - first, zone)
    spans = [(clock.minute(o.start), clock.minute_after(o.end)) for o in held if o.end > start - timedelta(days=2)]
    before = clock.energy(spans)
    after = clock.energy([*spans, (clock.minute(start), clock.minute_after(end))])
    for index, used in sorted(after.items()):
        budget = plan.limits.daily_on(clock.days[index])
        over = used - in_minutes(budget) if budget is not None else 0
        if over > 0 and used > before.get(index, 0):
            day = day_name(clock.days[index], timezone.localdate())
            yield f"This will exceed {day}'s energy budget by {lasting(over)}."


def _rest(plan: Plan, held: list[Occurrence], start: datetime, end: datetime) -> Iterator[str]:
    """The rest it cuts short after what comes before it, and the rest it leaves itself before what comes next."""
    earlier = max((o for o in held if o.end <= start), key=lambda o: o.end, default=None)
    later = min((o for o in held if o.start >= end), key=lambda o: o.start, default=None)
    gaps = []
    if earlier is not None:
        gaps.append((start - earlier.end, earlier.end - earlier.start, f"after {_called(earlier)}"))
    if later is not None:
        gaps.append((later.start - end, end - start, f"before {_called(later)}"))
    for gap, tired, where in gaps:
        needs = plan.limits.rest_for(tired)
        if gap < needs:
            left = f"{lasting(in_minutes(gap))} of rest" if gap else "no rest"
            yield f"This leaves {left} {where}. Your settings require {lasting(in_minutes(needs))}."


def consequences(plan: Plan, part: StepPart, start: datetime, minutes: int) -> list[str]:
    """Each a sentence, for a block put at `start`. Finished work only records what happened, so it has none."""
    if part.done_at is not None:
        return []
    end, held = start + timedelta(minutes=minutes), _held(plan, part)
    said = list(_conflicts(held, start, end))
    if part.step.series.draining:
        tiring = [o for o in held if o.series.draining]
        said += [*_energy(plan, tiring, start, end), *_rest(plan, tiring, start, end)]
    return said
