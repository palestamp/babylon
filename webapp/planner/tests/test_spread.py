from datetime import datetime, time, timedelta
from typing import Any

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from planner.forms import SeriesForm
from planner.models import Series, Step, StepPart
from planner.services import scheduler as sch
from planner.services.scheduler import plan

from .helpers import AMS, NOW, at, make_chain

DEADLINE = at(12, 17)  # ten days after the Monday the tests start on


def run(now: datetime = NOW) -> sch.Plan:
    return plan(
        list(Series.objects.all()),
        list(Step.objects.all()),
        [],
        now,
        parts=list(StepPart.objects.all()),
    )


def exams(count: int = 5, **fields: Any) -> Series:
    """An evening chain (18:00-22:00 any day) of one-hour steps."""
    values: dict[str, Any] = {"title": "Mock exams", "deadline": DEADLINE, "spread": True, **fields}
    chain = make_chain(0, **values)
    for position in range(1, count + 1):
        Step.objects.create(series=chain, position=position, title=f"Exam {position}", duration_minutes=60)
    return chain


def starts(result: sch.Plan, chain: Series) -> list[Any]:
    return [o.start for o in sorted(result.occurrences, key=lambda o: o.start) if o.series == chain]


def local_days(moments: list[Any]) -> list[int]:
    return [moment.astimezone(AMS).day for moment in moments]


def per_day(moments: list[Any]) -> dict[int, int]:
    counts: dict[int, int] = {}
    for day in local_days(moments):
        counts[day] = counts.get(day, 0) + 1
    return counts


class SpreadTests(TestCase):
    def test_without_spreading_the_steps_are_packed_as_early_as_possible(self) -> None:
        chain = exams(spread=False)

        self.assertEqual(local_days(starts(run(), chain)), [7, 7, 7, 7, 8])  # 18, 19, 20, 21, then tomorrow

    def test_a_chain_with_fewer_steps_than_days_gets_one_step_a_day(self) -> None:
        chain = exams()  # five steps, ten days

        self.assertEqual(local_days(starts(run(), chain)), [7, 8, 9, 10, 11])

    def test_work_is_front_loaded_and_the_last_day_has_one_session_less(self) -> None:
        chain = exams(25, deadline=at(12, 21))  # 25 steps over the 14 days Dec 7-20

        moments = starts(run(), chain)

        counts = per_day(moments)
        self.assertEqual([counts[day] for day in range(7, 18)], [2] * 11)  # full days first ...
        self.assertEqual([counts[day] for day in (18, 19, 20)], [1, 1, 1])  # ... then one a day for what is left
        self.assertNotIn(21, counts)
        self.assertEqual(run().late, [])

    def test_five_steps_over_four_days_are_two_one_one_one(self) -> None:
        chain = exams(5, deadline=at(12, 11))  # Dec 7-10

        self.assertEqual(local_days(starts(run(), chain)), [7, 7, 8, 9, 10])

    def test_following_the_plan_changes_nothing(self) -> None:
        chain = exams(5, deadline=at(12, 11))
        first = Step.objects.get(series=chain, position=1)
        Step.objects.filter(pk=first.pk).update(done_at=at(12, 7, 19), start=at(12, 7, 18), end=at(12, 7, 19))
        StepPart.objects.create(
            step=first, index=0, start=at(12, 7, 18), end=at(12, 7, 19), done_at=at(12, 7, 19)
        )  # the first of Monday's two steps, done as planned

        result = run(at(12, 7, 19, 5))

        self.assertEqual(local_days(starts(result, chain)), [7, 7, 8, 9, 10])
        self.assertEqual(result.late, [])  # the second one is still Monday's, not pushed to Friday

    def test_a_day_that_cannot_be_used_raises_the_share_of_the_next_ones(self) -> None:
        chain = exams(7, deadline=at(12, 11))  # Dec 7-10, but it is already 22:30 on the 7th

        result = run(at(12, 7, 22, 30))

        self.assertEqual(local_days(starts(result, chain)), [8, 8, 8, 9, 9, 10, 10])  # three, two, two
        self.assertEqual(result.late, [])

    def test_a_step_that_the_share_would_make_late_ignores_it(self) -> None:
        Series.objects.create(  # the evenings of the 9th and 10th are gone
            title="Away", kind=Series.Kind.SINGLE, priority=90, start=at(12, 9, 17), duration_minutes=48 * 60
        )
        chain = exams(4, deadline=at(12, 11))

        result = run()

        self.assertEqual(local_days(starts(result, chain)), [7, 8, 8, 8])  # one a day would run past Friday
        self.assertEqual(result.late, [])

    def test_a_day_never_takes_more_than_its_share_even_with_room(self) -> None:
        chain = exams(6, deadline=at(12, 10))  # six steps over three days: two a day, although 4 evenings fit

        self.assertEqual(per_day(starts(run(), chain)), {7: 2, 8: 2, 9: 2})

    def test_a_day_without_room_pushes_the_rest_on(self) -> None:
        Series.objects.create(
            title="Away", kind=Series.Kind.SINGLE, priority=90, start=at(12, 7, 17), duration_minutes=300
        )
        chain = exams()

        self.assertEqual(local_days(starts(run(), chain)), [8, 9, 10, 11, 12])

    def test_what_is_left_is_spread_over_the_remaining_days(self) -> None:
        chain = exams(6)
        for number in (1, 2):  # two steps are done today
            step = Step.objects.get(series=chain, position=number)
            begin = at(12, 7, 8 + number)
            Step.objects.filter(pk=step.pk).update(done_at=begin, start=begin, end=begin + timedelta(hours=1))
            StepPart.objects.create(step=step, index=0, start=begin, end=begin + timedelta(hours=1), done_at=begin)

        moments = starts(run(), chain)[2:]  # the four steps still to do

        self.assertEqual(local_days(moments), [8, 9, 10, 11])  # today already had its share

    def test_only_the_days_the_chain_may_use_count(self) -> None:
        chain = exams(deadline=at(12, 17), allowed_weekdays="02")  # Mondays and Wednesdays: 7, 9, 14, 16

        self.assertEqual(local_days(starts(run(), chain)), [7, 7, 9, 14, 16])  # five steps, four days: 2, 1, 1, 1

    def test_a_deadline_that_is_too_close_packs_the_steps(self) -> None:
        chain = exams(deadline=at(12, 7, 1))

        self.assertEqual(local_days(starts(run(), chain)), [7, 7, 7, 7, 8])

    def test_a_single_step_is_placed_as_early_as_possible(self) -> None:
        chain = exams(1)

        self.assertEqual(starts(run(), chain), [at(12, 7, 18)])

    def test_a_split_step_counts_on_the_day_it_starts(self) -> None:
        chain = make_chain(
            0, title="Mock exams", deadline=DEADLINE, spread=True, window_start=time(18), window_end=time(19)
        )
        for position in (1, 2):
            Step.objects.create(
                series=chain, position=position, title=f"Exam {position}", duration_minutes=120, splittable=True
            )

        result = run()

        first, second = (result.placements[s.pk] for s in chain.steps.order_by("position"))
        self.assertEqual([p.start for p in first.parts], [at(12, 7, 18), at(12, 8, 18)])  # starts on the 7th
        self.assertEqual(second.parts[0].start, at(12, 9, 18))  # the 7th has its share; the 8th has no room left

    def test_a_step_that_may_be_split_does_not_start_on_a_day_that_has_its_share(self) -> None:
        chain = exams(0, deadline=at(12, 17))
        for position in (1, 2):
            Step.objects.create(
                series=chain, position=position, title=f"Exam {position}", duration_minutes=60, splittable=True
            )

        self.assertEqual(local_days(starts(run(), chain)), [7, 8])  # a day takes one of the two, ten days to go

    def test_it_waits_for_the_chain_it_depends_on(self) -> None:
        first = make_chain(0, title="Theory", priority=5, window_start=time(18), window_end=time(22))
        Step.objects.create(series=first, position=1, title="Read", duration_minutes=60)
        chain = exams(priority=1)
        chain.depends_on.add(first)

        moments = starts(
            plan(
                list(Series.objects.all()),
                list(Step.objects.all()),
                [],
                NOW,
                dependencies=[(chain.pk, first.pk)],
            ),
            chain,
        )

        self.assertGreaterEqual(moments[0], at(12, 7, 19))  # not before Theory ends, at 19:00 on Monday

    def test_a_chain_without_the_flag_or_a_deadline_is_left_alone(self) -> None:
        chain = exams(deadline=None)

        self.assertEqual(local_days(starts(run(), chain)), [7, 7, 7, 7, 8])


class SpreadFormTests(TestCase):
    def data(self, **extra: Any) -> dict[str, Any]:
        return {
            "title": "Mock exams",
            "kind": "chain",
            "priority": "3",
            "color": "#336699",
            "min_gap_minutes": "0",
            "weekdays": ["0", "1"],
            "deadline_0": "2026-12-20",
            **extra,
        }

    def test_spreading_needs_a_deadline(self) -> None:
        form = SeriesForm(self.data(spread="on", deadline_0=""))

        self.assertFalse(form.is_valid())
        self.assertIn("needs a chain with a deadline", str(form.errors))

    def test_the_flag_is_saved_for_a_chain(self) -> None:
        form = SeriesForm(self.data(spread="on"))

        self.assertTrue(form.is_valid(), form.errors)
        self.assertTrue(form.save().spread)

    def test_the_flag_is_cleared_for_other_kinds(self) -> None:
        form = SeriesForm(
            {
                "title": "Dentist",
                "kind": "single",
                "priority": "1",
                "color": "#336699",
                "start_0": "2026-12-08",
                "start_1": "10:00",
                "duration_minutes": "30",
                "min_gap_minutes": "0",
                "spread": "on",
            }
        )

        self.assertTrue(form.is_valid(), form.errors)
        self.assertFalse(form.save().spread)

    def test_the_model_refuses_it_too(self) -> None:
        with self.assertRaises(ValidationError):
            Series(title="x", kind=Series.Kind.CHAIN, spread=True).full_clean()

    def test_the_series_page_says_so(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_user("u", password="p"))
        chain = exams()

        page = self.client.get(reverse("planner:series_detail", args=[chain.pk]))

        self.assertContains(page, "spread evenly")
