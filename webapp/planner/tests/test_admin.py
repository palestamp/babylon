from datetime import datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from planner.models import Series, Step
from planner.services.scheduler import replan

from .helpers import AMS, make_chain, make_work


def formset(prefix: str, forms: int = 0) -> dict[str, str]:
    return {
        f"{prefix}-TOTAL_FORMS": str(forms),
        f"{prefix}-INITIAL_FORMS": "0",
        f"{prefix}-MIN_NUM_FORMS": "0",
        f"{prefix}-MAX_NUM_FORMS": "1000",
    }


class AdminReplanTests(TestCase):
    """Changes made in the admin re-place the chains straight away."""

    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_superuser("admin", "a@example.com", "p"))

    def test_saving_a_series_replans(self) -> None:
        chain = make_chain(1)

        response = self.client.post(
            reverse("admin:planner_series_add"),
            {
                "title": "Concert",
                "kind": "single",
                "priority": "90",
                "color": "#6c757d",
                "start_0": "2099-01-01",
                "start_1": "18:00:00",
                "duration_minutes": "120",
                "min_gap_minutes": "0",
                "allowed_weekdays": "0123456",
                **formset("steps"),
                **formset("skips"),
            },
        )

        self.assertEqual(response.status_code, 302, getattr(response, "context", None))
        self.assertTrue(Series.objects.filter(title="Concert").exists())
        step = chain.steps.get()
        self.assertIsNotNone(step.start)  # placed by the save, not by a later request

    def test_adding_steps_in_the_series_page_places_them(self) -> None:
        chain = make_chain(0)
        data = {
            "title": chain.title,
            "kind": "chain",
            "priority": "10",
            "color": "#6c757d",
            "min_gap_minutes": "0",
            "allowed_weekdays": "0123456",
            "window_start": "18:00:00",
            "window_end": "22:00:00",
            **formset("steps", 1),
            "steps-0-position": "1",
            "steps-0-title": "First",
            "steps-0-description": "",
            "steps-0-duration_minutes": "60",
            "steps-0-min_part_minutes": "30",
            **formset("skips"),
        }

        response = self.client.post(reverse("admin:planner_series_change", args=[chain.pk]), data)

        self.assertEqual(response.status_code, 302, getattr(response, "context", None))
        self.assertIsNotNone(Step.objects.get(title="First").start)

    def test_deleting_a_series_frees_its_time(self) -> None:
        tomorrow = timezone.localdate() + timedelta(days=1)
        evening = datetime.combine(tomorrow, time(18), tzinfo=AMS)
        blocker = Series.objects.create(
            title="Blocker", kind=Series.Kind.SINGLE, priority=90, start=evening, duration_minutes=240
        )
        chain = make_chain(1, not_before=datetime.combine(tomorrow, time.min, tzinfo=AMS))
        replan()
        self.assertEqual(chain.steps.get().start, evening + timedelta(days=1))  # tomorrow evening is taken

        self.client.post(reverse("admin:planner_series_delete", args=[blocker.pk]), {"post": "yes"})

        self.assertFalse(Series.objects.filter(pk=blocker.pk).exists())
        self.assertEqual(chain.steps.get().start, evening)

    def test_bulk_delete_replans(self) -> None:
        work = make_work()
        chain = make_chain(1)
        self.client.post(
            reverse("admin:planner_series_changelist"),
            {"action": "delete_selected", "_selected_action": [work.pk], "post": "yes"},
        )

        self.assertFalse(Series.objects.filter(pk=work.pk).exists())
        self.assertIsNotNone(chain.steps.get().start)
