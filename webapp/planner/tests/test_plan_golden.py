"""The whole plan for one rich calendar, compared line by line with a stored copy.

The fixture touches every rule at once (priorities, suppression, cancelled / moved / resized occurrences, a
"this and following" retime, chains that wait for each other, spread, split and draining steps, rest, the
daily budget, held parts, deadlines and the order search), and the stored copy includes every explanation.
A refactor of the solver must leave it identical. After a deliberate change of behaviour, regenerate it with
`GOLDEN_UPDATE=1` and review the diff of `golden_plan.txt`.
"""

import os
from datetime import datetime, time, timedelta
from pathlib import Path

from django.test import TestCase

from planner.models import Series, SeriesRetime, Skip, Step, StepPart
from planner.services.scheduler import NO_LIMITS, Limits, Occurrence, Placement, Plan, current

from .helpers import AMS, at, make_chain, make_work

HERE = Path(__file__).parent
NOW = at(12, 8, 19, 10)  # Tuesday evening
LIMITS = Limits(
    block=timedelta(hours=2),
    daily=timedelta(hours=4),
    rest_per_hour=15,
    freeze=timedelta(hours=2),
)


def _t(moment: datetime | None) -> str:
    return "-" if moment is None else f"{moment.astimezone(AMS):%a %d %b %H:%M}"


def build() -> None:
    make_work()
    gym = Series.objects.create(
        title="Gym",
        kind=Series.Kind.RECURRING,
        priority=30,
        start=at(12, 7, 19),
        duration_minutes=60,
        rrule="FREQ=WEEKLY;BYDAY=MO,WE",
        draining=True,
    )
    Skip.objects.create(series=gym, original_start=at(12, 9, 19))  # cancelled
    Skip.objects.create(series=gym, original_start=at(12, 14, 19), moved_to=at(12, 13, 10))  # moved to Sunday
    Skip.objects.create(series=gym, original_start=at(12, 16, 19), moved_to=at(12, 16, 19), duration_minutes=90)
    SeriesRetime.objects.create(series=gym, effective_from=at(12, 21, 19), shift_minutes=30, duration_minutes=45)
    Series.objects.create(
        title="Dinner", kind=Series.Kind.SINGLE, priority=5, start=at(12, 16, 19), duration_minutes=60
    )
    Series.objects.create(
        title="Concert", kind=Series.Kind.SINGLE, priority=60, start=at(12, 10, 20), duration_minutes=120
    )

    theory = make_chain(4, 60, title="Theory", priority=10, deadline=at(12, 18, 22), spread=True, draining=True)
    first = theory.steps.get(position=1)
    first.done_at = at(12, 7, 19)
    first.save()
    StepPart.objects.create(step=first, index=0, start=at(12, 7, 18), end=at(12, 7, 19), done_at=at(12, 7, 19))
    second = theory.steps.get(position=2)
    StepPart.objects.create(step=second, index=0, start=at(12, 8, 18, 30), end=at(12, 8, 19, 30))  # under way

    essay = make_chain(
        0, title="Essay", priority=20, window_start=time(8), window_end=time(22), draining=True, deadline=at(12, 12, 12)
    )
    Step.objects.create(series=essay, position=1, title="Draft", duration_minutes=300, splittable=True)
    Step.objects.create(series=essay, position=2, title="Edit", duration_minutes=90, not_before=at(12, 10, 8))
    Step.objects.create(series=essay, position=3, title="Too long", duration_minutes=180)  # over the block limit

    revision = make_chain(2, 45, title="Revision", priority=40, allowed_weekdays="56")
    revision.depends_on.add(theory)
    late = make_chain(3, 120, title="Urgent", priority=1, deadline=at(12, 9, 22), window_start=time(19))
    step = late.steps.get(position=2)
    step.pinned_not_before = at(12, 9, 20)
    step.save()
    tail = make_chain(2, 60, title="Committed", priority=2)
    StepPart.objects.create(
        step=tail.steps.get(position=1), index=0, start=at(12, 11, 18), end=at(12, 11, 19), committed=True
    )
    after = make_chain(2, 30, title="After essay", priority=3, deadline=at(12, 11, 22))
    after.depends_on.add(essay)


def _occurrence_line(o: Occurrence) -> str:
    fields = [
        "occ",
        o.series.title,
        o.step.title if o.step else "",
        f"{o.part}/{o.parts}",
        _t(o.start),
        _t(o.end),
        "S" if o.suppressed else "",
        "L" if o.late else "",
        "D" if o.done else "",
        "C" if o.committed else "",
        _t(o.moved_from),
        _t(o.key),
        str(o.natural_minutes),
        "skip" if o.skip_pk is not None else "",
        "part" if o.part_pk is not None else "",
        o.why,
    ]
    return " | ".join(fields)


def _placement_lines(step: Step, placement: Placement) -> list[str]:
    head = (
        f"step | {step.series.title} | {step.title} | {_t(placement.start)} | {_t(placement.end)} | "
        f"{'U' if placement.unplaceable else ''} | {'L' if placement.late else ''} | {placement.reason}"
    )
    return [head] + [
        f"  part | {_t(part.start)} | {_t(part.end)} | {'D' if part.done else ''} | "
        f"{'C' if part.committed else ''} | {'L' if part.late else ''} | "
        f"{'stored' if part.pk is not None else ''} | {part.why}"
        for part in placement.parts
    ]


def dump(result: Plan) -> list[str]:
    """Every fact the plan holds, as text without database ids."""
    lines = [_occurrence_line(o) for o in result.occurrences]
    steps = {step.pk: step for step in Step.objects.select_related("series")}
    for pk in sorted(result.placements, key=lambda pk: (steps[pk].series.title, steps[pk].position)):
        lines.extend(_placement_lines(steps[pk], result.placements[pk]))
    lines.append("unplaceable | " + ", ".join(sorted(f"{s.title}@{s.series.title}" for s in result.unplaceable)))
    lines.append("late | " + ", ".join(sorted(f"{s.title}@{s.series.title}" for s in result.late)))
    titles = {s.pk: s.title for s in Series.objects.all()}
    by_title = sorted(titles, key=titles.__getitem__)
    lines.extend(
        f"waits | {titles[pk]} | {', '.join(titles[n] for n in result.waiting_for[pk])}"
        for pk in by_title
        if pk in result.waiting_for
    )
    lines.extend(
        f"capacity | {titles[pk]} | {result.capacity[pk][0]} | {result.capacity[pk][1]}"
        for pk in by_title
        if pk in result.capacity
    )
    lines.extend(f"note | {titles[pk]} | {note}" for pk in by_title for note in result.notes.get(pk, []))
    return lines


def build_contest() -> None:
    """Chains competing for one evening window: the deadline search promotes one and records a tie."""
    window = {"window_start": time(20), "window_end": time(22), "allowed_weekdays": "1"}
    make_chain(1, 60, title="High", priority=10, deadline=at(12, 8, 21), **window)
    make_chain(1, 60, title="Low", priority=1, deadline=at(12, 8, 21), **window)
    make_chain(1, 60, title="Free", priority=5, **window)
    make_chain(1, 60, title="Last", priority=0, deadline=at(12, 8, 22), **window)


class GoldenPlanTests(TestCase):
    def check(self, name: str, lines: list[str]) -> None:
        golden = HERE / name
        text = "\n".join(line.rstrip() for line in lines) + "\n"  # the pre-commit hook trims line ends
        if os.environ.get("GOLDEN_UPDATE"):
            golden.write_text(text)
        self.assertEqual(text.splitlines(), golden.read_text().splitlines())

    def test_the_plan_is_unchanged(self) -> None:
        build()
        lines: list[str] = []
        for name, limits in (("limits", LIMITS), ("no limits", NO_LIMITS)):
            lines.append(f"== {name}")
            lines.extend(dump(current(NOW, limits)[1]))
        self.check("golden_plan.txt", lines)

    def test_the_deadline_search_is_unchanged(self) -> None:
        build_contest()
        self.check("golden_search.txt", dump(current(NOW, NO_LIMITS)[1]))
