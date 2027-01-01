"""The small week beside a schedule's form."""

from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.urls import reverse

from planner.models import Label, LabelTimeSkip
from planner.services.label_week import LabelWeek, label_week
from planner.services.scheduler import current

from .helpers import NOW, at
from .test_labels import LabelCase, give, make_label

EVENINGS = [(day, 21 * 60 + 30, 24 * 60) for day in range(7)]


class LabelWeekTests(LabelCase):
    def week(self, label: Label) -> LabelWeek:
        return label_week(current(NOW)[1].label_times, NOW, label.pk)

    def test_hours_lie_on_their_days_and_run_into_the_next(self) -> None:
        evenings, sleep = make_label("Evenings"), make_label("Sleep")
        give(evenings, at(12, 1, 21, 30), 150, "FREQ=DAILY")
        give(sleep, at(12, 1, 23), 9 * 60, "FREQ=DAILY")

        week = self.week(evenings)

        self.assertEqual(week.title, "This week")
        self.assertEqual(week.hours[evenings.pk], EVENINGS)
        self.assertEqual(
            sorted(week.hours[sleep.pk]),
            [stretch for day in range(7) for stretch in ((day, 0, 8 * 60), (day, 23 * 60, 24 * 60))],
        )

    def test_a_skipped_day_is_empty(self) -> None:
        evenings = make_label("Evenings")
        given = give(evenings, at(12, 1, 21, 30), 150, "FREQ=DAILY")
        LabelTimeSkip.objects.create(time=given, original_start=at(12, 9, 21, 30))

        self.assertEqual(self.week(evenings).hours[evenings.pk], [each for each in EVENINGS if each[0] != 2])

    def test_hours_that_begin_later_show_their_first_week(self) -> None:
        trip, work = make_label("Trip"), make_label("Work")
        give(trip, at(12, 23, 10), 120, "")
        give(work, at(12, 7, 9), 480, "FREQ=WEEKLY;BYDAY=MO")

        week = self.week(trip)

        self.assertEqual(week.title, "Week of 21 December")
        self.assertEqual(week.hours, {trip.pk: [(2, 600, 720)], work.pk: [(0, 540, 1020)]})
        self.assertEqual(self.week(work).title, "This week")

    def test_hours_that_are_over_leave_this_week_empty(self) -> None:
        past = make_label("Past")
        give(past, at(12, 7, 9) - timedelta(days=14), 60, "")

        self.assertEqual(self.week(past), LabelWeek("This week"))

    def test_the_page_knows_its_own_hours_from_the_others(self) -> None:
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
        evenings, work = make_label("Evenings"), make_label("Work")
        give(evenings, at(12, 1, 21, 30), 150, "FREQ=DAILY")
        give(work, at(12, 7, 9), 480, "FREQ=WEEKLY;BYDAY=MO")
        works = [(0, 540, 1020)]

        with patch("django.utils.timezone.now", return_value=NOW):
            edit = self.client.get(reverse("planner:label_edit", args=[evenings.pk]))
            new = self.client.get(reverse("planner:label_new"))

        self.assertEqual(edit.context["map"], {"title": "This week", "own": EVENINGS, "others": {work.pk: works}})
        self.assertEqual(
            new.context["map"], {"title": "This week", "own": None, "others": {evenings.pk: EVENINGS, work.pk: works}}
        )
