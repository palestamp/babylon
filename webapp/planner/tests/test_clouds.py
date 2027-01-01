"""The noise map over a week, which says where its events have their grain."""

from io import BytesIO

import numpy as np
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from planner.models import Series
from planner.services import config
from planner.services.clouds import DEPTHS, SIZES, clouds

from .helpers import FrozenClockMixin, at


class CloudsTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.force_login(get_user_model().objects.create_superuser("admin"))

    def test_a_week_keeps_its_map_and_shares_it_with_no_other(self) -> None:
        first = clouds(2026, 53, 4, 4)
        clouds.cache_clear()

        self.assertEqual(clouds(2026, 53, 4, 4), first)
        self.assertEqual(len({first, clouds(2027, 1, 4, 4), clouds(2026, 52, 4, 4), clouds(2025, 1, 4, 4)}), 4)

    def test_it_is_partly_clear_and_partly_dense(self) -> None:
        opacity = Image.open(BytesIO(clouds(2027, 1, 4, 4))).getchannel("A").histogram()

        self.assertGreater(opacity[0], sum(opacity) * 0.3)
        self.assertGreater(sum(opacity[128:]), sum(opacity) * 0.1)

    def test_larger_clouds_change_more_slowly_and_deeper_ones_go_further(self) -> None:
        def opacity(size: int, depth: int) -> np.ndarray:
            return np.asarray(Image.open(BytesIO(clouds(2027, 1, size, depth))).getchannel("A"), float)

        slopes = [np.abs(np.diff(opacity(size, 4))).mean() for size in range(1, SIZES + 1)]
        ranges = [opacity(4, depth).std() for depth in range(1, len(DEPTHS) + 1)]

        self.assertEqual(slopes, sorted(slopes, reverse=True))
        self.assertEqual(ranges, sorted(ranges))

    def test_a_cloud_grows_denser_all_the_way_to_its_peak(self) -> None:
        for depth in range(1, len(DEPTHS) + 1):
            with self.subTest(depth):
                opacity = Image.open(BytesIO(clouds(2027, 1, 4, depth))).getchannel("A").histogram()
                peak = max(value for value, count in enumerate(opacity) if count)
                self.assertLess(sum(opacity[round(peak * 0.9) :]), sum(opacity) * 0.1)  # no plateau

    def test_the_week_has_the_size_and_depth_you_picked(self) -> None:
        Series.objects.create(title="Choir", kind=Series.Kind.SINGLE, start=at(12, 29, 9), duration_minutes=60)
        config.save({"event_size": 6, "event_depth": 2})

        page = self.client.get(reverse("planner:week"), {"start": "2026-12-28"})

        self.assertContains(page, reverse("planner:clouds", args=[2026, 53, 6, 2]))

    def test_it_is_served_as_an_image_the_browser_keeps(self) -> None:
        response = self.client.get(reverse("planner:clouds", args=[2027, 1, 4, 4]))

        self.assertEqual(response.headers["Content-Type"], "image/webp")
        self.assertIn("max-age", response.headers["Cache-Control"])
        for unknown in ([2027, 54, 4, 4], [2027, 1, 0, 4], [2027, 1, 7, 4], [2027, 1, 4, 0], [2027, 1, 4, 8]):
            with self.subTest(unknown):
                self.assertEqual(self.client.get(reverse("planner:clouds", args=unknown)).status_code, 404)

    def test_the_week_page_asks_for_the_map_of_its_iso_week(self) -> None:
        for start, day, week in (
            ("2026-12-28", at(12, 29, 9), (2026, 53)),
            ("2027-01-04", at(1, 5, 9, year=2027), (2027, 1)),
        ):
            Series.objects.create(title="Choir", kind=Series.Kind.SINGLE, start=day, duration_minutes=60)
            with self.subTest(start):
                page = self.client.get(reverse("planner:week"), {"start": start})
                self.assertContains(page, f"--clouds: url({reverse('planner:clouds', args=[*week, 4, 4])})")

    def test_a_look_without_clouds_does_not_ask_for_the_map(self) -> None:
        Series.objects.create(title="Choir", kind=Series.Kind.SINGLE, start=at(12, 29, 9), duration_minutes=60)
        looks: list[dict[str, int | None]] = [{"event_pattern": 0}, {"event_pattern": None, "event_shape": 1}]
        for look in looks:
            config.save(look)
            with self.subTest(look):
                page = self.client.get(reverse("planner:week"), {"start": "2026-12-28"})
                self.assertContains(page, "Choir")
                self.assertNotContains(page, "--clouds")
