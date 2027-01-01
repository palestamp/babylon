"""The solver on its own: plain values in and out, no database."""

import ast
from dataclasses import replace
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from typing import Any
from unittest import TestCase

from planner import solver
from planner.solver import Kind, Limits, OccurrenceChange, PartSpec, SeriesSpec, StepSpec, solve
from planner.solver.grid import Piece, clash

from .calendars import student_problem
from .helpers import AMS, asked, at, hours

SOLVER = Path(solver.__file__).parent
NOW = at(12, 7, 7)  # Monday morning
WORK = SeriesSpec(
    1,
    "Work",
    Kind.RECURRING,
    priority=50,
    start=at(12, 7, 9),
    duration_minutes=540,
    rrule="FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR",
)


def evening_chain(pk: int, title: str, priority: int, **fields: Any) -> SeriesSpec:
    """A chain that may run 18:00-22:00 any day."""
    chain = SeriesSpec(pk, title, Kind.CHAIN, priority=priority, label=hours(time(18), time(22)))
    return replace(chain, **fields)


class SolverIsPureTests(TestCase):
    def test_the_solver_imports_neither_django_nor_the_models(self) -> None:
        offenders = []
        for path in SOLVER.rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    names = [("." * node.level) + (node.module or "")]
                else:
                    continue
                offenders += [
                    f"{path.name}: {name}"
                    for name in names
                    if name.split(".")[0] in {"django", "rest_framework"} or name.startswith("..") or "models" in name
                ]
        self.assertEqual(offenders, [])


class SolveTests(TestCase):
    def test_an_occurrence_wholly_under_a_higher_priority_stays_and_says_so(self) -> None:
        dentist = SeriesSpec(2, "Dentist", Kind.SINGLE, priority=10, start=at(12, 7, 10), duration_minutes=60)

        plan = solve(asked(NOW, AMS, [WORK, dentist], horizon=timedelta(days=1)))

        event = next(e for e in plan.events if e.series_id == dentist.id)
        self.assertEqual((event.start, event.end), (at(12, 7, 10), at(12, 7, 11)))
        self.assertEqual(event.overlaps, ((at(12, 7, 10), at(12, 7, 11), "Work"),))
        self.assertEqual(event.why, "Overlaps with “Work”, 10:00–11:00.")

    def test_an_occurrence_partly_under_a_higher_priority_keeps_the_rest_and_says_so(self) -> None:
        sleep = SeriesSpec(
            2, "Sleep", Kind.RECURRING, priority=5, start=at(12, 6, 23, 30), duration_minutes=550, rrule="FREQ=DAILY"
        )
        driving = SeriesSpec(3, "Driving", Kind.SINGLE, priority=6, start=at(12, 9, 8, 10), duration_minutes=105)
        chain = SeriesSpec(4, "Ethics", Kind.CHAIN, priority=2, draining=True)  # no window: any time is fine
        steps = [StepSpec(40, chain.id, 1, "Read", duration_minutes=180, splittable=True, min_part_minutes=60)]
        limits = Limits(daily=timedelta(minutes=60))  # one hour a day: the second part goes to the next day

        plan = solve(asked(NOW, AMS, [sleep, driving, chain], steps, limits=limits, horizon=timedelta(days=4)))

        night = next(e for e in plan.events if e.series_id == sleep.id and e.start == at(12, 8, 23, 30))
        self.assertEqual((night.start, night.end), (at(12, 8, 23, 30), at(12, 9, 8, 40)))  # you decide what to do
        self.assertEqual(night.overlaps, ((at(12, 9, 8, 10), at(12, 9, 8, 40), "Driving"),))
        self.assertEqual(night.why, "Overlaps with “Driving”, 08:10–08:40.")
        parts = [p for p in plan.events if p.step_id is not None]
        self.assertEqual(len(parts), 3)
        for part in parts:  # never in the night, even the one Wednesday's budget opens at midnight
            local = part.start.astimezone(AMS)
            self.assertTrue(local.hour * 60 + local.minute >= 8 * 60 + 40, part)

    def test_a_higher_priority_event_in_the_middle_leaves_both_sides_taken(self) -> None:
        day = SeriesSpec(2, "Hike", Kind.SINGLE, priority=10, start=at(12, 12, 9), duration_minutes=480)
        call = SeriesSpec(3, "Call", Kind.SINGLE, priority=20, start=at(12, 12, 12), duration_minutes=60)
        picnic = SeriesSpec(4, "Picnic", Kind.SINGLE, priority=5, start=at(12, 12, 14), duration_minutes=60)
        chain = SeriesSpec(5, "Essay", Kind.CHAIN, priority=1)
        steps = [StepSpec(50, chain.id, 1, "Draft", duration_minutes=60)]
        saturday = at(12, 12, 9)

        plan = solve(asked(saturday, AMS, [day, call, picnic, chain], steps, horizon=timedelta(days=1)))

        hike = next(e for e in plan.events if e.series_id == day.id)
        self.assertEqual(hike.overlaps, ((at(12, 12, 12), at(12, 12, 13), "Call"),))
        self.assertEqual(
            next(e for e in plan.events if e.series_id == picnic.id).why, "Overlaps with “Hike”, 14:00–15:00."
        )
        self.assertEqual(plan.placements[50].start, at(12, 12, 17))  # not in the hike's morning

    def test_a_chain_is_served_again_once_the_others_have_their_places(self) -> None:
        """Three chains want the same mornings: with one round, step 5 would end only on Thursday evening."""
        step_5 = solve(student_problem(262)).placements[5]

        self.assertEqual([part.start for part in step_5.parts], [at(12, 9, 7), at(12, 9, 18, 30), at(12, 10, 7)])
        self.assertEqual(step_5.end, at(12, 10, 8, 35))

    def test_pieces_clash_when_they_overlap_or_leave_too_little_rest(self) -> None:
        def piece(start: int, end: int, draining: bool) -> Piece:
            return Piece(1, 1, start, end, draining, rest=15 if draining else 0)

        for start, first_drains, second_drains, clashes in (
            (50, False, False, True),
            (60, False, False, False),  # one right after the other
            (60, True, False, False),  # what doesn't drain can be done while you rest
            (60, False, True, False),
            (60, True, True, True),
            (75, True, True, False),  # rested
        ):
            first, second = piece(0, 60, first_drains), piece(start, start + 60, second_drains)
            with self.subTest(start=start, first=first_drains, second=second_drains):
                self.assertEqual((clash(first, second), clash(second, first)), (clashes, clashes))

    def test_chain_steps_follow_each_other_in_the_window(self) -> None:
        chain = evening_chain(2, "Theory", 10)
        steps = [StepSpec(10 + n, chain.id, n, f"Step {n}", duration_minutes=150) for n in (1, 2)]

        plan = solve(asked(NOW, AMS, [WORK, chain], steps))

        self.assertEqual(
            [(plan.placements[s.id].start, plan.placements[s.id].end) for s in steps],
            [(at(12, 7, 18), at(12, 7, 20, 30)), (at(12, 8, 18), at(12, 8, 20, 30))],
        )
        self.assertEqual(plan.placements[11].parts[0].why, "Your 18:00-22:00 schedule begins at 18:00.")
        self.assertEqual(
            plan.placements[12].parts[0].why, "This is the first available 150-minute block."
        )  # 20:30-22:00 is too short

    def test_a_splittable_step_fills_gaps_when_that_is_sooner(self) -> None:
        chain = evening_chain(2, "Essay", 10)
        dinner = SeriesSpec(3, "Dinner", Kind.SINGLE, priority=20, start=at(12, 7, 19), duration_minutes=60)
        step = StepSpec(10, chain.id, 1, "Draft", duration_minutes=120, splittable=True)

        plan = solve(asked(NOW, AMS, [chain, dinner], [step]))

        self.assertEqual(
            [(p.start, p.end) for p in plan.placements[step.id].parts],
            [(at(12, 7, 18), at(12, 7, 19)), (at(12, 7, 20), at(12, 7, 21))],
        )

    def test_a_cut_leaves_enough_minutes_for_all_remaining_blocks(self) -> None:
        chain = evening_chain(2, "Essay", 10)
        hour = timedelta(hours=1)
        step = StepSpec(10, chain.id, 1, duration_minutes=150, splittable=True, min_part_minutes=50)
        stored = PartSpec(1, step.id, 0, at(12, 7, 18), at(12, 7, 19))
        for freeze in (timedelta(), 24 * hour):
            with self.subTest(freeze=freeze):
                limits = Limits(block=hour, freeze=freeze)
                plan = solve(asked(NOW, AMS, [chain], [step], [stored], limits=limits))
                self.assertEqual(plan.unplaceable, [])
                self.assertEqual([p.length for p in plan.placements[10].parts], [timedelta(minutes=50)] * 3)

    def test_a_gap_that_would_force_an_impossible_remainder_is_skipped(self) -> None:
        chain = evening_chain(2, "Essay", 10)
        dinner = SeriesSpec(3, "Dinner", Kind.SINGLE, start=at(12, 7, 18, 50), duration_minutes=10)
        step = StepSpec(10, chain.id, 1, duration_minutes=120, splittable=True, min_part_minutes=50)
        plan = solve(asked(NOW, AMS, [chain, dinner], [step], limits=Limits(block=timedelta(hours=1))))
        self.assertEqual(plan.unplaceable, [])
        self.assertEqual([p.start for p in plan.placements[10].parts], [at(12, 7, 19), at(12, 7, 20)])

    def test_recut_a_step_to_fit_the_actual_gaps(self) -> None:
        chain = SeriesSpec(1, "Study", Kind.CHAIN, label=hours(time(7), time(8)))
        step = StepSpec(10, 1, 1, duration_minutes=150, splittable=True, min_part_minutes=50)
        problem = asked(NOW, AMS, [chain], [step], limits=Limits(block=timedelta(hours=2)), horizon=timedelta(days=3))
        for minutes, expected in [(150, [50, 50, 50]), (155, [55, 50, 50]), (165, [60, 55, 50])]:
            with self.subTest(minutes=minutes):
                plan = solve(replace(problem, steps=[replace(step, duration_minutes=minutes)]))
                self.assertEqual(plan.unplaceable, [])
                parts = plan.placements[10].parts
                self.assertEqual([p.start for p in parts], [at(12, day, 7) for day in (7, 8, 9)])
                self.assertEqual([p.length for p in parts], [timedelta(minutes=m) for m in expected])

        # With only two mornings, keep the full hour that can still be placed.
        short = solve(replace(problem, horizon=timedelta(days=2)))
        self.assertEqual(short.unplaceable, [10])
        self.assertEqual([p.length for p in short.placements[10].parts], [timedelta(hours=1)])

    def test_skip_a_short_gap_when_only_the_two_larger_gaps_can_finish_the_step(self) -> None:
        chain = SeriesSpec(1, "Study", Kind.CHAIN, label=hours(time(7), time(7, 55)))
        meeting = SeriesSpec(2, "Meeting", Kind.SINGLE, start=at(12, 7, 7, 50), duration_minutes=10)
        step = StepSpec(10, 1, 1, duration_minutes=110, splittable=True, min_part_minutes=50)
        plan = solve(asked(NOW, AMS, [chain, meeting], [step], horizon=timedelta(days=3)))
        self.assertEqual(plan.unplaceable, [])
        self.assertEqual([p.start for p in plan.placements[10].parts], [at(12, 8, 7), at(12, 9, 7)])

    def test_recut_before_a_pin_keeps_the_pin_and_the_following_step_in_order(self) -> None:
        chain = SeriesSpec(1, "Study", Kind.CHAIN, label=hours(time(7), time(8)))
        steps = [StepSpec(10, 1, 1, duration_minutes=150, splittable=True, min_part_minutes=50), StepSpec(11, 1, 2)]
        pin = PartSpec(1, 11, 0, at(12, 9, 7, 50), at(12, 9, 8, 50), pinned=True)
        plan = solve(asked(NOW, AMS, [chain], steps, [pin]))
        self.assertEqual(plan.late, [])
        self.assertEqual(plan.placements[10].end, pin.start)
        self.assertEqual(plan.placements[11].start, pin.start)

    def test_a_frozen_hour_can_be_recut_but_a_pinned_or_finished_hour_stays(self) -> None:
        chain = SeriesSpec(1, "Study", Kind.CHAIN, label=hours(time(7), time(8)))
        step = StepSpec(10, 1, 1, duration_minutes=150, splittable=True, min_part_minutes=50)
        hour = timedelta(hours=1)
        stored = PartSpec(1, 10, 0, NOW, NOW + hour)
        problem = asked(NOW, AMS, [chain], [step], [stored], limits=Limits(block=2 * hour, freeze=hour))
        plan = solve(problem)
        self.assertEqual(plan.unplaceable, [])
        self.assertEqual([p.length for p in plan.placements[10].parts], [timedelta(minutes=50)] * 3)
        for fixed in (replace(stored, pinned=True), replace(stored, start=NOW - hour, end=NOW, done_at=NOW)):
            with self.subTest(fixed=fixed):
                plan = solve(replace(problem, parts=[fixed]))
                self.assertEqual(plan.unplaceable, [10])
                self.assertEqual([(p.start, p.end) for p in plan.placements[10].parts], [(fixed.start, fixed.end)])

    def test_draining_work_can_grow_by_less_than_a_minimum_part_per_day(self) -> None:
        chain = SeriesSpec(1, "Study", Kind.CHAIN, label=hours(time(7), time(8)), draining=True)
        step = StepSpec(10, 1, 1, duration_minutes=170, splittable=True, min_part_minutes=50)
        limits = Limits(block=timedelta(hours=2), daily=timedelta(hours=1), rest_per_hour=15)
        plan = solve(asked(NOW, AMS, [chain], [step], limits=limits, horizon=timedelta(days=3)))
        self.assertEqual(plan.unplaceable, [])
        self.assertEqual([p.length for p in plan.placements[10].parts], [timedelta(minutes=m) for m in (60, 60, 50)])

    def test_a_deadline_moves_a_chain_ahead_of_a_higher_priority(self) -> None:
        window = {"allowed_weekdays": "0"}
        high = evening_chain(2, "High", 10, **window)
        low = evening_chain(3, "Low", 1, deadline=at(12, 7, 22), **window)
        steps = [StepSpec(20, high.id, 1, duration_minutes=240), StepSpec(30, low.id, 1, duration_minutes=60)]

        plan = solve(asked(NOW, AMS, [high, low], steps))

        self.assertEqual(plan.late, [])
        self.assertEqual(plan.placements[30].start, at(12, 7, 18))
        self.assertEqual(plan.placements[20].start, at(12, 14, 18))  # the next Monday

    def test_times_are_utc_or_local_alike(self) -> None:
        chain = evening_chain(2, "Theory", 10)
        step = StepSpec(10, chain.id, 1, duration_minutes=60)

        plan = solve(asked(NOW.astimezone(UTC), AMS, [chain], [step]))

        self.assertEqual(plan.placements[step.id].start, datetime(2026, 12, 7, 17, tzinfo=UTC))


class PinnedTests(TestCase):
    def test_an_occurrence_moved_from_outside_the_plan_is_in_it(self) -> None:
        now, tomorrow = at(12, 7, 9), at(12, 8, 9)
        gym = SeriesSpec(1, "Gym", Kind.RECURRING, start=at(9, 1, 7), duration_minutes=60, rrule="FREQ=WEEKLY")
        late = replace(gym, id=2, until=at(9, 30))
        once = replace(gym, id=3, kind=Kind.SINGLE, rrule="")
        ahead = replace(once, id=4, start=at(3, 1, 7, year=2028))
        starts = {1: at(9, 8, 7), 2: at(9, 15, 7), 3: at(9, 1, 7), 4: at(3, 1, 7, year=2028)}
        moved = [OccurrenceChange(pk, pk, start, moved_to=tomorrow) for pk, start in starts.items()]
        stale = OccurrenceChange(5, 1, at(9, 9, 7), moved_to=tomorrow)  # not a start of its rule

        plan = solve(asked(now, AMS, [gym, late, once, ahead], changes=[*moved, stale]))

        there = [event for event in plan.events if event.start == tomorrow]
        self.assertEqual({event.series_id: event.key for event in there}, starts)
        self.assertEqual(len(there), 4)

    """What you pinned stays where you put it; it may overlap anything and never pushes anything out."""

    CHAIN = SeriesSpec(2, "Theory", Kind.CHAIN, priority=10)

    def spans(self, plan: solver.Plan, step: int) -> list[tuple[datetime, datetime, bool]]:
        return [(p.start, p.end, p.pinned) for p in plan.placements[step].parts]

    def test_a_pinned_part_overlaps_an_event_and_both_stay(self) -> None:
        step = StepSpec(10, self.CHAIN.id, 1)
        part = PartSpec(100, step.id, 0, at(12, 7, 10), at(12, 7, 11), pinned=True)

        plan = solve(asked(NOW, AMS, [WORK, self.CHAIN], [step], [part], horizon=timedelta(days=1)))

        work = next(e for e in plan.events if e.series_id == WORK.id and e.start == at(12, 7, 9))
        self.assertEqual((work.end, work.overlaps), (at(12, 7, 18), ()))
        self.assertEqual(self.spans(plan, step.id), [(at(12, 7, 10), at(12, 7, 11), True)])

    def test_a_moved_occurrence_uses_the_budget_of_the_day_it_is_on(self) -> None:
        gym = SeriesSpec(3, "Gym", Kind.SINGLE, priority=90, start=at(12, 7, 8), duration_minutes=60, draining=True)
        chain = evening_chain(2, "Study", 10, draining=True)
        step = StepSpec(10, chain.id, 1)

        for day, starts in ((7, at(12, 8, 18)), (8, at(12, 7, 18))):
            moved = OccurrenceChange(1, gym.id, at(12, 7, 8), moved_to=at(12, day, 12))
            with self.subTest(day=day):
                asks = asked(NOW, AMS, [gym, chain], [step], changes=[moved], limits=Limits(daily=timedelta(hours=1)))
                self.assertEqual(solve(asks).placements[step.id].start, starts)

    def test_a_pinned_part_keeps_its_length_when_its_step_gets_shorter(self) -> None:
        step = StepSpec(10, self.CHAIN.id, 1, duration_minutes=30)  # shortened after it was pinned
        part = PartSpec(100, step.id, 0, at(12, 7, 10), at(12, 7, 11), pinned=True)

        plan = solve(asked(NOW, AMS, [self.CHAIN], [step], [part]))

        self.assertEqual(self.spans(plan, step.id), [(at(12, 7, 10), at(12, 7, 11), True)])

    def test_the_rest_of_a_pinned_step_is_never_pinned(self) -> None:
        step = StepSpec(10, self.CHAIN.id, 1, duration_minutes=120, splittable=True)
        parts = [
            PartSpec(100, step.id, 0, at(12, 7, 10), at(12, 7, 11), pinned=True),
            PartSpec(101, step.id, 1, at(12, 7, 15), at(12, 7, 16)),
        ]

        plan = solve(asked(NOW, AMS, [self.CHAIN], [step], parts))

        self.assertEqual(
            self.spans(plan, step.id), [(at(12, 7, 7), at(12, 7, 8), False), (at(12, 7, 10), at(12, 7, 11), True)]
        )

    def test_an_unpinned_part_whose_time_has_begun_slides_from_now(self) -> None:
        step = StepSpec(10, self.CHAIN.id, 1)
        part = PartSpec(100, step.id, 0, at(12, 7, 9), at(12, 7, 10))

        plan = solve(asked(at(12, 7, 9, 30), AMS, [self.CHAIN], [step], [part]))

        self.assertEqual(self.spans(plan, step.id), [(at(12, 7, 9, 30), at(12, 7, 10, 30), False)])
