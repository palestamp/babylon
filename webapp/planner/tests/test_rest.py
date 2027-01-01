from dataclasses import replace
from datetime import time, timedelta
from typing import Any

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from planner.forms import SeriesForm
from planner.models import Series, Step, StepPart
from planner.services import scheduler as sch
from planner.services.scheduler import Limits, replan

from .helpers import NOW, PRESET, at, fresh, make_chain, make_work, moments, plan

LIMITS = Limits(block=timedelta(hours=2), rest_per_hour=15)


def run(limits: Limits = LIMITS) -> sch.Plan:
    return plan(
        list(Series.objects.all()),
        list(Step.objects.all()),
        [],
        NOW,
        parts=list(StepPart.objects.all()),
        limits=limits,
    )


TODAY = at(12, 7, 22)  # a deadline that leaves one day, or the work would go to lighter ones


def draining_chain(**fields: Any) -> Series:
    values: dict[str, Any] = {"draining": True, "opens": time(8), "closes": time(22), **fields}
    return make_chain(0, **values)


def add_step(chain: Series, minutes: int, **fields: Any) -> Step:
    position = chain.steps.count() + 1
    return Step.objects.create(
        series=chain, position=position, title=f"Step {position}", duration_minutes=minutes, **fields
    )


def starts(result: sch.Plan, chain: Series) -> list[Any]:
    return [o.start for o in result.occurrences if o.series == chain]


NO_BLOCK = Limits(rest_per_hour=15)
NO_RATE = Limits(block=timedelta(hours=2))
# what it shows, the limits, {minutes of work: minutes of rest}
RESTS: list[tuple[str, Limits, dict[int, int]]] = [
    ("a quarter, rounded up to five minutes", LIMITS, {30: 10, 45: 15, 60: 15, 120: 30}),
    ("never more than the maximum", LIMITS, {3 * 60: 30, 9 * 60: 30}),
    ("whatever was done", replace(LIMITS, max_rest=timedelta(minutes=20)), {60: 15, 90: 20, 9 * 60: 20}),
    ("a higher maximum leaves a long event its rest", replace(LIMITS, max_rest=timedelta(hours=1)), {180: 45, 540: 60}),
    ("without a block limit too", NO_BLOCK, {9 * 60: 30}),
    ("a longer block limit earns no more", replace(LIMITS, block=timedelta(minutes=140)), {140: 30, 9 * 60: 30}),
    ("nor does a shorter one earn less", replace(LIMITS, block=timedelta(hours=1)), {90: 25, 9 * 60: 30}),
    ("no rate, no rest", NO_RATE, {120: 0}),
]


class RestRuleTests(TestCase):
    def test_how_much_rest_work_earns(self) -> None:
        for name, limits, expected in RESTS:
            with self.subTest(name):
                earned = {m: limits.rest_for(timedelta(minutes=m)) // timedelta(minutes=1) for m in expected}
                self.assertEqual(earned, expected)


# the length of each step, when the steps start
BLOCKS = [
    ([60, 60, 60], "7 8:00, 7 9:15, 7 10:30"),
    ([120, 120, 120], "7 8:00, 7 10:30, 7 13:00"),
    ([30, 30], "7 8:00, 7 8:40"),
]


class RestBetweenBlocksTests(TestCase):
    def test_steps_rest_between_them(self) -> None:
        for lengths, expected in BLOCKS:
            with fresh(self, f"{lengths} minutes"):
                chain = draining_chain(deadline=TODAY)
                for minutes in lengths:
                    add_step(chain, minutes)

                self.assertEqual(starts(run(), chain), moments(expected))

    def test_two_draining_chains_rest_between_their_blocks(self) -> None:
        first = draining_chain(title="Theory", priority=20, deadline=TODAY)
        second = draining_chain(title="Reading", priority=10, deadline=TODAY)
        add_step(first, 60)
        add_step(second, 60)
        result = run()
        self.assertEqual(starts(result, first), [at(12, 7, 8)])
        self.assertEqual(starts(result, second), [at(12, 7, 9, 15)])

    def test_three_hours_as_one_event_or_as_blocks_of_an_hour(self) -> None:
        workshop = Series.objects.create(
            title="Workshop", kind=Series.Kind.SINGLE, start=at(12, 7, 9), duration_minutes=180, draining=True
        )
        after = draining_chain(opens=time(9), deadline=TODAY)
        add_step(after, 60)
        hours = replace(LIMITS, block=timedelta(hours=1))
        self.assertEqual(starts(run(hours), workshop), [at(12, 7, 9)])  # in one go: the limit is for blocks
        self.assertEqual(starts(run(hours), after), [at(12, 7, 12, 30)])

        Series.objects.all().delete()
        project = draining_chain(opens=time(9), deadline=TODAY)
        add_step(project, 180, splittable=True)
        self.assertEqual(starts(run(hours), project), [at(12, 7, 9), at(12, 7, 10, 15), at(12, 7, 11, 30)])

    def test_after_overlapping_events_the_latest_rest_counts(self) -> None:
        for title, hour, minutes in (("Lecture", 9, 180), ("Call", 11, 65)):  # until 12:00 and 12:05
            Series.objects.create(
                title=title, kind=Series.Kind.SINGLE, start=at(12, 7, hour), duration_minutes=minutes, draining=True
            )
        chain = draining_chain(opens=time(9), deadline=TODAY)
        add_step(chain, 60)

        self.assertEqual(starts(run(), chain), [at(12, 7, 12, 30)])  # 30 min after the first, only 20 after the last

    def test_pieces_of_a_split_step_rest_between_them(self) -> None:
        chain = draining_chain()
        add_step(chain, 180, splittable=True, min_part_minutes=30)
        parts = [o for o in run().occurrences if o.series == chain]

        self.assertGreaterEqual(len(parts), 2)
        for before, after in zip(parts, parts[1:], strict=False):
            self.assertGreaterEqual(after.start - before.end, LIMITS.rest_for(before.end - before.start))

    def test_a_finished_step_still_earns_its_rest(self) -> None:
        chain = draining_chain()
        done = add_step(chain, 60)
        Step.objects.filter(pk=done.pk).update(done_at=at(12, 7, 9), start=at(12, 7, 8), end=at(12, 7, 9))
        StepPart.objects.create(step=done, index=0, start=at(12, 7, 8), end=at(12, 7, 9), done_at=at(12, 7, 9))
        other = draining_chain(title="Reading", priority=1, deadline=TODAY)
        add_step(other, 60)
        self.assertEqual(starts(run(), other), [at(12, 7, 9, 15)])


# what it shows, whether Work (09:00-18:00) and the chain (from 18:00) are draining, the limits, when its two steps start
AFTER_WORK = [
    ("half an hour after work", True, True, LIMITS, "7 18:30, 7 19:45"),
    ("work that isn't marked needs no rest", False, True, LIMITS, "7 18:00, 7 19:15"),
    ("a chain that isn't marked needs no rest", True, False, LIMITS, "7 18:00, 7 19:00"),
    ("no block limit: long work still earns half an hour", True, True, NO_BLOCK, "7 18:30, 7 19:45"),
    ("no rate, no rest", True, True, NO_RATE, "7 18:00, 7 19:00"),
]


class RestAroundFixedEventsTests(TestCase):
    def test_when_an_evening_chain_starts_after_work(self) -> None:
        for name, work, draining, limits, expected in AFTER_WORK:
            with fresh(self, name):
                make_work(draining=work)
                chain = make_chain(0, draining=draining, deadline=TODAY)
                add_step(chain, 60)
                add_step(chain, 60)

                self.assertEqual(starts(run(limits), chain), moments(expected))

    def test_a_step_must_leave_its_rest_before_work_starts(self) -> None:
        make_work(draining=True)
        fits = draining_chain(title="Short", priority=2, deadline=TODAY)
        add_step(fits, 45)  # 08:00-08:45, rest 15 minutes: exactly until 09:00
        long = draining_chain(title="Long", priority=1, deadline=TODAY)
        add_step(long, 60)  # would need until 09:15: it waits for the evening
        result = run()
        self.assertEqual(starts(result, fits), [at(12, 7, 8)])
        self.assertEqual(starts(result, long)[0].astimezone(at(1, 1).tzinfo).hour, 18)

    def test_the_rest_is_kept_even_when_a_short_event_sits_before_the_draining_one(self) -> None:
        for title, start, minutes, draining in (("Call", 9, 10, False), ("Lecture", 9, 170, True)):
            Series.objects.create(
                title=title,
                kind=Series.Kind.SINGLE,
                priority=90,
                start=at(12, 7, start, 10 if title == "Lecture" else 0),
                duration_minutes=minutes,
                draining=draining,
            )
        chain = draining_chain(deadline=TODAY)
        add_step(chain, 60)  # 08:00-09:00 would leave only 10 minutes of rest before the lecture at 09:10

        self.assertEqual(starts(run(), chain), [at(12, 7, 12, 30)])  # after the lecture and its rest

    def test_a_rest_that_runs_into_a_short_event_ends_after_it(self) -> None:
        for title, start, minutes, draining in (("Lecture", (8, 0), 60, True), ("Call", (9, 5), 5, False)):
            Series.objects.create(
                title=title,
                kind=Series.Kind.SINGLE,
                priority=90,
                start=at(12, 7, *start),
                duration_minutes=minutes,
                draining=draining,
            )
        chain = draining_chain(deadline=TODAY)
        add_step(chain, 60)  # the lecture's rest lasts until 09:15, past the start of the call

        self.assertEqual(starts(run(), chain), [at(12, 7, 9, 15)])

    def test_the_rest_is_kept_before_work_that_starts_as_the_window_closes(self) -> None:
        make_work(draining=True)  # 09:00
        Series.objects.create(
            title="Gym", kind=Series.Kind.SINGLE, priority=90, start=at(12, 7, 7), duration_minutes=60
        )
        chain = make_chain(0, draining=True, opens=time(6), closes=time(9), deadline=at(12, 9))
        add_step(chain, 60)  # 08:00-09:00 would run straight into Work

        self.assertEqual(starts(run(), chain), [at(12, 8, 6)])

    def test_a_work_day_under_a_vacation_is_still_there_and_earns_rest(self) -> None:
        Series.objects.create(
            title="Vacation",
            kind=Series.Kind.RECURRING,
            priority=100,
            start=at(12, 7),
            duration_minutes=24 * 60,
            rrule="FREQ=DAILY;COUNT=1",
        )
        make_work(draining=True, until=at(12, 7, 9))  # you decide whether Monday's work is skipped
        chain = draining_chain()
        add_step(chain, 60)
        self.assertEqual(starts(run(), chain), [at(12, 8, 8)])

    def test_fixed_draining_events_that_sit_close_are_left_alone(self) -> None:
        for title, hour in (("Lecture", 9), ("Meeting", 10)):
            Series.objects.create(
                title=title,
                kind=Series.Kind.SINGLE,
                start=at(12, 8, hour),
                duration_minutes=60,
                draining=True,
            )

        result = run()

        self.assertEqual(len(result.occurrences), 2)
        self.assertFalse(hasattr(result, "clashes"))


class RestSettingTests(TestCase):
    def test_the_rate_comes_from_the_setting(self) -> None:
        chain = draining_chain(deadline=TODAY)
        add_step(chain, 60)
        add_step(chain, 60)
        replan(NOW)
        self.assertEqual([s.start for s in chain.steps.order_by("position")], [at(12, 7, 8), at(12, 7, 9, 15)])

        with override_settings(PLANNER_REST_MINUTES_PER_HOUR=30):
            replan(NOW)
        self.assertEqual([s.start for s in chain.steps.order_by("position")], [at(12, 7, 8), at(12, 7, 9, 30)])

        with override_settings(PLANNER_REST_MINUTES_PER_HOUR=0, PLANNER_MAX_BLOCK_MINUTES=0):
            replan(NOW)
        self.assertEqual([s.start for s in chain.steps.order_by("position")], [at(12, 7, 8), at(12, 7, 9)])


class DrainingMarkerTests(TestCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))

    def test_the_series_page_says_draining(self) -> None:
        series = make_work(draining=True)

        self.assertContains(self.client.get(reverse("planner:series_detail", args=[series.pk])), "draining")

    def test_the_series_list_has_no_recovery_warning_any_more(self) -> None:
        for title, hour in (("Lecture", 9), ("Meeting", 10)):
            Series.objects.create(
                title=title,
                kind=Series.Kind.SINGLE,
                start=at(12, 8, hour),
                duration_minutes=60,
                draining=True,
            )

        self.assertNotContains(self.client.get(reverse("planner:series_list")), "recover")

    def test_the_form_saves_the_flag(self) -> None:
        form = SeriesForm(
            {
                "title": "Work",
                "kind": "recurring",
                "priority": "50",
                "draining": "on",
                "color": PRESET,
                "start_0": "2026-12-07",
                "start_1": "09:00",
                "duration_minutes": "540",
                "rrule": "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR",
            }
        )

        self.assertTrue(form.is_valid(), form.errors)
        self.assertTrue(form.save().draining)
