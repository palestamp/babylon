from datetime import time, timedelta
from typing import Any

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from planner.forms import SeriesForm
from planner.models import Series, Step
from planner.services.scheduler import plan, replan

from .helpers import NOW, at, make_chain, make_work

GAP = timedelta(minutes=30)


def run(**kwargs: Any) -> Any:
    series = list(Series.objects.all())
    return plan(series, Step.objects.all(), [], NOW, recovery=GAP, **kwargs)


def step_starts(chain: Series) -> list[Any]:
    return [o.start for o in run().occurrences if o.series == chain]


def draining_chain(steps: int = 1, **fields: Any) -> Series:
    return make_chain(steps, draining=True, window_start=time(8), window_end=time(22), **fields)


class RecoveryGapTests(TestCase):
    def test_a_draining_step_starts_half_an_hour_after_work_ends(self) -> None:
        make_work(draining=True)
        chain = draining_chain()

        self.assertEqual(step_starts(chain), [at(12, 7, 18, 30)])

    def test_a_step_that_is_not_draining_starts_right_after_work(self) -> None:
        make_work(draining=True)
        chain = make_chain(1)  # not draining, evening window

        self.assertEqual(step_starts(chain), [at(12, 7, 18)])

    def test_work_that_is_not_draining_needs_no_gap(self) -> None:
        make_work()
        chain = make_chain(1, draining=True)  # evening window

        self.assertEqual(step_starts(chain), [at(12, 7, 18)])

    def test_the_gap_also_holds_before_a_draining_event(self) -> None:
        make_work(draining=True)  # starts 09:00; a one-hour step from 08:00 would end 09:00 with no break
        chain = draining_chain()

        starts = step_starts(chain)

        self.assertNotEqual(starts, [at(12, 7, 8)])
        self.assertEqual(starts, [at(12, 7, 18, 30)])
        shorter = draining_chain(0)
        Step.objects.create(series=shorter, position=1, title="Short", duration_minutes=30)
        self.assertEqual(step_starts(shorter), [at(12, 7, 8)])  # 08:00-08:30 leaves 30 minutes before work

    def test_consecutive_steps_of_a_draining_chain_keep_the_gap(self) -> None:
        chain = draining_chain(3)

        self.assertEqual(step_starts(chain), [at(12, 7, 8), at(12, 7, 9, 30), at(12, 7, 11)])

    def test_the_chains_own_break_and_the_recovery_gap_combine_as_the_larger(self) -> None:
        longer = draining_chain(2, min_gap_minutes=90)
        self.assertEqual(step_starts(longer), [at(12, 7, 8), at(12, 7, 10, 30)])

    def test_two_draining_chains_keep_apart(self) -> None:
        first = draining_chain(1, title="Theory", priority=20)
        second = draining_chain(1, title="Reading", priority=10)

        self.assertEqual(step_starts(first), [at(12, 7, 8)])
        self.assertEqual(step_starts(second), [at(12, 7, 9, 30)])

    def test_non_draining_events_can_sit_next_to_a_draining_step(self) -> None:
        Series.objects.create(
            title="Lunch", kind=Series.Kind.SINGLE, priority=90, start=at(12, 7, 12), duration_minutes=60
        )
        chain = draining_chain(2, min_gap_minutes=0)
        Step.objects.filter(series=chain, position=1).update(duration_minutes=240)  # 08:00-12:00

        self.assertEqual(step_starts(chain)[0], at(12, 7, 8))
        self.assertEqual(step_starts(chain)[1], at(12, 7, 13))  # lunch is not draining: no break around it

    def test_a_suppressed_occurrence_leaves_no_buffer(self) -> None:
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

        self.assertEqual(step_starts(chain), [at(12, 8, 8)])  # the vacation itself blocks the day; Tuesday morning

    def test_parts_of_a_split_step_keep_the_gap_between_them(self) -> None:
        # a quiet 10 minutes between two free stretches: the parts must not sit that close
        Series.objects.create(
            title="Call", kind=Series.Kind.SINGLE, priority=90, start=at(12, 7, 9), duration_minutes=10
        )
        chain = make_chain(0, draining=True, window_start=time(8), window_end=time(10))
        Step.objects.create(
            series=chain, position=1, title="Study", duration_minutes=100, splittable=True, min_part_minutes=30
        )

        parts = [o for o in run().occurrences if o.series == chain]

        for before, after in zip(parts, parts[1:], strict=False):
            self.assertGreaterEqual(after.start - before.end, GAP)

    def test_a_finished_step_still_reserves_its_buffer(self) -> None:
        chain = draining_chain(1)
        replan(NOW)
        Step.objects.filter(series=chain).update(done_at=at(12, 7, 9))
        other = draining_chain(1, title="Reading", priority=1)

        replan(NOW)

        self.assertEqual(Step.objects.get(series=other).start, at(12, 7, 9, 30))

    def test_without_a_recovery_time_nothing_changes(self) -> None:
        make_work(draining=True)
        chain = make_chain(1, draining=True)

        result = plan(list(Series.objects.all()), Step.objects.all(), [], NOW)

        self.assertEqual([o.start for o in result.occurrences if o.series == chain], [at(12, 7, 18)])
        self.assertEqual(result.clashes, [])


class ClashTests(TestCase):
    def fixed(self, title: str, start: Any, minutes: int, **fields: Any) -> Series:
        return Series.objects.create(
            title=title, kind=Series.Kind.SINGLE, start=start, duration_minutes=minutes, draining=True, **fields
        )

    def test_two_fixed_draining_events_too_close_are_reported(self) -> None:
        a = self.fixed("Lecture", at(12, 8, 9), 60)
        b = self.fixed("Meeting", at(12, 8, 10, 10), 60)

        clashes = run().clashes

        self.assertEqual([(x.series, y.series) for x, y in clashes], [(a, b)])

    def test_enough_time_between_them_is_fine(self) -> None:
        self.fixed("Lecture", at(12, 8, 9), 60)
        self.fixed("Meeting", at(12, 8, 10, 30), 60)

        self.assertEqual(run().clashes, [])

    def test_events_that_are_not_draining_never_clash(self) -> None:
        self.fixed("Lecture", at(12, 8, 9), 60)
        Series.objects.create(
            title="Lunch", kind=Series.Kind.SINGLE, start=at(12, 8, 10), duration_minutes=60, draining=False
        )

        self.assertEqual(run().clashes, [])

    def test_a_lower_priority_fixed_event_next_to_a_placed_step_is_reported(self) -> None:
        chain = draining_chain(1, priority=50)
        self.fixed("Late call", at(12, 7, 9), 30, priority=1)  # placed after the step, 08:00-09:00

        clashes = run().clashes

        self.assertEqual([(a.series, b.series.title) for a, b in clashes], [(chain, "Late call")])

    def test_a_suppressed_event_is_not_reported(self) -> None:
        self.fixed("Lecture", at(12, 8, 9), 60, priority=5)
        self.fixed("Meeting", at(12, 8, 9, 30), 60, priority=1)  # overlaps the lecture, so it is suppressed

        self.assertEqual(run().clashes, [])


class RecoveryPageTests(TestCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_user("u", password="p"))

    def tomorrow(self, hour: int, minute: int = 0) -> Any:
        from datetime import datetime

        from django.utils import timezone

        day = timezone.localdate() + timedelta(days=1)
        return datetime.combine(day, time(hour, minute), tzinfo=timezone.get_current_timezone())

    def test_the_agenda_warns_and_marks_draining_items(self) -> None:
        for title, start in (("Lecture", self.tomorrow(9)), ("Meeting", self.tomorrow(10, 10))):
            Series.objects.create(title=title, kind=Series.Kind.SINGLE, start=start, duration_minutes=60, draining=True)

        response = self.client.get(reverse("planner:agenda"))

        self.assertContains(response, "Not enough time to recover")
        self.assertContains(response, "10 min between")
        self.assertContains(response, 'title="mentally draining"')

    @override_settings(PLANNER_RECOVERY_MINUTES=5, PLANNER_MAX_BLOCK_MINUTES=0)
    def test_the_gap_comes_from_the_setting(self) -> None:
        for title, start in (("Lecture", self.tomorrow(9)), ("Meeting", self.tomorrow(10, 10))):
            Series.objects.create(title=title, kind=Series.Kind.SINGLE, start=start, duration_minutes=60, draining=True)

        self.assertNotContains(self.client.get(reverse("planner:agenda")), "Not enough time to recover")

    def test_the_series_page_says_draining(self) -> None:
        series = make_work(draining=True)

        self.assertContains(self.client.get(reverse("planner:series_detail", args=[series.pk])), "· draining")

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
