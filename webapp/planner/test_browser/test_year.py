"""The year page: a section per month, its weeks in five slots."""

from datetime import datetime, time, timedelta
from unittest.mock import patch

from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from planner.models import Series, Step
from planner.tests.helpers import hours_label
from webapp.harness import BrowserTestCase, browser_test


@browser_test
class TestYear(BrowserTestCase):
    def event(self, start: datetime, minutes: int) -> Series:
        return Series.objects.create(
            title="Paris holiday",
            kind=Series.Kind.SINGLE,
            show_on_year=True,
            start=start,
            duration_minutes=minutes,
        )

    def in_december(self) -> None:
        """It is December 2026: what is over by now would not be on the page."""
        clock = patch("django.utils.timezone.now", return_value=timezone.make_aware(datetime(2026, 12, 15, 12)))
        clock.start()
        self.addCleanup(clock.stop)

    def test_weeks_and_guides_line_up_in_every_month_and_fit_a_phone(self) -> None:
        self.in_december()
        self.event(timezone.make_aware(datetime(2027, 3, 10, 12)), 120)
        self.page.goto(self.url(reverse("planner:year") + "?month=2026-12"))
        expect(self.page.locator("#year-head h2")).to_have_text("Dec 2026 – Mar 2027")
        expect(self.page.locator(".track-sheet")).to_have_count(4)

        for width in (1424, 965, 320):
            with self.subTest(width=width):
                self.page.set_viewport_size({"width": width, "height": 810})
                self.assertEqual(self.page.evaluate("document.documentElement.scrollWidth"), width)
                months = self.page.locator(".track-sheet").evaluate_all(
                    """sheets => sheets.map(sheet => ['.track-week', '.track-guides > span'].map(
                        selector => Array.from(sheet.querySelectorAll(selector), el => {
                            const {x, width} = el.getBoundingClientRect();
                            return [x, width];
                        })
                    ))"""
                )
                december = months[0][0]
                self.assertEqual([len(weeks) for weeks, _ in months], [5, 4, 4, 4])
                for weeks, guides in months:
                    self.assertEqual(len(weeks), len(guides))
                    for index, (left, size) in [*enumerate(weeks), *enumerate(guides)]:
                        self.assertAlmostEqual(left, december[index][0], delta=0.1)
                        self.assertAlmostEqual(size, december[0][1], delta=0.1)

        self.page.locator("#year-next").click()
        expect(self.page.locator("#year-head h2")).to_have_text("Dec 2027 – Nov 2028")
        expect(self.page.locator(".track-sheet")).to_have_count(0)
        expect(self.page.locator(".year-empty")).to_be_visible()
        self.assert_no_js_errors()

    def test_pointing_at_a_week_or_a_series_lights_it_up(self) -> None:
        self.in_december()
        self.event(timezone.make_aware(datetime(2027, 1, 28, 12)), 10 * 24 * 60)  # into February
        self.page.goto(self.url(reverse("planner:year") + "?month=2027-01"))
        lines = self.page.locator(".year-track")
        expect(lines).to_have_count(2)
        column = self.page.locator(".month-column").first
        clear = "rgba(0, 0, 0, 0)"
        expect(column).to_have_css("background-color", clear)

        column.locator(".track-week").focus()
        expect(column).not_to_have_css("background-color", clear)
        sheet = self.page.locator(".track-sheet").first.bounding_box()
        shaded = column.bounding_box()
        assert sheet and shaded
        self.assertAlmostEqual(shaded["height"], sheet["height"], delta=2)  # down behind the lines

        lines.first.locator(".track-title").hover()
        for line in lines.all():
            expect(line).to_have_css("text-decoration-line", "underline")

    def test_a_tick_opens_its_step(self) -> None:
        thesis = Series.objects.create(title="Thesis", kind=Series.Kind.CHAIN, label=hours_label(time(19), time(20)))
        steps = [
            Step.objects.create(series=thesis, position=n, title=title, duration_minutes=60)
            for n, title in enumerate(("Read", "Write", "Check"), 1)
        ]
        self.page.goto(self.url(reverse("planner:year")))
        ticks = self.page.locator(".year-mark")
        expect(ticks).to_have_count(3)  # an evening each
        self.assert_accessible()
        self.page.set_viewport_size({"width": 700, "height": 800})  # so close that the room around them overlaps

        ticks.nth(1).click()

        expect(self.page.locator(".series-title h2")).to_have_text("Thesis")
        write = self.page.locator(f"#step-{steps[1].pk}")
        expect(write.locator(".step-detail")).to_be_visible()
        expect(self.page.locator(f"#step-{steps[0].pk} .step-detail")).to_be_hidden()
        self.assert_no_js_errors()

    def test_a_week_and_a_series_open_from_it(self) -> None:
        event = self.event(timezone.localtime().replace(hour=12) + timedelta(days=14), 120)
        month = (timezone.localdate() - timedelta(days=14)).strftime("%Y-%m")
        self.page.goto(self.url(reverse("planner:year") + f"?month={month}"))
        expect(self.page.locator(".year-event .year-mark")).to_have_count(1)
        expect(self.page.locator(".year-now")).to_have_count(1)
        expect(self.page.locator(".track-week[aria-current]")).to_have_count(1)
        self.assert_accessible()

        self.page.locator(".track-week").first.click()
        expect(self.page.locator(".week")).to_be_visible()
        self.page.go_back()
        self.page.locator(".track-title").click()
        expect(self.page.locator(".series-title h2")).to_have_text(event.title)
        self.assert_no_js_errors()
