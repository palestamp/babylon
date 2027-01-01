import random
from collections import defaultdict
from dataclasses import replace
from datetime import date, time, timedelta
from typing import Any

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from planner.models import DayBudget, Series, Step, StepPart
from planner.services import scheduler as sch
from planner.services.scheduler import Limits, replan

from .helpers import NOW, at, fresh, make_chain, make_work, plan

LIMITS = Limits(block=timedelta(hours=2), daily=timedelta(hours=5), rest_per_hour=15)


def run(limits: Limits = LIMITS, **kwargs: Any) -> sch.Plan:
    return plan(
        list(Series.objects.all()),
        list(Step.objects.all()),
        [],
        NOW,
        parts=list(StepPart.objects.all()),
        limits=limits,
        **kwargs,
    )


def learning(steps: int = 0, **fields: Any) -> Series:
    """A draining chain that may use the whole day."""
    values: dict[str, Any] = {"draining": True, "opens": time(8), "closes": time(22), **fields}
    return make_chain(steps, **values)


def add_step(chain: Series, minutes: int, **fields: Any) -> Step:
    position = chain.steps.count() + 1
    return Step.objects.create(
        series=chain, position=position, title=f"Step {position}", duration_minutes=minutes, **fields
    )


def parts_of(result: sch.Plan, step: Step) -> list[tuple[Any, Any]]:
    return [(p.start, p.end) for p in result.placements[step.pk].parts]


def daily_totals(result: sch.Plan, series: Series) -> dict[date, timedelta]:
    totals: dict[date, timedelta] = defaultdict(timedelta)
    for occurrence in result.occurrences:
        if occurrence.series == series:
            totals[occurrence.start.astimezone(at(1, 1).tzinfo).date()] += occurrence.end - occurrence.start
    return totals


class BlockLimitTests(TestCase):
    def test_a_long_step_that_may_be_split_is_cut_into_blocks_within_the_limit(self) -> None:
        chain = learning()
        step = add_step(chain, 300, splittable=True, min_part_minutes=30)
        result = run()

        parts = parts_of(result, step)
        self.assertGreaterEqual(len(parts), 3)
        self.assertTrue(all(end - start <= timedelta(hours=2) for start, end in parts))
        self.assertEqual(sum((e - s for s, e in parts), timedelta()), timedelta(minutes=300))
        for (begin, end), (start, _) in zip(parts, parts[1:], strict=False):
            self.assertGreaterEqual(start - end, LIMITS.rest_for(end - begin))

    def test_a_long_step_that_may_not_be_split_is_flagged_with_the_reason(self) -> None:
        chain = learning()
        step = add_step(chain, 300)
        after = add_step(chain, 60)
        result = run()

        placement = result.placements[step.pk]
        self.assertTrue(placement.unplaceable)
        self.assertIn("maximum block duration of 120 minutes", placement.reason)
        self.assertTrue(result.placements[after.pk].unplaceable)  # nothing runs ahead of it
        self.assertEqual(result.placements[after.pk].reason, "")

    def test_a_part_of_any_chain_is_limited(self) -> None:
        chain = make_chain(0, opens=time(8), closes=time(22))  # not draining
        whole = add_step(chain, 300, splittable=True, min_part_minutes=30)
        result = run()

        self.assertEqual(
            [end - start for start, end in parts_of(result, whole)], [timedelta(hours=h) for h in (2, 2, 1)]
        )
        self.assertEqual(daily_totals(result, chain), {date(2026, 12, 7): timedelta(hours=5)})  # one after the other

    def test_without_a_block_limit_nothing_changes(self) -> None:
        chain = learning()
        step = add_step(chain, 300)

        result = run(limits=Limits(daily=timedelta(hours=8)))

        self.assertEqual(len(parts_of(result, step)), 1)


class DailyLimitTests(TestCase):
    def test_work_goes_to_light_days_when_nothing_is_due(self) -> None:
        chain = learning()
        add_step(chain, 120, splittable=True, min_part_minutes=30)

        totals = daily_totals(run(), chain)

        self.assertEqual(totals, {date(2026, 12, day): timedelta(minutes=30) for day in range(7, 11)})

    def test_days_get_no_heavier_than_a_deadline_needs(self) -> None:
        chain = learning(deadline=at(12, 9))  # two days for four hours
        add_step(chain, 240, splittable=True, min_part_minutes=30)
        result = run()

        self.assertEqual(daily_totals(result, chain), {date(2026, 12, day): timedelta(hours=2) for day in (7, 8)})
        self.assertEqual(result.late, [])

    def test_the_day_is_full_after_five_hours_and_the_rest_moves_on(self) -> None:
        chain = learning(deadline=at(12, 9))
        steps = [add_step(chain, 120) for _ in range(4)]
        result = run()

        totals = daily_totals(result, chain)
        self.assertTrue(all(total <= timedelta(hours=5) for total in totals.values()))
        self.assertEqual(parts_of(result, steps[2])[0][0], at(12, 8, 8))  # the third 2-hour step waits for Tuesday

    def test_a_day_that_is_exactly_full_takes_nothing_more(self) -> None:
        chain = learning(deadline=at(12, 8))  # all of it is due today, but only five hours fit
        steps = [add_step(chain, minutes) for minutes in (120, 120, 60, 60)]  # 5 h fill Monday

        result = run()

        self.assertEqual(daily_totals(result, chain)[date(2026, 12, 7)], timedelta(hours=5))
        self.assertEqual(parts_of(result, steps[3])[0][0], at(12, 8, 8))  # the last hour waits for Tuesday

    def test_a_draining_event_uses_up_the_budget(self) -> None:
        for draining, starts in ((True, at(12, 12, 18)), (False, at(12, 7, 18))):  # Saturday has no work
            with fresh(self, f"{draining=}"):
                make_work(draining=draining)  # 09:00-18:00
                step = add_step(learning(opens=time(18), title=f"{draining}"), 120)

                self.assertEqual(parts_of(run(), step)[0][0], starts)

    def test_time_under_two_draining_events_counts_once(self) -> None:
        for title, hour in (("Lecture", 9), ("Lab", 10)):  # 09:00-12:00 together
            Series.objects.create(
                title=title, kind=Series.Kind.SINGLE, start=at(12, 7, hour), duration_minutes=120, draining=True
            )
        step = add_step(learning(opens=time(18), deadline=at(12, 8)), 120)

        self.assertEqual(parts_of(run(), step)[0][0], at(12, 7, 18))  # 3 h + 2 h are just the 5 h of the day

    def test_a_block_placed_by_hand_under_draining_events_counts_for_nothing_more(self) -> None:
        for title, hour in (("Lecture", 9), ("Lab", 10)):  # 09:00-12:00 together
            Series.objects.create(
                title=title, kind=Series.Kind.SINGLE, start=at(12, 7, hour), duration_minutes=120, draining=True
            )
        notes = add_step(learning(title="Notes"), 30)
        StepPart.objects.create(step=notes, index=0, start=at(12, 7, 10, 30), end=at(12, 7, 11), pinned=True)
        step = add_step(learning(opens=time(18), deadline=at(12, 8)), 120)

        self.assertEqual(parts_of(run(), step)[0][0], at(12, 7, 18))  # still 3 h, so 2 h more fit

    def test_finished_work_counts_towards_the_day(self) -> None:
        chain = learning()
        first, second, third = (add_step(chain, 120) for _ in range(3))
        for number, step in enumerate((first, second)):
            start = at(12, 7, 8 + 2 * number, 30 * number)
            Step.objects.filter(pk=step.pk).update(done_at=start, start=start, end=start + timedelta(hours=2))
            StepPart.objects.create(step=step, index=0, start=start, end=start + timedelta(hours=2), done_at=start)

        result = run()

        self.assertEqual(parts_of(result, third)[0][0], at(12, 8, 8))  # 4 h done on Monday, 2 more would be 6

    def test_a_splittable_step_fills_the_day_and_continues_the_next(self) -> None:
        chain = learning(deadline=at(12, 8))
        step = add_step(chain, 420, splittable=True, min_part_minutes=30)  # 7 h
        totals = daily_totals(run(), chain)

        self.assertEqual(totals[date(2026, 12, 7)], timedelta(hours=5))
        self.assertEqual(sum(totals.values(), timedelta()), timedelta(hours=7))
        self.assertTrue(step.splittable)


class DayBudgetTests(TestCase):
    """A day can have a budget of its own, more or less than the usual one."""

    def test_a_day_without_budget_takes_no_draining_work(self) -> None:
        chain = learning(deadline=at(12, 9))
        add_step(chain, 240, splittable=True, min_part_minutes=30)

        result = run(limits=replace(LIMITS, days={date(2026, 12, 7): timedelta()}))

        totals = daily_totals(result, chain)
        self.assertNotIn(date(2026, 12, 7), totals)
        self.assertEqual(totals, {date(2026, 12, 8): timedelta(hours=4)})  # the deadline makes Tuesday take it all
        self.assertEqual(result.late, [])

    def test_a_smaller_budget_moves_work_on_to_the_next_day(self) -> None:
        chain = learning(deadline=at(12, 8))
        steps = [add_step(chain, 60) for _ in range(3)]

        result = run(limits=replace(LIMITS, days={date(2026, 12, 7): timedelta(hours=2)}))

        self.assertEqual(daily_totals(result, chain)[date(2026, 12, 7)], timedelta(hours=2))
        self.assertEqual(parts_of(result, steps[2])[0][0], at(12, 8, 8))
        self.assertEqual(
            str(result.placements[steps[2].pk].parts[0].why),
            "Monday's remaining energy budget is too small for this block.",
        )

    def test_a_bigger_budget_lets_the_day_take_more(self) -> None:
        chain = learning(deadline=at(12, 8))
        steps = [add_step(chain, 120) for _ in range(4)]  # 8 h, due today: only 5 fit on a usual day

        result = run(limits=replace(LIMITS, days={date(2026, 12, 7): timedelta(hours=8)}))

        self.assertEqual(daily_totals(result, chain)[date(2026, 12, 7)], timedelta(hours=8))
        self.assertTrue(all(parts_of(result, step)[0][0].date() == date(2026, 12, 7) for step in steps))

    def test_a_day_has_its_budget_also_without_a_usual_one(self) -> None:
        chain = learning(deadline=at(12, 8))
        steps = [add_step(chain, 60) for _ in range(2)]

        result = run(limits=Limits(days={date(2026, 12, 7): timedelta(hours=1)}))

        self.assertEqual(parts_of(result, steps[1])[0][0], at(12, 8, 8))

    def test_the_stored_day_budgets_are_planned_with(self) -> None:
        chain = learning(deadline=at(12, 9))
        add_step(chain, 120, splittable=True, min_part_minutes=30)
        DayBudget.objects.create(date=date(2026, 12, 7), minutes=0)

        replan(NOW)

        self.assertEqual(sch.stored_limits().days, {date(2026, 12, 7): timedelta()})
        self.assertFalse(StepPart.objects.filter(start__lt=at(12, 8)).exists())


class SettingsTests(TestCase):
    def test_the_limits_come_from_the_settings(self) -> None:
        chain = learning(deadline=at(12, 8))
        step = add_step(chain, 120, splittable=True, min_part_minutes=30)
        with override_settings(PLANNER_MAX_BLOCK_MINUTES=60, PLANNER_REST_MINUTES_PER_HOUR=0):
            replan(NOW)
            self.assertEqual(sch.current(NOW)[1].placements[step.pk].parts[0].end - at(12, 7, 8), timedelta(hours=1))
            self.assertEqual(StepPart.objects.filter(step=step).count(), 2)
        with override_settings(PLANNER_MAX_BLOCK_MINUTES=0, PLANNER_MAX_DAILY_MINUTES=0):
            replan(NOW)
            self.assertEqual(StepPart.objects.filter(step=step).count(), 1)


class RandomLimitTests(TestCase):
    def scenario(self, seed: int) -> None:
        rng = random.Random(seed)
        if rng.random() < 0.5:
            make_work(draining=True)
        for number in range(rng.randint(1, 3)):
            chain = learning(
                title=f"Chain {number}",
                priority=rng.choice([1, 5, 10]),
                allowed_weekdays=rng.choice(["0123456", "135", "0123456"]),
                opens=time(rng.choice([8, 12, 18])),
            )
            for _ in range(rng.randint(1, 4)):
                add_step(
                    chain,
                    rng.choice([30, 60, 90, 120, 180, 240]),
                    splittable=rng.random() < 0.6,
                    min_part_minutes=rng.choice([30, 45]),
                    deadline=at(12, 7 + rng.randint(0, 10), 22) if rng.random() < 0.4 else None,
                )

    def test_limits_always_hold(self) -> None:
        for seed in range(20):
            with self.subTest(seed=seed):
                Series.objects.all().delete()
                self.scenario(seed)
                result = run()

                for chain in Series.objects.filter(kind=Series.Kind.CHAIN):
                    for total in daily_totals(result, chain).values():
                        self.assertLessEqual(total, timedelta(hours=5))
                    for occurrence in result.occurrences:
                        if occurrence.series == chain:
                            self.assertLessEqual(occurrence.end - occurrence.start, timedelta(hours=2))


class LimitPageTests(TestCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))

    def test_the_pages_say_why_a_step_cannot_be_placed(self) -> None:
        chain = learning(title="Driving")
        step = add_step(chain, 600)  # 10 hours, may not be split
        replan()

        overview = self.client.get(reverse("planner:series_list"))
        detail = self.client.get(reverse("planner:series_detail", args=[chain.pk]))

        self.assertContains(overview, "Unscheduled")
        self.assertContains(overview, "maximum block duration of 120 minutes")  # the reason, in the chip's tooltip
        self.assertContains(detail, "maximum block duration of 120 minutes")
        step.refresh_from_db()
        self.assertTrue(step.unplaceable)
