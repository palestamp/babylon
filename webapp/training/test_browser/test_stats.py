from datetime import timedelta

from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from training.models import CheckIn
from training.tests.factories import make_exercise, train
from webapp.harness import BrowserTestCase, browser_test


@browser_test
class TestStats(BrowserTestCase):
    def test_a_chart_says_what_is_pointed_at_and_fits_a_phone(self) -> None:
        squat, now = make_exercise("Back squat"), timezone.now()
        for weeks in range(10):
            when = now - timedelta(weeks=weeks)
            train(None, when, {squat: [(8, str(100 - weeks))]}, user=self.user)
            CheckIn.objects.create(user=self.user, day=timezone.localdate(when), weight=80 + weeks)
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("training:stats")))
        overflow = "document.documentElement.scrollWidth - window.innerWidth"
        self.assertLessEqual(self.page.evaluate(overflow), 0)

        chart = self.page.locator(".stats-chart", has_text="Weight, kg")
        said, plot = chart.locator("figcaption .training-row-detail"), chart.locator(".stats-plot")
        expect(said).to_contain_text(": 80 kg")
        plot.hover(position={"x": 1, "y": 40})
        expect(said).to_contain_text(": 89 kg")
        self.page.locator("h1").hover()
        expect(said).to_contain_text(": 80 kg")
        plot.focus()
        self.page.keyboard.press("ArrowLeft")
        self.page.keyboard.press("ArrowLeft")
        expect(said).to_contain_text(": 81 kg")

        expect(self.page.locator(".stats-sections a")).to_have_text(["Training", "Measurements"])
        self.assert_accessible()
        self.page.get_by_text("numbers by week").click()
        self.assertLessEqual(self.page.evaluate(overflow), 0)
        self.page.get_by_role("link", name="year", exact=True).click()
        expect(self.page.locator(".stats-periods a[aria-current]")).to_have_text("year")
        self.assert_no_js_errors()

    def test_charts_side_by_side_are_level(self) -> None:
        train(None, timezone.now(), {make_exercise("Back squat"): [(8, "120")]}, user=self.user)
        self.page.goto(self.url(reverse("training:stats")))
        plots = self.page.locator(".stats-charts-three .stats-plot")
        expect(plots).to_have_count(3)
        for width in (1280, 768):
            with self.subTest(width=width):
                self.page.set_viewport_size({"width": width, "height": 900})
                tops = plots.evaluate_all("plots => plots.map(plot => Math.round(plot.getBoundingClientRect().top))")
                self.assertEqual(len(set(tops)), 1, tops)
