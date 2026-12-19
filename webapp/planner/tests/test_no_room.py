"""A pin is a hard limit for the work in front of it: that work never goes after the pin. What doesn't fit has no
room: it is late, takes no time, and stands right before the pin for you to resolve."""

import random
from datetime import datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils.html import escape

from planner.models import Series, Step, StepPart
from planner.services import editing, history
from planner.services.editing import PlannerError
from planner.services.scheduler import replan
from planner.solver import Kind, Limits, PartSpec, Plan, Problem, SeriesSpec, StepSpec, solve

from .helpers import AMS, NOW, FrozenClockMixin, at, make_chain, make_plan, make_work

Shown = tuple[datetime, datetime, str]


def shown(step: Step) -> list[Shown]:
    """The step's stored parts by index: start, end, and whether it is pinned or has no room."""
    return [
        (part.start, part.end, "pinned" if part.pinned else "no room" if part.no_room else "")
        for part in step.parts.order_by("index")
    ]


class FivePartsTests(FrozenClockMixin, TestCase):
    """The step this came from: five parts, the first pinned, the others planned."""

    def setUp(self) -> None:
        super().setUp()
        self.series = make_chain(0, title="Ethics", window_start=time(9), window_end=time(20))
        self.step = Step.objects.create(
            series=self.series, position=1, title="Prompts", duration_minutes=480, splittable=True, min_part_minutes=60
        )
        for day in (8, 9, 10):  # what is free: Tuesday 13-19 (the pin takes 13-15), Wednesday 9-11 and 12-20
            busy = {8: [(9, 13), (19, 20)], 9: [(11, 12)], 10: []}[day]
            for begin, end in busy:
                self.fixed(at(12, day, begin), end - begin)
        self.fixed(at(12, 7, 9), 11)
        spans = [(8, 13, 15), (8, 15, 17), (8, 17, 18), (9, 9, 11), (9, 12, 13)]
        self.parts = [
            StepPart.objects.create(step=self.step, index=i, start=at(12, d, a), end=at(12, d, b), pinned=i == 0)
            for i, (d, a, b) in enumerate(spans)
        ]

    def fixed(self, start: datetime, hours: int) -> Series:
        return Series.objects.create(
            title="Busy", kind=Series.Kind.SINGLE, priority=90, start=start, duration_minutes=hours * 60
        )

    def test_a_later_part_moves_while_the_ones_before_it_are_not_pinned(self) -> None:
        editing.set_part_time(self.parts[3], at(12, 9, 14))

        parts = shown(self.step)
        pin = parts.index((at(12, 9, 14), at(12, 9, 16), "pinned"))
        self.assertTrue(StepPart.objects.get(pk=self.parts[3].pk).pinned)  # the pin stayed on the part you moved
        between = parts[1:pin]
        self.assertEqual(sum((end - start for start, end, _ in between), timedelta()), timedelta(hours=3))
        self.assertTrue(all(end <= at(12, 9, 14) and not state for _, end, state in between))
        self.assertEqual(parts[pin + 1 :], [(at(12, 9, 16), at(12, 9, 17), "")])  # part 5 follows it
        self.assertFalse(Step.objects.get(pk=self.step.pk).late)

    def test_what_does_not_fit_before_the_pin_has_no_room_and_never_goes_after_it(self) -> None:
        editing.set_part_time(self.parts[3], at(12, 8, 17))  # two hours are left for the three hours of 2 and 3

        self.assertEqual(
            shown(self.step),
            [
                (at(12, 8, 13), at(12, 8, 15), "pinned"),
                (at(12, 8, 15), at(12, 8, 17), ""),
                (at(12, 8, 16), at(12, 8, 17), "no room"),  # part 3 of 5: it ends where part 4 begins
                (at(12, 8, 17), at(12, 8, 19), "pinned"),
                (at(12, 9, 9), at(12, 9, 10), ""),  # part 5 is planned as usual
            ],
        )
        placement = make_plan(NOW).placements[self.step.pk]
        self.assertTrue(placement.late)
        self.assertFalse(placement.unplaceable)
        self.assertEqual(placement.reason, "60 min: no room before what you pinned at Tue 8 Dec 17:00")
        self.assertEqual((placement.start, placement.end), (at(12, 8, 13), at(12, 9, 10)))
        self.assertEqual(replan(NOW), [])  # it stays like that until you resolve it

    def test_it_gets_its_time_back_when_there_is_room(self) -> None:
        editing.set_part_time(self.parts[3], at(12, 8, 17))

        editing.set_part_time(StepPart.objects.get(pk=self.parts[3].pk), at(12, 9, 9))

        self.assertNotIn("no room", [state for _, _, state in shown(self.step)])
        self.assertFalse(Step.objects.get(pk=self.step.pk).late)

    def test_unpinning_the_later_part_resolves_it_too(self) -> None:
        editing.set_part_time(self.parts[3], at(12, 8, 17))

        editing.unpin_part(StepPart.objects.get(pk=self.parts[3].pk))

        self.assertEqual([state for _, _, state in shown(self.step)][1:], [""] * (self.step.parts.count() - 1))
        self.assertFalse(Step.objects.get(pk=self.step.pk).late)

    def test_you_can_place_it_by_hand_where_it_is_shown(self) -> None:
        editing.set_part_time(self.parts[3], at(12, 8, 17))
        squeezed = self.step.parts.get(no_room=True)

        editing.place_part(squeezed, squeezed.start, squeezed.end)

        squeezed.refresh_from_db()
        self.assertEqual((squeezed.start, squeezed.pinned, squeezed.no_room), (at(12, 8, 16), True, False))

    def test_it_cannot_be_put_after_the_pin(self) -> None:
        editing.set_part_time(self.parts[3], at(12, 8, 17))

        with self.assertRaisesMessage(PlannerError, "Part 4 of this step comes after it and is pinned at"):
            editing.set_part_time(self.step.parts.get(no_room=True), at(12, 9, 12))

    def test_parts_without_room_stay_the_parts_they_were(self) -> None:
        editing.set_part_time(self.parts[3], at(12, 8, 15))  # nothing is left for 2 and 3

        self.assertEqual(
            shown(self.step)[1:3],
            [(at(12, 8, 12), at(12, 8, 14), "no room"), (at(12, 8, 14), at(12, 8, 15), "no room")],
        )
        self.assertEqual(
            list(self.step.parts.filter(no_room=True).values_list("pk", flat=True)),
            [self.parts[1].pk, self.parts[2].pk],
        )

    def test_ticking_it_gives_it_time_before_the_pin(self) -> None:
        editing.set_part_time(self.parts[3], at(12, 8, 17))
        for part in self.step.parts.order_by("index")[:3]:
            editing.set_part_done(part, True, at(12, 8, 18))

        third = self.step.parts.get(index=2)
        self.assertEqual((third.end, third.no_room), (at(12, 8, 17), False))
        self.assertFalse(Step.objects.get(pk=self.step.pk).late)

    def test_undo_takes_the_move_back(self) -> None:
        replan(NOW)
        before_parts, before = shown(self.step), history.capture()
        last = self.step.parts.order_by("index").last()
        assert last is not None
        editing.set_part_time(last, at(12, 8, 17))
        self.assertIn("no room", [state for _, _, state in shown(self.step)])
        self.assertIsNotNone(history.record_if_changed("moved a part", before))

        history.undo()

        self.assertEqual(shown(self.step), before_parts)

    def test_re_planning_alone_is_no_change_to_undo(self) -> None:
        editing.set_part_time(self.parts[3], at(12, 8, 17))
        before = history.capture()
        Series.objects.filter(title="Busy", start=at(12, 8, 9)).update(duration_minutes=60)
        freed = history.fingerprint(history.capture())

        replan(NOW)

        self.assertNotEqual(history.fingerprint(before), freed)
        parts_changed = history.fingerprint(history.capture())
        self.assertEqual(parts_changed, freed)


class StepsBeforeAPinTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.chain = make_chain(4)  # an hour each, from 18:00
        replan(NOW)
        self.steps = list(self.chain.steps.order_by("position"))

    def test_steps_without_room_stack_up_to_the_pin_and_the_rest_goes_on(self) -> None:
        editing.set_part_time(self.steps[2].parts.get(), at(12, 7, 18))  # nothing is free before 18:00

        self.assertEqual(shown(self.steps[0]), [(at(12, 7, 16), at(12, 7, 17), "no room")])
        self.assertEqual(shown(self.steps[1]), [(at(12, 7, 17), at(12, 7, 18), "no room")])
        self.assertEqual(shown(self.steps[2]), [(at(12, 7, 18), at(12, 7, 19), "pinned")])
        self.assertEqual(shown(self.steps[3]), [(at(12, 7, 19), at(12, 7, 20), "")])
        first = Step.objects.get(pk=self.steps[0].pk)
        self.assertEqual((first.start, first.late, first.unplaceable), (None, True, False))

    def test_nothing_goes_ahead_of_work_without_room(self) -> None:
        Step.objects.filter(pk=self.steps[0].pk).update(duration_minutes=120)

        editing.set_part_time(self.steps[2].parts.get(), at(12, 7, 19))  # an hour before it: step 2 would fit

        self.assertEqual(shown(self.steps[0]), [(at(12, 7, 16), at(12, 7, 18), "no room")])
        self.assertEqual(shown(self.steps[1]), [(at(12, 7, 18), at(12, 7, 19), "no room")])

    def test_when_the_pin_is_over_the_work_before_it_stays_before_it(self) -> None:
        editing.set_part_time(self.steps[1].parts.get(), at(12, 8, 18))
        replan(at(12, 8, 20))

        self.assertEqual(shown(self.steps[0]), [(at(12, 8, 17), at(12, 8, 18), "no room")])
        self.assertEqual(self.steps[1].parts.get().start, at(12, 8, 18))

    def test_a_step_with_a_pin_cannot_be_reordered_past_another_pin(self) -> None:
        editing.set_part_time(self.steps[1].parts.get(), at(12, 8, 18))
        editing.set_part_time(self.steps[2].parts.get(), at(12, 9, 18))

        with self.assertRaisesMessage(PlannerError, "It is pinned at Wed 9 Dec 18:00, which is out of order there"):
            editing.move_step_to(self.steps[2], 2)

        self.assertEqual(Step.objects.get(pk=self.steps[2].pk).position, 3)  # nothing changed

    def test_a_pinned_part_cannot_grow_into_a_later_pin(self) -> None:
        editing.set_part_time(self.steps[1].parts.get(), at(12, 8, 18))
        editing.set_part_time(self.steps[2].parts.get(), at(12, 8, 19))

        with self.assertRaisesMessage(PlannerError, "Step 3 comes after it"):
            editing.resize_part(self.steps[1].parts.get(), 90)

    def test_a_chain_that_cannot_start_keeps_its_pins_and_their_order(self) -> None:
        blocker = make_chain(1, title="Blocker")
        self.chain.depends_on.add(blocker)
        editing.set_part_time(self.steps[2].parts.get(), at(12, 9, 18))
        Step.objects.filter(series=blocker).update(duration_minutes=24 * 60 * 3)  # fits in no window

        replan(NOW)

        self.assertTrue(Step.objects.get(pk=self.steps[2].pk).unplaceable)
        self.assertEqual(shown(self.steps[2]), [(at(12, 9, 18), at(12, 9, 19), "pinned")])
        Step.objects.filter(series=blocker).update(duration_minutes=60)
        replan(NOW)
        self.assertEqual(shown(self.steps[2]), [(at(12, 9, 18), at(12, 9, 19), "pinned")])


class PagesTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.force_login(get_user_model().objects.create_superuser("admin", "admin@example.com", "admin"))
        self.chain = make_chain(2)
        replan(NOW)
        self.first, self.second = self.chain.steps.order_by("position")
        editing.set_part_time(self.second.parts.get(), at(12, 7, 18))  # where the first one was

    def test_every_page_says_so(self) -> None:
        reason = escape("no room before what you pinned at Mon 7 Dec 18:00")
        week = reverse("planner:week") + "?start=2026-12-07"
        for url in (week, reverse("planner:series_detail", args=[self.chain.pk]), reverse("planner:series_list")):
            self.assertContains(self.client.get(url), reason)

    def test_the_week_shows_it_before_the_pin_and_lets_you_move_it(self) -> None:
        page = self.client.get(reverse("planner:week") + "?start=2026-12-07")

        blocks = [block for day in page.context["week"].days for block in day.blocks if block.occurrence.no_room]
        self.assertEqual([(b.begin, b.finish, b.editable, b.rest) for b in blocks], [(17 * 60, 18 * 60, True, 0)])
        self.assertContains(page, "no-room")

    def test_next_is_the_first_thing_that_has_time(self) -> None:
        page = self.client.get(reverse("planner:series_list"))

        self.assertEqual([item["next"] for item in page.context["overview"]], [at(12, 7, 18)])

    def test_it_does_not_count_as_something_you_overlap(self) -> None:
        event = Series.objects.create(
            title="Call", kind=Series.Kind.SINGLE, start=at(12, 7, 10), duration_minutes=60, priority=1
        )

        self.assertEqual(editing.move_occurrence(event, at(12, 7, 10), at(12, 7, 17)), [])


def check_order(test: SimpleTestCase, plan: Plan, steps: list[StepSpec]) -> None:
    """The rule itself: read in order, a chain's parts with time never overlap or go back, and those without room
    end by the next pin."""
    parts = [part for step in steps for part in plan.placements[step.id].parts]
    timed = [part for part in parts if not part.no_room]
    for one, next_one in zip(timed, timed[1:], strict=False):
        test.assertLessEqual(one.end, next_one.start)
    for number, part in enumerate(parts):
        if part.no_room:
            pin = next(later for later in parts[number:] if later.pinned)
            test.assertLessEqual(part.end, pin.start)
            test.assertTrue(part.late)


class OrderTests(SimpleTestCase):
    """Whatever is pinned, the order of a chain holds and all of its work is accounted for."""

    def problem(self, rng: random.Random) -> tuple[Problem, list[StepSpec]]:
        chain = SeriesSpec(
            1,
            "Chain",
            Kind.CHAIN,
            priority=10,
            draining=rng.random() < 0.5,
            window_start=rng.choice([None, time(9), time(18)]),
            window_end=rng.choice([None, time(22)]),
            deadline=rng.choice([None, at(12, 12)]),
            spread=rng.random() < 0.3,
        )
        work = SeriesSpec(
            2,
            "Work",
            Kind.RECURRING,
            priority=90,
            start=at(12, 7, 9),
            duration_minutes=480,
            rrule="FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR",
        )
        steps: list[StepSpec] = []
        parts: list[PartSpec] = []
        cursor = at(12, 7, 6)
        for position in range(1, rng.randint(2, 5)):
            lengths = [rng.choice([30, 60, 90, 120]) for _ in range(rng.randint(1, 4))]
            split = len(lengths) > 1 or rng.random() < 0.3
            extra = rng.choice([-30, 0, 0, 45]) if split else 0
            step = StepSpec(position, 1, position, duration_minutes=max(30, sum(lengths) + extra), splittable=split)
            steps.append(step)
            for index, length in enumerate(lengths):
                cursor += timedelta(minutes=rng.choice([0, 30, 120, 600]))
                end = cursor + timedelta(minutes=length)
                number = len(parts)
                parts.append(PartSpec(number, position, index, cursor, end, pinned=rng.random() < 0.35))
                cursor = end
        limits = rng.choice(
            [
                Limits(),
                Limits(block=timedelta(hours=2), daily=timedelta(hours=4), rest_per_hour=15),
                Limits(block=timedelta(hours=1), freeze=timedelta(hours=48)),
            ]
        )
        now = at(12, 7, 7) + timedelta(hours=rng.choice([0, 0, 5, 30, 100]))
        horizon = timedelta(days=40)
        return Problem(now, AMS, [chain, work], steps, parts, limits=limits, horizon=horizon), steps

    def test_work_never_goes_after_a_later_pin(self) -> None:
        squeezed = 0
        for seed in range(400):
            with self.subTest(seed=seed):
                problem, steps = self.problem(random.Random(seed))
                plan = solve(problem)
                if plan.unplaceable:
                    continue
                check_order(self, plan, steps)
                for step in steps:
                    placed = plan.placements[step.id].parts
                    self.assertEqual(sum((p.length for p in placed), timedelta()), step.length)
                    pins = [p for p in problem.parts if p.step_id == step.id and p.pinned]
                    kept = {p.pk: p.start for p in placed if p.pinned}
                    for pin in pins:  # a pin with nothing left of its step is dropped, the others never move
                        if pin.id in kept:
                            self.assertEqual(kept[pin.id], pin.start)
                squeezed += any(p.no_room for step in steps for p in plan.placements[step.id].parts)
        self.assertGreater(squeezed, 50)  # the generator does make the case

    def test_a_step_that_may_not_be_split_has_room_whole_or_not_at_all(self) -> None:
        chain = SeriesSpec(1, "Chain", Kind.CHAIN)
        steps = [StepSpec(1, 1, 1, duration_minutes=120), StepSpec(2, 1, 2, duration_minutes=60)]
        pin = PartSpec(5, 2, 0, at(12, 7, 8, 30), at(12, 7, 9, 30), pinned=True)  # 90 minutes from 07:00

        plan = solve(Problem(at(12, 7, 7), AMS, [chain], steps, [pin]))

        part = plan.placements[1].parts[0]
        self.assertEqual((part.start, part.end, part.no_room), (at(12, 7, 6, 30), at(12, 7, 8, 30), True))

    def test_a_step_over_the_block_limit_says_what_to_do(self) -> None:
        chain = SeriesSpec(1, "Chain", Kind.CHAIN, draining=True)
        steps = [StepSpec(1, 1, 1, duration_minutes=180), StepSpec(2, 1, 2, duration_minutes=60)]
        pin = PartSpec(5, 2, 0, at(12, 8, 12), at(12, 8, 13), pinned=True)

        plan = solve(Problem(NOW, AMS, [chain], steps, [pin], limits=Limits(block=timedelta(hours=2))))

        self.assertEqual(
            plan.placements[1].reason,
            "180 min: longer than the 120-minute limit for one block: allow splitting or shorten it",
        )
        self.assertEqual(plan.placements[2].start, at(12, 8, 12))

    def test_it_takes_no_time_from_anything_else(self) -> None:
        chain = SeriesSpec(1, "Chain", Kind.CHAIN, priority=10, window_start=time(18))
        other = SeriesSpec(2, "Other", Kind.CHAIN, priority=1)
        steps = [StepSpec(1, 1, 1), StepSpec(2, 1, 2), StepSpec(3, 2, 1)]
        pin = PartSpec(5, 2, 0, at(12, 7, 8), at(12, 7, 9), pinned=True)

        plan = solve(Problem(at(12, 7, 7), AMS, [chain, other], steps, [pin]))

        self.assertTrue(plan.placements[1].parts[0].no_room)  # shown 07:00-08:00
        self.assertEqual(plan.placements[3].start, at(12, 7, 7))

    def test_the_freeze_horizon_does_not_make_it_real(self) -> None:
        chain = SeriesSpec(1, "Chain", Kind.CHAIN, window_start=time(18))
        steps = [StepSpec(1, 1, 1), StepSpec(2, 1, 2)]
        parts = [
            PartSpec(4, 1, 0, at(12, 7, 11), at(12, 7, 12), no_room=True),
            PartSpec(5, 2, 0, at(12, 7, 12), at(12, 7, 13), pinned=True),
        ]

        plan = solve(Problem(NOW, AMS, [chain], steps, parts, limits=Limits(freeze=timedelta(hours=48))))

        self.assertTrue(plan.placements[1].parts[0].no_room)


class StableTests(FrozenClockMixin, TestCase):
    def test_a_second_re_plan_changes_nothing(self) -> None:
        make_work(priority=90)
        rng = random.Random(1)
        for number in range(12):
            chain = make_chain(0, title=f"Chain {number}", window_start=None, window_end=None, draining=number % 2 == 0)
            moment = at(12, 7, 8)
            for position in range(1, 4):
                lengths = [rng.choice([30, 60, 120]) for _ in range(rng.randint(1, 4))]
                step = Step.objects.create(
                    series=chain, position=position, title="S", duration_minutes=sum(lengths), splittable=True
                )
                for index, length in enumerate(lengths):
                    moment += timedelta(minutes=rng.choice([0, 60]))
                    end = moment + timedelta(minutes=length)
                    StepPart.objects.create(step=step, index=index, start=moment, end=end, pinned=rng.random() < 0.4)
                    moment = end
        replan(NOW)
        stored = list(StepPart.objects.order_by("pk").values())

        self.assertTrue(any(row["no_room"] for row in stored))
        self.assertEqual(replan(NOW), [])
        self.assertEqual(list(StepPart.objects.order_by("pk").values()), stored)
