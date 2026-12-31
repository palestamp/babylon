"""The noise map over a week, which says where its events have their grain."""

from io import BytesIO

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from planner.models import Series
from planner.services import config
from planner.services.clouds import clouds

from .helpers import at


class CloudsTests(TestCase):
    def setUp(self) -> None:
        self.client.force_login(get_user_model().objects.create_superuser("admin"))

    def test_a_week_keeps_its_map_and_shares_it_with_no_other(self) -> None:
        first = clouds(2026, 53)
        clouds.cache_clear()

        self.assertEqual(clouds(2026, 53), first)
        self.assertEqual(len({first, clouds(2027, 1), clouds(2026, 52), clouds(2025, 1)}), 4)

    def test_it_is_partly_clear_and_partly_dense(self) -> None:
        opacity = Image.open(BytesIO(clouds(2027, 1))).getchannel("A").histogram()

        self.assertGreater(opacity[0], sum(opacity) * 0.3)
        self.assertGreater(sum(opacity[128:]), sum(opacity) * 0.1)

    def test_it_is_served_as_an_image_the_browser_keeps(self) -> None:
        response = self.client.get(reverse("planner:clouds", args=[2027, 1]))

        self.assertEqual(response.headers["Content-Type"], "image/webp")
        self.assertIn("max-age", response.headers["Cache-Control"])
        self.assertEqual(self.client.get(reverse("planner:clouds", args=[2027, 54])).status_code, 404)

    def test_the_week_page_asks_for_the_map_of_its_iso_week(self) -> None:
        for start, day, week in (
            ("2026-12-28", at(12, 29, 9), (2026, 53)),
            ("2027-01-04", at(1, 5, 9, year=2027), (2027, 1)),
        ):
            Series.objects.create(title="Choir", kind=Series.Kind.SINGLE, start=day, duration_minutes=60)
            with self.subTest(start):
                page = self.client.get(reverse("planner:week"), {"start": start})
                self.assertContains(page, f"--clouds: url({reverse('planner:clouds', args=week)})")

    def test_the_grain_can_be_turned_off(self) -> None:
        Series.objects.create(title="Choir", kind=Series.Kind.SINGLE, start=at(12, 29, 9), duration_minutes=60)
        shown = self.client.get(reverse("planner:week"), {"start": "2026-12-28"})
        config.save({config.EVENT_GRAIN: 0})
        plain = self.client.get(reverse("planner:week"), {"start": "2026-12-28"})

        self.assertContains(shown, " grain")
        self.assertContains(plain, "Choir")
        self.assertNotContains(plain, " grain")
        self.assertNotContains(plain, "--clouds")
