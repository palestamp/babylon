"""The words of the Plan page and of an event's own page: how it repeats, and what deleting it does."""

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from planner.models import Series
from planner.services.overview import deleting_series, repeats
from planner.services.scheduler import replan

from .helpers import NOW, FrozenClockMixin, at, make_chain, make_work


class RepeatsTests(TestCase):
    def test_a_rule_is_called_as_in_its_form(self) -> None:
        monday = at(12, 7, 9)
        for rule, said in (
            ("FREQ=DAILY", "Daily"),
            ("FREQ=WEEKLY", "Weekly"),
            ("FREQ=WEEKLY;WKST=MO;BYDAY=MO", "Weekly"),  # Google names the day it is on anyway
            ("FREQ=WEEKLY;BYDAY=FR,MO,TU,WE,TH", "Weekdays"),
            ("FREQ=WEEKLY;INTERVAL=2;BYDAY=MO", "Every two weeks"),
            ("FREQ=MONTHLY;INTERVAL=1", "Monthly"),
            ("FREQ=WEEKLY;BYDAY=TU", "Tue"),
            ("FREQ=WEEKLY;BYDAY=MO,WE,FR,SU", "Mon, Wed, Fri, Sun"),
            ("FREQ=WEEKLY;BYDAY=SU,SA,FR,TH,WE,TU,MO", "Daily"),
            ("FREQ=WEEKLY;INTERVAL=3;BYDAY=TU,TH", "Every 3 weeks on Tue, Thu"),
            ("FREQ=DAILY;INTERVAL=10", "Every 10 days"),
            ("FREQ=MONTHLY;BYDAY=1MO", "Monthly on the first Monday"),
            ("FREQ=MONTHLY;INTERVAL=2;BYDAY=-1FR", "Every two months on the last Friday"),
            ("FREQ=YEARLY", "Yearly"),
            ("FREQ=DAILY;COUNT=3", "Custom"),  # the form can't say these
            ("FREQ=MONTHLY;BYDAY=5MO", "Custom"),
            ("FREQ=MONTHLY;BYDAY=MO", "Custom"),
            ("FREQ=DAILY;BYDAY=MO", "Custom"),
        ):
            with self.subTest(rule):
                self.assertEqual(repeats(Series(kind="recurring", start=monday, rrule=rule)), said)
        self.assertEqual(repeats(Series(kind="single", start=monday)), "Never")


class PageTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))

    def test_deleting_says_what_goes_and_names_only_what_there_is(self) -> None:
        empty, needed = make_chain(0), make_chain(1, title="Theory")
        make_chain(1, title="Practice").depends_on.add(needed)

        self.assertEqual(deleting_series(empty, "Trip"), "Delete “Trip”?")
        self.assertEqual(
            deleting_series(needed, "Theory"),
            "Delete “Theory”? All its steps and recorded progress will be deleted. "
            "Projects that depend on it will no longer have to wait.",
        )
        self.assertEqual(
            deleting_series(make_work(), "Work"), "Delete all “Work” events? This includes past and future dates."
        )
        page = self.client.get(reverse("planner:series_edit", args=[needed.pk]))
        self.assertContains(page, "All its steps and recorded progress will be deleted.")

    def test_the_overview_names_the_repeat_and_opens_the_reason_by_touch(self) -> None:
        make_work()
        Series.objects.create(title="Trip", kind="single", start=at(12, 8, 10), duration_minutes=60, priority=1)
        replan(NOW)

        page = self.client.get(reverse("planner:series_list"))

        self.assertContains(page, '<td class="plan-repeat">Weekdays</td>')
        self.assertContains(page, '<td class="plan-repeat">Never</td>')
        self.assertContains(
            page,
            '<summary class="chip-late">Overlap</summary>Tue 8 Dec · 10:00–11:00. Overlaps with “Work”, 10:00–11:00.',
        )
