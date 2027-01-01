"""Random calendars for the solver: small, crowded, and using every feature at once."""

import random
from dataclasses import replace
from datetime import datetime, time, timedelta

from planner.solver import (
    Kind,
    Label,
    Limits,
    OccurrenceChange,
    PartSpec,
    Problem,
    Retime,
    SeriesSpec,
    StepSpec,
)

from .helpers import AMS, asked, at, hours

MONDAY = at(12, 7)
LIMITS = [
    Limits(),
    Limits(block=timedelta(hours=2), daily=timedelta(hours=4), rest_per_hour=15),
    Limits(
        block=timedelta(hours=1),
        daily=timedelta(hours=3),
        rest_per_hour=30,
        max_rest=timedelta(hours=1),
        freeze=timedelta(hours=48),
    ),
    Limits(rest_per_hour=20, max_rest=timedelta(minutes=40), freeze=timedelta(hours=24)),
    Limits(daily=timedelta(minutes=150)),
]


def _moment(rng: random.Random, days: int = 7) -> datetime:
    """A quarter of an hour in the days from Monday on, by the clock on the wall."""
    day = MONDAY + timedelta(days=rng.randrange(days))
    return day.replace(hour=rng.randrange(7, 22), minute=rng.choice([0, 0, 15, 30, 45]))


def _event(rng: random.Random, pk: int) -> SeriesSpec:
    recurring = rng.random() < 0.6
    return SeriesSpec(
        pk,
        f"Event {pk}",
        Kind.RECURRING if recurring else Kind.SINGLE,
        priority=rng.randint(1, 9),
        created_at=MONDAY + timedelta(minutes=rng.randrange(3)),
        draining=rng.random() < 0.5,
        start=_moment(rng),
        duration_minutes=rng.choice([30, 60, 90, 180, 480]),
        rrule=rng.choice(["FREQ=DAILY", "FREQ=WEEKLY;BYDAY=MO,WE,FR", "FREQ=DAILY;INTERVAL=2"]) if recurring else "",
        until=_moment(rng, 14) if recurring and rng.random() < 0.3 else None,
    )


def _chain(rng: random.Random, pk: int) -> SeriesSpec:
    deadline = _moment(rng, 10) if rng.random() < 0.6 else None
    return SeriesSpec(
        pk,
        f"Chain {pk}",
        Kind.CHAIN,
        priority=rng.randint(1, 9),
        created_at=MONDAY + timedelta(minutes=rng.randrange(3)),
        draining=rng.random() < 0.6,
        allowed_weekdays=rng.choice(["0123456", "0123456", "01234", "56", "135"]),
        label=hours(rng.choice([None, time(9), time(18)]), rng.choice([None, time(21), time(22)])),
        not_before=_moment(rng) if rng.random() < 0.2 else None,
        deadline=deadline,
        spread=deadline is not None and rng.random() < 0.5,
    )


def random_problem(seed: int) -> Problem:  # one long recipe
    """A calendar as it may be stored: an earlier plan for some of the steps, and what you did to it since."""
    rng = random.Random(seed)
    now = MONDAY + timedelta(minutes=rng.choice([420, 420, 600, 1150, 2000]))
    events = [_event(rng, pk) for pk in range(1, rng.randint(2, 5))]
    chains = [_chain(rng, pk) for pk in range(11, 11 + rng.randint(1, 4))]
    changes: list[OccurrenceChange] = []
    retimes: list[Retime] = []
    for event in events:
        assert event.start is not None
        if rng.random() < 0.5:
            length = rng.choice([None, 45])
            moved_to = rng.choice([None, event.start, _moment(rng)])
            changes.append(OccurrenceChange(len(changes) + 1, event.id, event.start, moved_to, length))
        if event.kind is Kind.RECURRING and rng.random() < 0.3:
            retimes.append(Retime(event.id, _moment(rng), rng.choice([-90, 60]), rng.choice([30, 120])))
    steps: list[StepSpec] = []
    parts: list[PartSpec] = []
    for chain in chains:
        cursor = now - timedelta(hours=rng.choice([0, 0, 1, 30]))
        for position in range(1, rng.randint(2, 6)):
            lengths = [rng.choice([30, 45, 60, 90, 120]) for _ in range(rng.choice([1, 1, 2, 3]))]
            split = len(lengths) > 1 or rng.random() < 0.3
            extra = rng.choice([-30, 0, 0, 45]) if split else 0
            pk = len(steps) + 1
            done = cursor < now and rng.random() < 0.5 and all(s.done_at for s in steps if s.series_id == chain.id)
            first = len(parts)
            if done or rng.random() < 0.6:  # planned before
                for index, length in enumerate(lengths):
                    cursor += timedelta(minutes=rng.choice([0, 0, 30, 120, 600]))
                    end = cursor + timedelta(minutes=length)
                    ticked = end if done else None
                    pinned = not done and rng.random() < 0.25
                    parts.append(PartSpec(len(parts) + 1, pk, index, cursor, end, ticked, pinned))
                    cursor = end
            steps.append(
                StepSpec(
                    pk,
                    chain.id,
                    position,
                    duration_minutes=sum(lengths) if done else max(30, sum(lengths) + extra),
                    done_at=cursor if done else None,
                    start=parts[first].start if done else None,
                    end=cursor if done else None,
                    splittable=split,
                    min_part_minutes=rng.choice([30, 30, 45, 60]),
                    not_before=_moment(rng) if not done and rng.random() < 0.1 else None,
                    pinned_not_before=_moment(rng) if not done and rng.random() < 0.1 else None,
                    deadline=_moment(rng, 10) if not done and rng.random() < 0.2 else None,
                )
            )
    waits = [(b.id, a.id) for a, b in zip(chains, chains[1:], strict=False) if rng.random() < 0.3]
    return asked(
        now,
        AMS,
        [*events, *chains],
        steps,
        parts,
        changes,
        retimes,
        waits,
        rng.choice(LIMITS),
        timedelta(days=rng.choice([6, 14])),
    )


def partly_done(problem: Problem, seed: int) -> Problem:
    """The same calendar after you finished only some of the next part of each chain, as the pages do it: that much
    ended just now, and the rest waits for an hour, two, until tomorrow, or not at all. Any dependencies still apply."""
    rng, now, minute = random.Random(seed), problem.now, timedelta(minutes=1)
    steps, parts = {step.id: step for step in problem.steps}, list(problem.parts)
    for chain in problem.series:
        mine = sorted((s for s in problem.steps if s.series_id == chain.id), key=lambda s: s.position)
        step = next((s for s in mine if s.done_at is None), None)
        if step is None:
            continue
        own = sorted((p for p in parts if p.step_id == step.id), key=lambda p: p.index)
        length = own[0].length // minute if own else step.duration_minutes
        if length < 10:
            continue
        done = rng.randrange(5, length - 4, 5)
        pk = own[0].id if own else max((p.id for p in parts), default=0) + 1
        finished = PartSpec(pk, step.id, 0, now - done * minute, now, done_at=now)
        parts = [finished, *(p for p in parts if p.id != pk)]
        held = length + sum(p.length // minute for p in own[1:] if p.pinned)
        wait = rng.choice([None, 60, 120, 1000])
        steps[step.id] = replace(
            step,
            duration_minutes=max(step.duration_minutes, held),
            pinned_not_before=now + wait * minute if wait else None,
        )
    return replace(problem, steps=list(steps.values()), parts=parts)


def labelled(problem: Problem, seed: int) -> Problem:
    """The same calendar with labels: some events become the time of one, which may overlap another; one label is all time
    but theirs; and most chains are assigned to one of them."""
    rng = random.Random(seed + 1_000_000)
    work, reading = Label(1, "Work"), Label(2, "Reading")
    free = Label(3, "Free", all_time=True, outside=rng.choice([(work,), (work, reading)]))
    series = []
    for each in problem.series:
        if each.is_label_time:  # hours of a chain: they stay, for the chains that keep them
            series.append(each)
            continue
        choice = [work, reading, free, None] if each.is_chain else [work, reading, None]
        series.append(replace(each, label=rng.choice(choice)))
    for pk, label, hour, minutes in ((101, work, 9, 480), (102, reading, 16, 360), (103, reading, 23, 120)):
        given = SeriesSpec(pk, label.name, Kind.RECURRING, start=MONDAY.replace(hour=hour), duration_minutes=minutes)
        series.append(replace(given, rrule="FREQ=DAILY", draining=True, label=label))
    return replace(problem, series=series)


def student_problem(seed: int) -> Problem:
    """A calmer calendar, for which a right plan exists: you sleep, work and perhaps do sports, and one to three chains
    ask for hours. Nothing is planned yet.

    In one calendar of five Work is draining and the days have energy for it and for three hours more; in the others it
    takes none."""
    rng = random.Random(seed)
    tiring_work = seed % 5 == 2
    now, hour = at(12, 7, 7), timedelta(hours=1)
    daily, weekdays = "FREQ=DAILY", "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR"
    series = [
        SeriesSpec(1, "Sleep", Kind.RECURRING, 9, start=at(12, 6, 23), duration_minutes=480, rrule=daily),
        SeriesSpec(
            2, "Work", Kind.RECURRING, 9, draining=tiring_work, start=at(12, 7, 9), duration_minutes=540, rrule=weekdays
        ),
    ]
    if rng.random() < 0.6:
        every_other_day = "FREQ=DAILY;INTERVAL=2"
        gym = SeriesSpec(3, "Gym", Kind.RECURRING, 9, start=at(12, 7, 19, 30), duration_minutes=90)
        series.append(replace(gym, rrule=every_other_day))
    steps: list[StepSpec] = []
    for pk in range(11, 11 + rng.randint(1, 3)):
        series.append(
            SeriesSpec(
                pk,
                f"Chain {pk}",
                Kind.CHAIN,
                rng.randint(1, 3),
                created_at=now - hour * rng.randint(1, 99),
                draining=rng.random() < 0.8,
                deadline=at(12, rng.randint(10, 19), rng.choice([12, 21])) if rng.random() < 0.5 else None,
                not_before=at(12, 8, 8) if rng.random() < 0.2 else None,
                allowed_weekdays=rng.choice(["0123456"] * 4 + ["56"]),
            )
        )
        steps += [
            StepSpec(
                len(steps) + position,
                pk,
                position,
                duration_minutes=60 * rng.randint(1, 4),
                splittable=True,
                min_part_minutes=60,
                deadline=at(12, rng.randint(10, 16), 21) if rng.random() < 0.15 else None,
            )
            for position in range(1, rng.randint(2, 4))
        ]
    limits = Limits(2 * hour, (12 if tiring_work else 5) * hour, 15)
    return Problem(now, AMS, series, steps, limits=limits, horizon=timedelta(days=60))
