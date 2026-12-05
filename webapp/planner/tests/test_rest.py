from datetime import time, timedelta
from typing import Any

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from planner.forms import SeriesForm
from planner.models import Series, Step, StepPart
from planner.services import scheduler as sch
from planner.services.scheduler import Limits, plan, replan

from .helpers import NOW, at, make_chain, make_work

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


def draining_chain(**fields: Any) -> Series:
    values: dict[str, Any] = {"draining": True, "window_start": time(8), "window_end": time(22), **fields}
    return make_chain(0, **values)


def add_step(chain: Series, minutes: int, **fields: Any) -> Step:
    position = chain.steps.count() + 1
    return Step.objects.create(
        series=chain, position=position, title=f"Step {position}", duration_minutes=minutes, **fields
    )


def starts(result: sch.Plan, chain: Series) -> list[Any]:
    return [o.start for o in result.occurrences if o.series == chain]


class RestRuleTests(TestCase):
    def test_rest_is_a_quarter_of_the_block_rounded_up_to_five_minutes(self) -> None:
        minutes = {m: LIMITS.rest_for(timedelta(minutes=m)) // timedelta(minutes=1) for m in (30, 45, 60, 120)}

        self.assertEqual(minutes, {30: 10, 45: 15, 60: 15, 120: 30})

    def test_a_long_fixed_event_counts_as_at_most_a_full_block(self) -> None:
        self.assertEqual(LIMITS.rest_for(timedelta(hours=9)), timedelta(minutes=30))

    def test_without_a_block_limit_a_long_event_still_counts_as_two_hours(self) -> None:
        self.assertEqual(Limits(rest_per_hour=15).rest_for(timedelta(hours=9)), timedelta(minutes=30))

    def test_no_rate_no_rest(self) -> None:
        self.assertEqual(Limits(block=timedelta(hours=2)).rest_for(timedelta(hours=2)), timedelta())


class RestBetweenBlocksTests(TestCase):
    def test_an_hour_of_work_earns_fifteen_minutes(self) -> None:
        chain = draining_chain()
        for _ in range(3):
            add_step(chain, 60)
        self.assertEqual(starts(run(), chain), [at(12, 7, 8), at(12, 7, 9, 15), at(12, 7, 10, 30)])

    def test_two_hours_earn_thirty_minutes(self) -> None:
        chain = draining_chain()
        for _ in range(3):
            add_step(chain, 120)
        self.assertEqual(starts(run(), chain), [at(12, 7, 8), at(12, 7, 10, 30), at(12, 7, 13)])

    def test_half_an_hour_earns_ten_minutes(self) -> None:
        chain = draining_chain()
        add_step(chain, 30)
        add_step(chain, 30)
        self.assertEqual(starts(run(), chain), [at(12, 7, 8), at(12, 7, 8, 40)])

    def test_the_chains_own_break_and_the_rest_combine_as_the_larger(self) -> None:
        chain = draining_chain(min_gap_minutes=90)
        add_step(chain, 60)
        add_step(chain, 60)
        self.assertEqual(starts(run(), chain), [at(12, 7, 8), at(12, 7, 10, 30)])

    def test_two_draining_chains_rest_between_their_blocks(self) -> None:
        first = draining_chain(title="Theory", priority=20)
        second = draining_chain(title="Reading", priority=10)
        add_step(first, 60)
        add_step(second, 60)
        result = run()
        self.assertEqual(starts(result, first), [at(12, 7, 8)])
        self.assertEqual(starts(result, second), [at(12, 7, 9, 15)])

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
        other = draining_chain(title="Reading", priority=1)
        add_step(other, 60)
        self.assertEqual(starts(run(), other), [at(12, 7, 9, 15)])


class RestAroundFixedEventsTests(TestCase):
    def test_learning_starts_half_an_hour_after_work(self) -> None:
        make_work(draining=True)  # 09:00-18:00
        chain = make_chain(0, draining=True, window_start=time(18), window_end=time(22))
        add_step(chain, 60)
        self.assertEqual(starts(run(), chain), [at(12, 7, 18, 30)])

    def test_a_step_must_leave_its_rest_before_work_starts(self) -> None:
        make_work(draining=True)
        fits = draining_chain(title="Short", priority=2)
        add_step(fits, 45)  # 08:00-08:45, rest 15 minutes: exactly until 09:00
        long = draining_chain(title="Long", priority=1)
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
        chain = draining_chain()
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
        chain = draining_chain()
        add_step(chain, 60)  # the lecture's rest lasts until 09:15, past the start of the call

        self.assertEqual(starts(run(), chain), [at(12, 7, 9, 15)])

    def test_the_rest_is_kept_before_work_that_starts_as_the_window_closes(self) -> None:
        make_work(draining=True)  # 09:00
        Series.objects.create(
            title="Gym", kind=Series.Kind.SINGLE, priority=90, start=at(12, 7, 7), duration_minutes=60
        )
        chain = make_chain(0, draining=True, window_start=time(6), window_end=time(9))
        add_step(chain, 60)  # 08:00-09:00 would run straight into Work

        self.assertEqual(starts(run(), chain), [at(12, 8, 6)])

    def test_work_that_is_not_marked_needs_no_rest(self) -> None:
        make_work()
        chain = make_chain(0, draining=True, window_start=time(18), window_end=time(22))
        add_step(chain, 60)
        self.assertEqual(starts(run(), chain), [at(12, 7, 18)])

    def test_a_chain_that_is_not_marked_needs_no_rest(self) -> None:
        make_work(draining=True)
        chain = make_chain(0, window_start=time(18), window_end=time(22))
        add_step(chain, 60)
        add_step(chain, 60)
        self.assertEqual(starts(run(), chain), [at(12, 7, 18), at(12, 7, 19)])

    def test_without_a_block_limit_long_work_still_earns_half_an_hour(self) -> None:
        make_work(draining=True)
        chain = make_chain(0, draining=True, window_start=time(18), window_end=time(23))
        add_step(chain, 60)

        result = run(Limits(rest_per_hour=15))

        self.assertEqual(starts(result, chain), [at(12, 7, 18, 30)])  # the switch for one limit doesn't change another

    def test_without_a_rate_there_is_no_rest(self) -> None:
        make_work(draining=True)
        chain = make_chain(0, draining=True, window_start=time(18), window_end=time(22))
        add_step(chain, 60)
        self.assertEqual(starts(run(Limits(block=timedelta(hours=2))), chain), [at(12, 7, 18)])

    def test_a_suppressed_work_day_earns_no_rest(self) -> None:
        Series.objects.create(
            title="Vacation",
            kind=Series.Kind.RECURRING,
            priority=100,
            start=at(12, 7),
            duration_minutes=24 * 60,
            rrule="FREQ=DAILY;COUNT=1",
        )
        make_work(draining=True, until=at(12, 7, 9))  # Monday's work is suppressed by the vacation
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

        self.assertFalse(any(o.suppressed for o in result.occurrences))
        self.assertFalse(hasattr(result, "clashes"))


class RestSettingTests(TestCase):
    def test_the_rate_comes_from_the_setting(self) -> None:
        chain = draining_chain()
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
        self.client.force_login(get_user_model().objects.create_user("u", password="p"))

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
                "color": "#336699",
                "start_0": "2026-12-07",
                "start_1": "09:00",
                "duration_minutes": "540",
                "rrule": "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR",
                "min_gap_minutes": "0",
            }
        )

        self.assertTrue(form.is_valid(), form.errors)
        self.assertTrue(form.save().draining)
