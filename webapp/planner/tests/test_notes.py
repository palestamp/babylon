from datetime import time
from typing import Any

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from planner.models import Series
from planner.services.scheduler import replan

from .helpers import NOW, FrozenClockMixin, at, make_chain
from .test_history import add_step, run


def evenings(title: str, **fields: Any) -> Series:
    """An hour a day at 18:00."""
    return make_chain(0, title=title, opens=time(18), closes=time(19), **fields)


class CapacityNoteTests(TestCase):
    def test_a_chain_that_needs_more_than_the_free_time_says_how_short_it_is(self) -> None:
        chain = evenings("Exams", deadline=at(12, 9))  # Mon 18-19 and Tue 18-19 before Wednesday
        for _ in range(3):
            add_step(chain)

        result = run(at(12, 7, 8))

        self.assertEqual(
            result.notes[chain.pk],
            ["This project requires 3 h of work before its deadline, but only 2 h is available."],
        )

    def test_enough_total_time_but_fragmented_is_said_differently(self) -> None:
        chain = evenings("Exams", deadline=at(12, 9))
        add_step(chain)
        add_step(chain, not_before=at(12, 8, 19))  # too late for Tuesday's hour: only Wednesday is left

        result = run(at(12, 7, 8))

        self.assertEqual(
            result.notes[chain.pk],
            [
                "This project requires 2 h of work and has 2 h available before its deadline, but the order of its "
                "steps, rest and limits prevent it from finishing on time."
            ],
        )

    def test_a_chain_that_is_on_time_has_no_notes(self) -> None:
        chain = evenings("Exams", deadline=at(12, 17))
        add_step(chain)

        self.assertEqual(run(at(12, 7, 8)).notes, {})

    def test_the_free_time_counts_what_higher_priority_takes(self) -> None:
        Series.objects.create(
            title="Away", kind=Series.Kind.SINGLE, priority=90, start=at(12, 7, 18), duration_minutes=60
        )
        chain = evenings("Exams", deadline=at(12, 9))
        add_step(chain)
        add_step(chain)

        result = run(at(12, 7, 8))

        self.assertIn("but only 1 h is available.", result.notes[chain.pk][0])


class CompetitionNoteTests(TestCase):
    def test_the_chain_that_has_to_give_way_is_the_late_one(self) -> None:
        first = evenings("Thesis", priority=10)
        add_step(first, deadline=at(12, 7, 19))
        second = evenings("Application", priority=5)
        add_step(second, deadline=at(12, 7, 19))  # both are due Monday evening: only one can be

        result = run(at(12, 7, 8))

        self.assertEqual([s.series_id for s in result.late], [second.pk])
        self.assertEqual(result.notes[second.pk], ["“Step 1” is due on Monday at 19:00."])

    def test_a_plan_without_late_work_has_no_notes(self) -> None:
        busy = evenings("Thesis", priority=10)
        add_step(busy)
        add_step(busy)
        urgent = evenings("Application", priority=1)
        add_step(urgent, deadline=at(12, 8, 19))

        self.assertEqual(run(at(12, 7, 8)).notes, {})


class NotePageTests(FrozenClockMixin, TestCase):
    def test_the_series_list_shows_the_notes_and_the_series_page_only_the_gap(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
        chain = evenings("Exams", deadline=at(12, 9))
        for _ in range(3):
            add_step(chain)
        replan(NOW)

        overview = self.client.get(reverse("planner:series_list"))
        detail = self.client.get(reverse("planner:series_detail", args=[chain.pk]))

        self.assertContains(overview, "but only 2 h is available.")
        self.assertNotContains(detail, "is available")
        self.assertContains(detail, "1 day late")
