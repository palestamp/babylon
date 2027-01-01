"""Adding an event, a project or a step from the week."""

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from planner.models import Revision, Series, Step, StepPart
from planner.services.scheduler import replan

from .helpers import NOW, FrozenClockMixin, at, make_chain, make_work

WEEK = "/planner/?start=2026-12-07"


class QuickAddTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))

    def event(self, **fields: str) -> tuple[int, str, list[str]]:
        data = {"what": "event", "title": "Dentist", "date": "2026-12-10", "time": "14:15", "minutes": "45"}
        response = self.client.post(reverse("planner:quick_series"), data | {"next": WEEK} | fields)
        said = [str(message) for message in get_messages(response.wsgi_request)]
        return response.status_code, response.get("Location", response.content.decode()), said

    def test_an_event_is_saved_as_given_and_the_week_stays(self) -> None:
        status, where, said = self.event()

        series = Series.objects.get()
        self.assertEqual((status, where), (302, WEEK))
        self.assertEqual((series.kind, series.start, series.duration_minutes), ("single", at(12, 10, 14, 15), 45))
        self.assertTrue(series.color)
        self.assertIn(f'<a href="/planner/series/{series.pk}/">Dentist</a>', " ".join(said))
        self.assertEqual(Revision.objects.count(), 1)

    def test_an_event_in_another_week_shows_that_week(self) -> None:
        _status, where, _said = self.event(date="2026-12-16")

        self.assertEqual(where, "/planner/?start=2026-12-14")

    def test_an_event_says_what_it_overlaps(self) -> None:
        make_work()

        _status, _where, said = self.event()

        self.assertIn("It overlaps Work there.", said)

    def test_what_is_wrong_is_said_and_nothing_is_saved(self) -> None:
        for wrong in ({"title": ""}, {"date": "someday"}, {"minutes": "soon"}, {"date": "", "time": ""}):
            with self.subTest(wrong):
                status, shown, said = self.event(**wrong)

                self.assertEqual((status, said), (422, []))
                self.assertIn("<p>", shown)
                self.assertFalse(Series.objects.exists())
                self.assertFalse(Revision.objects.exists())

    def test_a_project_gets_the_usual_settings(self) -> None:
        self.client.post(reverse("planner:quick_series"), {"what": "project", "title": "Reading", "next": WEEK})

        series = Series.objects.get()
        self.assertEqual((series.kind, series.title, series.allowed_weekdays), ("chain", "Reading", "0123456"))
        self.assertEqual(Revision.objects.count(), 1)

    def test_a_step_goes_at_the_end_and_is_planned_not_pinned(self) -> None:
        chain = make_chain(1, title="Reading")
        replan(NOW)
        data = {"series": chain.pk, "title": "Ch2", "minutes": "30", "next": WEEK}

        response = self.client.post(reverse("planner:quick_step"), data)

        self.assertEqual(response["Location"], WEEK)
        step = Step.objects.get(title="Ch2")
        self.assertEqual((step.position, step.duration_minutes), (2, 30))
        self.assertFalse(StepPart.objects.get(step=step).pinned)
        self.assertEqual(Revision.objects.count(), 1)

    def test_a_step_without_a_title_is_not_saved(self) -> None:
        chain = make_chain(1)

        response = self.client.post(reverse("planner:quick_step"), {"series": chain.pk, "minutes": "30"})

        self.assertEqual(response.status_code, 422)
        self.assertEqual(Step.objects.count(), 1)

    def test_a_new_series_is_of_the_kind_asked_for(self) -> None:
        for query, kind in (({"kind": "chain"}, "chain"), ({}, "single")):
            with self.subTest(query=query):
                form = self.client.get(reverse("planner:series_new"), query).context["form"]
                self.assertEqual(form["kind"].value(), kind)

    def test_more_options_keeps_what_was_typed(self) -> None:
        query = {"title": "Dentist", "start": "2026-12-10T14:15", "minutes": "45"}

        form = self.client.get(reverse("planner:series_new"), query).context["form"]

        self.assertEqual(form["title"].value(), "Dentist")
        self.assertEqual(timezone.localtime(form["start"].value()), at(12, 10, 14, 15))
        self.assertEqual(form["duration_minutes"].value(), 45)
