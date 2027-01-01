"""The golden rules: `docs/golden-rules.md`, said exactly.

Every rule quotes the document word for word, and `test_rules` fails when a quote is no longer there or a point has no
rule. So the document comes first: change it, see the test fail, then change the rule. How rules are written is told in
`rulebook.py`; every word they may use (`Part`, `Chain`, `p.planned`, ...) is in `world.py`.
"""

from collections import defaultdict
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from itertools import combinations, groupby

from .rulebook import Checks, Rulebook, must
from .world import FOREVER, LONG_AGO, Block, Chain, Interval, Label, Part, Step, Stored, World

golden = Rulebook()
place = golden.place

HOUR = timedelta(hours=1)
FIVE_MINUTES = timedelta(minutes=5)
NOTHING = timedelta()


# ================================================================================================ words used below


def due(step: Step) -> datetime:
    """When a step has to be finished."""
    return min(step.deadline, step.chain.deadline)


def chain_due(chain: Chain) -> datetime:
    """ "A Chain's deadline is the earliest among its own and those of its unfinished Steps." """
    return min([chain.deadline, *(step.deadline for step in chain.steps if not step.done)])


def goes_first(a: Chain, b: Chain) -> bool:
    """The Chains competition rule: the earliest deadline, then priority, then the older."""
    return (chain_due(a), -a.priority, a.created) < (chain_due(b), -b.priority, b.created)


def gives_way(q: Part, p: Part) -> bool:
    """The planner placed q, its chain loses the competition, and p doesn't depend on it."""
    return q.planned and q.chain not in p.chain.needs and goes_first(p.chain, q.chain)


def giving_way(world: World, p: Part) -> list[Part]:
    return [q for q in world.parts if gives_way(q, p)]


def goes_before(q: Part, p: Part) -> bool:
    """The planner placed q, its chain would go before that of p, and p doesn't depend on it."""
    return q.planned and q.chain is not p.chain and q.chain not in p.chain.needs and not gives_way(q, p)


def meets(q: Part, x: Part) -> bool:
    """They are in each other's way, or tire the same day."""
    return clash(q, x) or (q.draining and x.draining and q.day == x.day)


def smallest(step: Step) -> timedelta:
    """The smallest part a step may be cut into."""
    return min(step.min_part, step.left)


def piece(p: Part) -> timedelta:
    """The least of a part that can go elsewhere without leaving a crumb."""
    return smallest(p.step) if p.length >= 2 * smallest(p.step) else p.length


def room_for_remainder(world: World, thing: Step | Part) -> list[Part]:
    """A legal place for the next part, or else the planned parts of the step, when cutting them again makes all of it fit.
    For example, 90 minutes left after a 60-minute part fit nowhere, but 50 + 50 + 50 may."""
    trial = world.trial(thing)
    step = trial.step
    planned = [p for p in step.parts if p.planned]
    waiting = thing.length if isinstance(thing, Part) else step.left - sum((p.length for p in planned), NOTHING)
    minimum = smallest(step)
    length = minimum if waiting >= 2 * minimum else waiting
    start, end = earliest(trial), latest(trial)
    single = place(world, thing, start, end, length, where=lambda x: x.end <= end)
    if single is not None:
        return [single]
    total = waiting + sum((p.length for p in planned), NOTHING)
    if planned and could_be_cut(world, planned, total, world.horizon):
        return planned  # these, cut in another way
    return []


def could_be_cut(world: World, own: list[Part], work: timedelta, until: datetime) -> bool:
    """Whether this much work of a step fits before `until` in place of its `own` planned parts. Goes from one
    start to the next and keeps every amount that can be done by then, as the bits of a number (bit n: n minutes)."""
    minute = timedelta(minutes=1)
    first, gone = own[0], frozenset(own)
    after = [q.start for q in first.later if q.step is not first.step and not q.no_place]
    until = min([until, *after, *(chain.next_start for chain in first.chain.waited_by)])
    shortest, longest = smallest(first.step), min(work, world.limits.max_part)
    done = 1  # what can be done on the days so far
    days = groupby(golden.places(world, first, earliest(first), until, shortest, without=gone), key=lambda x: x.day)
    for day, places in days:
        today = 1  # what can be done today by the start that is looked at...
        coming: dict[datetime, int] = defaultdict(int)  # ...and what only counts from a later one
        for x in places:
            if x.end > until or (x.draining and world.day(x.start - most_rest(world)) != day):
                continue  # (right after midnight it may need rest from the day before)
            for moment in [moment for moment in coming if moment <= x.start]:
                today |= coming.pop(moment)
            if x.draining:
                energy = (world.limits.energy(day) - (load(x, without=gone) - x.length)) // minute
            else:
                energy = work // minute
            within = (1 << (max(0, min(energy, work // minute)) + 1)) - 1
            length = shortest
            while length <= longest and x.start + length <= until:
                if length > shortest and not place(world, first, x.start, x.start + FIVE_MINUTES, length, without=gone):
                    break
                x.end = x.start + length
                free = x.end + (rest_after(x) if x.draining else NOTHING)
                coming[free] |= today << (length // minute) & within
                length += FIVE_MINUTES
        for more in coming.values():
            today |= more
        reached = done
        for minutes in range(today.bit_length()):
            if today >> minutes & 1:
                reached |= done << minutes
        done = reached & ((1 << (work // minute + 1)) - 1)
        if done >> (work // minute) & 1:
            return True
    return False


def earliest(p: Part) -> datetime:
    """The first moment a part could start: everything it comes after has ended."""
    before = [q.end for q in p.earlier if not q.no_place] + [chain.end for chain in p.chain.waits_for]
    return max([p.world.now, p.chain.min_start, p.step.min_start, *before])


def latest(p: Part) -> datetime:
    """The last moment it could end: before everything that comes after it."""
    after = [q.start for q in p.later if not q.no_place] + [chain.next_start for chain in p.chain.waited_by]
    return min([p.world.horizon, *after])


def shifts_until(p: Part, length: timedelta) -> datetime:
    """The latest finish when later parts move up to take each other's places. Crossing a step boundary
    requires equal lengths to preserve both steps' durations. No on-time work may become late."""
    until = min([p.world.horizon, *(chain.next_start for chain in p.chain.waited_by)])
    if p.end <= due(p.step):
        until = min(until, due(p.step))
    for q in p.later:
        if not q.planned or (q.step is not p.step and q.length != length):
            until = min(until, q.start)
        elif q.end <= due(q.step):
            until = min(until, due(q.step))
    return until


def work_on(parts: list[Part], day: date) -> timedelta:
    """Draining work of these parts on a day."""
    return sum((q.world.time_on(q, day) for q in parts if q.draining), NOTHING)


def load(p: Part, without: frozenset[Part] = frozenset()) -> timedelta:
    """The trial part replaces the original, excluding any work making way for it."""
    return p.world.energy_used(p.day, extra=p, without=without | p.gone)


def day_load(p: Part) -> timedelta:
    """How tiring that day is as the plan has it, whoever might go there or leave."""
    return p.world.energy_used(p.day)


def is_late(step: Step) -> bool:
    return any(q.planned and q.end > due(step) for q in step.parts)


def hurries(p: Part) -> bool:
    """Its step is late, or a later one of its chain: then it goes as soon as it can, however tiring the day gets."""
    return any(is_late(step) for step in p.chain.steps if step is p.step or step.position > p.step.position)


def as_light(x: Part, p: Part) -> bool:
    """Being at x instead of p doesn't make a day more tiring than the day of p is now. ("Up to a certain threshold": a
    day with one smallest part is never too tiring.)"""
    if not p.draining or x.day == p.day or hurries(p):
        return True
    # Compare both days without the parts making way for x.
    return load(x) <= max(load(p, without=x.gone), smallest(p.step))


def sooner(world: World, p: Part) -> Part | None:
    """A place for the same part, earlier, with nothing else moved."""
    earlier = world.remember(
        p, lambda: (x for x in golden.places(world, p, earliest(p), p.start, p.length) if as_light(x, p))
    )
    return next(earlier, None)


def uncapped_rest(b: Block) -> timedelta:
    """The rest a draining block earns, rounded up to 5 minutes."""
    return rounded_rest(b.world, b.length)


def rounded_rest(world: World, length: timedelta) -> timedelta:
    per_hour = timedelta(minutes=world.problem.limits.rest_per_hour)
    return -(-(length * (per_hour / HOUR)) // FIVE_MINUTES) * FIVE_MINUTES


def most_rest(world: World) -> timedelta:
    limits = world.problem.limits
    return limits.max_rest if limits.rest_per_hour else timedelta()


def rest_after(b: Block) -> timedelta:
    return min(uncapped_rest(b), most_rest(b.world))


def clash(a: Part, b: Part) -> bool:
    """Two parts can't both be there: they overlap, or leave too little rest."""
    tired = a.draining and b.draining and a.start < b.end + rest_after(b) and b.start < a.end + rest_after(a)
    return a.overlaps(b) or tired


def ways_out(world: World, q: Part, taken: list[Part], p: Part) -> Iterator[Part]:
    """Places q can have instead, with p and others at `taken`: in time, and without making that day heavier (unless both
    are late work). Its later parts may move up, as in `shifts_until`. A deadline that is missed already can't be missed
    again."""
    length = min(q.length, world.limits.max_part)
    until = shifts_until(q, length)

    both_late = hurries(p) and hurries(q)
    days: dict[date, bool] = {}  # (the same at any hour of a day)

    def light(y: Part) -> bool:
        if y.day not in days:
            most = world.limits.energy(y.day) if both_late else max(day_load(y), smallest(q.step))
            days[y.day] = not q.draining or load(y) + work_on(taken, y.day) <= most
        return days[y.day]

    # (the same whatever is taken, so they are only looked for once)
    places = world.remember(
        (q, p), lambda: (y for y in golden.places(world, q, earliest(q), until, length, without=[p]) if y.end <= until)
    )
    return (y for y in places if light(y) and not any(clash(y, x) for x in taken))


def can_make_way(world: World, others: list[Part], taken: list[Part], p: Part) -> bool:
    """Each of them has a place of its own: two parts can't move to the same hour. (When several have to move, only the
    first and the last place on each day are tried together.)"""
    if not others:
        return True
    q, *rest = others
    places = ways_out(world, q, taken, p)
    if not rest:
        return any(places)
    if any(not any(ways_out(world, other, taken, p)) for other in rest):
        return False
    first: dict[date, Part] = {}
    last: dict[date, Part] = {}
    for y in places:
        first.setdefault(y.day, y)
        last[y.day] = y
    return any(can_make_way(world, rest, [*taken, y], p) for y in dict.fromkeys([*first.values(), *last.values()]))


def can_have(world: World, p: Part, x: Part, others: list[Part]) -> bool:
    """What is at x can make way for p, and what stays doesn't make that day heavier than the day p leaves."""
    in_the_way = [q for q in others if clash(q, x)]
    on_the_day = [q for q in others if q not in in_the_way and q.draining and p.draining and q.day == x.day != p.day]
    most = world.limits.energy(x.day) if hurries(p) else max(load(p), smallest(p.step))
    return any(
        (not p.draining or x.day == p.day or load(x) + work_on(stay, x.day) <= most)
        and can_make_way(world, [*in_the_way, *(q for q in on_the_day if q not in stay)], [x], p)
        for count in range(len(on_the_day), -1, -1)
        for stay in map(list, combinations(on_the_day, count))
    )


def outside_its_chain(step: Step) -> bool:
    """You gave it dates that its chain doesn't have."""
    late = step.chain.deadline < step.deadline < FOREVER
    return late or LONG_AGO < step.min_start < step.chain.min_start


def open_steps(chain: Chain) -> list[Step]:
    return [step for step in chain.steps if not step.done]


# ======================================================================================================= Structure


@golden.rule("Placement `Time Interval` is always labelled.", "All time has the Label `default`.")
def time_is_labelled(world: World, i: Interval) -> Checks:
    if i.end > world.now and not i.dropped:
        yield must(i.label.name != "", "has no label")
        yield must(i.covers or i.start <= i.taken_until, "begins after a moment without a label")


@golden.rule("Events (for example, sleep) take time and should not overlap.")
def intervals_never_overlap(world: World, i: Interval) -> Checks:
    if i.end > world.now and not i.dropped and not i.covers:
        yield must(i.start >= i.taken_until, "begins before another interval has ended")


@golden.rule("`Chain` is an ordered sequence of `Step`s on one topic", "`Ci = Seq[Si1, ..., SiN]`")
def chain_is_a_sequence(_: World, s: Step) -> Checks:
    yield must(s.position == len(s.earlier) + 1, "isn't at the place its number says")


@golden.rule("`duration(Si) = Sum([duration(Pi1), ..., duration(PiN))`")
def parts_make_the_step(_: World, s: Step) -> Checks:
    if not s.done and not s.no_place:  # finished work took as long as it took
        total = sum((p.length for p in s.parts), NOTHING)
        longer = total > s.length and not any(p.planned for p in s.parts)  # you made it so, and that stays
        yield must(total == s.length or longer, "its parts don't add up to its duration")


@golden.guard("Main driving principle for `Part` size is `max_part_size` attribute")
def max_part_size(world: World, p: Part) -> Checks:
    if p.planned:
        yield must(p.length <= world.limits.max_part, "is longer than the maximum part size")


@golden.rule("There is a minimum part size, or a step can crumble into 5-minute pieces.")
def min_part_size(_: World, p: Part) -> Checks:
    if p.planned:
        yield must(p.length >= smallest(p.step), "is shorter than the minimum part size")


@golden.rule("A step shorter than that is one part.")
def short_step_is_one_part(_: World, s: Step) -> Checks:
    if s.length < s.min_part and not s.done:
        yield must(sum(p.planned for p in s.parts) <= 1, "is cut, though it is shorter than the minimum part size")


@golden.rule("`Part` is done in one go")
def part_in_one_go(_: World, p: Part) -> Checks:
    yield must(p.shown, "isn't on the calendar as one block")


@golden.rule(
    "Chains are always assigned to a single Label (for Time Interval).",
    "A Chain the user gives no Label is assigned to `default`.",
)
def chain_has_a_label(_: World, c: Chain) -> Checks:
    yield must(c.label.name != "", "has no label")


@golden.question("Chain can have minimum starting time and deadline.")
def chain_dates(_: World, c: Chain) -> Checks:
    yield must(c.min_start < c.deadline, "has its deadline before its minimum start time")


@golden.question("Step can have minimum starting time and deadline.")
def step_dates(_: World, s: Step) -> Checks:
    if not s.done:
        yield must(s.min_start < s.deadline, "has its deadline before its minimum start time")


# ======================================================================================================= Placement


@golden.guard("It is a STRICT condition that `Step(N)` always ends before `Step(N+1)` starts.", strict=True)
def steps_in_order(world: World, p: Part) -> Checks:
    if p.no_place or p.end <= world.now:
        return
    reached = max((q.end for q in p.earlier if not q.no_place), default=LONG_AGO)
    yield must(p.start >= reached or reached <= world.now, "begins before the work in front of it has ended")
    if p.planned:
        # work without a place never ends, so nothing is planned behind it, until something you placed by hand
        waiting = False
        for q in p.earlier:
            waiting = q.no_place or (waiting and not q.by_hand)
        yield must(not waiting, "is planned behind work that has no place")
        yield must(not any(s.no_place for s in p.step.earlier), "is planned behind a step that has no place")


@golden.guard(
    "Chain A can only be scheduled after chain B last step was ended. This is a STRICT constraint.",
    "If A has already started, its completed work stays intact and its remaining work still waits for B.",
    strict=True,
)
def dependencies(world: World, p: Part) -> Checks:
    if p.no_place or p.end <= world.now:
        return
    for b in p.chain.waits_for:
        yield must(p.start >= b.end, "begins before a chain it depends on has ended", b)
        if p.planned:
            yield must(not any(s.no_place for s in b.steps), "depends on a chain with a step that has no place", b)
            # ...until something you placed by hand, in either chain (as in `steps_in_order`)
            never_ends = [q for s in b.steps for q in s.parts if q.no_place and not any(r.by_hand for r in q.later)]
            placed = any(q.fixed and q.start < p.start for q in p.chain.parts)
            waiting = never_ends and not placed
            yield must(not waiting, "depends on a chain with work that has no place", b)


@golden.rule("Steps from different chains can interleave, that is not forbidden.")
def interleaving_is_allowed(world: World, p: Part) -> Checks:
    for c in world.chains:
        if c is p.chain or c in p.chain.needs or p.chain in c.needs:
            continue
        if p.planned and c.parts and p.start >= c.end:
            between = place(world, p, max(earliest(p), c.start), c.end, p.length, where=lambda x: as_light(x, p))
            yield must(between is None, "waits for a chain it doesn't depend on", c, *found(between))


@golden.guard(
    "Parts can not overlap in the future plan", "This is STRICT constraint for the future planned work.", strict=True
)
def parts_never_overlap(world: World, p: Part) -> Checks:
    if p.no_place or p.end <= world.now:  # hindsight
        return
    for q in p.others:
        if q.end > world.now:
            yield must(not p.overlaps(q), "overlaps other work", q)


@golden.guard("Nothing new can be planned in the past. STRICT constraint", strict=True)
def not_in_the_past(world: World, p: Part) -> Checks:
    if p.planned:
        yield must(p.start >= world.now, "is planned in the past")


@golden.guard("Work never starts before the minimum start time of its Chain or Step.")
def min_start(_: World, p: Part) -> Checks:
    if p.planned:
        yield must(p.start >= p.chain.min_start, "begins before the minimum start time of its chain")
        yield must(p.start >= p.step.min_start, "begins before the minimum start time of its step")


@golden.guard(
    "Every Part fits completely inside one Time Interval with its Chain's Label.",
    "A Label takes no time, it only says where the Chains assigned to it can go.",
)
def inside_its_label(_: World, p: Part) -> Checks:
    if p.planned:
        i = p.interval
        yield must(i is not None and i.label is p.chain.label, "isn't in time with the label of its chain")
        yield must(i is None or p.end <= i.end, "doesn't fit inside one interval")


# ================================================================================================== Prioritisation
#
# (1) follow constraints: the rules below only ever ask for places that every guard allows.


@golden.rule("(2) ensure deadline are followed")
def deadlines_are_met(world: World, p: Part) -> Checks:
    if p.planned and p.end > due(p.step):
        # what goes after it gives way, and so does what goes first, if it has another place that is no later than due
        first = [q for q in world.parts if goes_before(q, p)]
        x = place(
            world, p, earliest(p), due(p.step), p.length, without=[*giving_way(world, p), *first],
            where=lambda x: x.end <= due(p.step) and can_make_way(world, [q for q in first if meets(q, x)], [x], p),
        )  # fmt: skip
        yield must(x is None, "misses its deadline, and needn't", *found(x))
        own = [q for q in p.step.parts if q.planned]
        if x is None and p is own[-1] and not p.step.no_place and not any(q.no_place for q in p.step.parts):
            again = could_be_cut(world, own, sum((q.length for q in own), NOTHING), due(p.step))
            yield must(not again, "misses its deadline, and needn't when the step is cut in another way")


@golden.rule("(3) minimize day tiredness up to a certain threshold (min size of Part)")
def days_are_light(world: World, p: Part) -> Checks:
    if p.planned and p.draining and not hurries(p) and load(p) > smallest(p.step):
        until = shifts_until(p, piece(p))
        x = place(
            world, p, earliest(p), until, piece(p),
            where=lambda x: x.end <= until and x.day != p.day and load(x) < load(p),
        )  # fmt: skip
        yield must(x is None, "could be on a lighter day", *found(x))


@golden.rule("(4) ensure that chains are done as soon as possible")
def as_soon_as_possible(world: World, p: Part) -> Checks:
    if p.planned and not hurries(p):
        x = sooner(world, p)
        yield must(x is None, "could be done sooner", *found(x))


@golden.rule(
    "Work that can no longer meet its deadline is done as soon as possible, even if that makes days heavier.",
    "The same goes for the steps before it.",
)
def late_work_hurries(world: World, p: Part) -> Checks:
    if p.planned and hurries(p):
        x = sooner(world, p)
        yield must(x is None, "is late work (or comes before it), and could be done sooner", *found(x))


@golden.rule(
    "Chains competition rule: deadlines first (earliest deadlines first), then Chain's priority, then the older Chain.",
    "Here a Chain's deadline is the earliest among its own and those of its unfinished Steps.",
    "The competition rule only decides when it makes no deadline missed and no day heavier.",
)
def chains_compete(world: World, p: Part) -> Checks:
    if p.planned and (others := giving_way(world, p)) and sooner(world, p) is None:
        x = place(
            world, p, earliest(p), p.start, p.length,
            without=others, where=lambda x: as_light(x, p) and can_have(world, p, x, others),
        )  # fmt: skip
        yield must(x is None, "should go before a chain that has its time", *found(x))


# ========================================================================================================== Energy


@golden.rule("Chains and Events can be marked as draining.", "A Label can't: it takes no time.")
def draining_is_marked(_: World, label: Label) -> Checks:
    for i in label.intervals:
        yield must(i.draining == label.draining, "has an interval that isn't marked like the others", i)


@golden.guard(
    "A day's energy budget covers draining project blocks and events.",
    "Count overlapping time once and split it at local midnight.",
    "A day can have its own budget.",
)
def energy_of_a_day(world: World, p: Part) -> Checks:
    if p.planned and p.draining:
        yield must(load(p) <= world.limits.energy(p.day), "asks more energy than its day has")


@golden.guard(
    "The planner leaves rest between draining activities.",
    "Apply the configured rest per hour and round the result up to a multiple of five minutes.",
    "After activities that overlap, the latest end of their rests counts.",
)
def rest(_: World, p: Part) -> Checks:
    if p.planned and p.draining:
        for b in p.around:
            if b.draining:
                rested = p.start >= b.end + rest_after(b) or b.start >= p.end + rest_after(p)
                yield must(rested, "leaves too little rest", b)


@golden.rule("Rest is never longer than the maximum rest duration, however long the activity was.")
def rest_is_capped(world: World, p: Part) -> Checks:
    if p.planned and p.draining:
        for b in p.around:
            if b.draining and p.start > b.end + most_rest(world):
                x = place(
                    world, p, max(earliest(p), b.end + most_rest(world)), min(p.start, b.end + uncapped_rest(b)), p.length,
                    where=lambda x: as_light(x, p),
                )  # fmt: skip
                yield must(x is None, "rests longer than the maximum", b, *found(x))


@golden.rule("Anything that isn't draining may happen during rest.")
def rest_is_free_for_the_rest(world: World, p: Part) -> Checks:
    if p.planned and not p.draining:
        for b in p.around:
            if b.draining:
                x = place(world, p, max(earliest(p), b.end), min(p.start, b.end + rest_after(b)), p.length)
                yield must(x is None, "waits for a rest it doesn't need", b, *found(x))


# ====================================================================================== Human operator and planner


@golden.rule("What the human operator decided always stays intact")
def your_intervals_stay(world: World, i: Interval) -> Checks:
    if i.end > world.now and i.label is not world.default:
        yield must(not i.dropped, "is left out of the plan")
        if not i.dropped:
            yield must(i.asked_start is not None, "is nothing you asked for")
            yield must(i.asked_start in {None, i.start}, "isn't where you put it")
            yield must(i.asked_length in {None, i.length}, "isn't as long as you made it")


@golden.rule("the planner can not touch it in any case")
def your_parts_stay(_: World, s: Stored) -> Checks:
    if s.by_hand or s.done:
        yield must(s.part is not None, "is gone")
        if s.part is not None:
            yield must(s.part.start == s.start, "was moved", s.part)
            yield must(s.part.length == s.length, "has another length", s.part)
            yield must(s.part.by_hand or s.part.done, "isn't marked as yours", s.part)


@golden.rule(
    "The human operator can finish only some of a Part: what is done stays as it is, "
    "and the rest is planned again as work that is left."
)  # fmt: skip
def rest_of_started_work(_: World, s: Step) -> Checks:
    if any(p.done for p in s.parts) and not s.done and not s.no_place:  # (that the done part stays: `your_parts_stay`)
        waiting = sum((p.length for p in s.parts if not p.done and not p.by_hand), NOTHING)
        yield must(waiting == s.left, "is partly finished, and the rest of it isn't planned")


@golden.rule("it only plans what the human left open")
def only_what_is_left_open(_: World, p: Part) -> Checks:
    if p.planned:
        yield must(not p.step.done, "is planned, though its step is finished")


@golden.rule(
    "if work that must come first no longer fits before something placed by hand, "
    "that work is marked as having no place"
)  # fmt: skip
def no_place_before_what_you_placed(world: World, p: Part) -> Checks:
    if p.no_place:
        until = latest(p)
        yield must(until < world.horizon, "has no place, though nothing of yours is behind it")
        room = room_for_remainder(world, p)
        yield must(not room, "has no place, but fits", *room)


@golden.rule("Planner helps human operator catch mistakes but gives HO freedom to choose.")
def mistakes_dont_stop_the_plan(_: World, s: Step) -> Checks:
    if outside_its_chain(s) and not s.done:
        yield must(s.no_place or bool(s.parts), "isn't planned, because its dates aren't those of its chain")


@golden.rule("the planner plans everything it can")
def plans_all_it_can(world: World, s: Step) -> Checks:
    if s.no_place:
        room = room_for_remainder(world, s)
        yield must(not room, "has no place, but part of it fits", *room)


@golden.rule("marks what is late or has no place, and leaves those to the human")
def late_is_marked(_: World, p: Part) -> Checks:
    if not (p.done or p.no_place or p.step.no_place):
        yield must(p.late == (p.end > due(p.step)), "is late without a mark, or marked without being late")


@golden.rule("marks what is late or has no place, and leaves those to the human")
def late_steps_are_marked(_: World, s: Step) -> Checks:
    yield must(s.late == any(p.late for p in s.parts), "is late without a mark, or marked without being late")


@golden.question(
    "Steps min start time and deadline always are within that ones of a parenting Chain.",
    "If a step's deadline goes beyond the chain's, or its min start time is earlier than the chain's, the planner asks",
)
def step_within_its_chain(_: World, s: Step) -> Checks:
    if not s.done:
        yield must(not outside_its_chain(s), "has dates outside those of its chain: should the chain's change?")


@golden.question(
    "A Chain that others wait for must have its own deadline if any of them, or any of their Steps, has one."
)
def prerequisite_has_a_deadline(_: World, b: Chain) -> Checks:
    for a in b.waited_by:
        if open_steps(b) and chain_due(a) < FOREVER:
            yield must(b.deadline < FOREVER, "has no deadline, but a chain that waits for it has one", a)


@golden.question("It must be early enough to leave time for the waiting Chain's work that is due.")
def prerequisite_leaves_time(_: World, b: Chain) -> Checks:
    for a in b.waited_by:
        if open_steps(b) and b.deadline < FOREVER:
            for s in open_steps(a):
                work = s.left + sum((q.left for q in s.earlier), NOTHING)
                yield must(b.deadline + work <= due(s), "has a deadline that leaves too little time for", s)


def found(x: Part | None) -> list[Part]:
    """The place that shows a rule is broken, for the breach to say."""
    return [] if x is None else [x]
