import re
from datetime import timedelta
from uuid import uuid4

from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import Locator, expect

from training.models import CheckIn, Meal, SessionSet
from training.tests.factories import make_exercise, train
from webapp.harness import BrowserTestCase, browser_test

OVERFLOW = "document.documentElement.scrollWidth - window.innerWidth"
WIDTHS = (320, 768, 1280)


@browser_test
class TestStats(BrowserTestCase):
    def test_a_chart_says_what_is_pointed_at_and_fits_a_phone(self) -> None:
        squat, now = make_exercise("Back squat"), timezone.localtime()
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
        self.page.locator("summary", has_text="numbers by week").click()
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

    def eat(self, days_ago: int, **numbers: int | None) -> None:
        when = timezone.localtime() - timedelta(days=days_ago)  # on the calendar, also over a change of the clock
        Meal.objects.create(user=self.user, event=uuid4(), note="meal", eaten=when, source=Meal.Source.HAND, **numbers)

    def assert_numbers_have_room(self, chart: Locator) -> None:
        """No number over a bar touches the next one or leaves the plot."""
        touching = chart.evaluate(
            """chart => {
                const plot = chart.querySelector('.stats-plot').getBoundingClientRect();
                const boxes = [...chart.querySelectorAll('.stats-number')].map(one => one.getBoundingClientRect());
                return boxes.filter((box, n) => box.left < plot.left - 1 || box.right > plot.right + 1
                    || (n && box.left < boxes[n - 1].right)).length;
            }"""
        )
        self.assertEqual(touching, 0)
        self.assert_months_apart(chart)

    def assert_months_apart(self, chart: Locator) -> None:
        overlapping = chart.evaluate(
            """chart => {
                const row = chart.querySelector('.stats-months').getBoundingClientRect();
                const names = [...chart.querySelectorAll('.stats-months span')].map(one => one.getBoundingClientRect());
                return names.filter((box, n) => box.right > row.right + 1 || (n && box.left <= names[n - 1].right)).length;
            }"""
        )
        self.assertEqual(overlapping, 0)

    def test_bars_are_ink_with_their_numbers_and_say_the_week_in_words(self) -> None:
        train(None, timezone.now(), {make_exercise("Back squat"): [(8, "120"), (8, "120")]}, user=self.user)
        for period in ("", "?weeks=52"):
            for width in WIDTHS:
                with self.subTest(period=period, width=width):
                    self.page.set_viewport_size({"width": width, "height": 800})
                    self.page.goto(self.url(reverse("training:stats") + period))
                    self.wait_for_scripts()
                    lifted = self.page.locator(".stats-bars", has_text="Lifted, kg")
                    expect(lifted.locator(".stats-number").last).to_have_text("1,920")
                    expect(lifted.locator(".stats-tick")).to_have_count(0)
                    expect(lifted.locator(".stats-bar").last).to_have_css("background-color", "rgb(26, 26, 24)")
                    expect(lifted.locator(".stats-bar").last).to_have_css("border-radius", "0px")
                    expect(lifted.locator(".stats-note")).to_contain_text("week so far")
                    expect(lifted.locator("li")).to_have_text(
                        [re.compile("week of .*: 0 kg")] * 5 + [re.compile("1,920")]
                    )
                    for chart in self.page.locator(".stats-bars").all():
                        self.assert_numbers_have_room(chart)
                    self.assertLessEqual(self.page.evaluate(OVERFLOW), 0)
        plot, said = lifted.locator(".stats-plot"), lifted.locator(".stats-note [aria-live]")
        plot.focus()
        self.page.keyboard.press("ArrowLeft")
        self.page.keyboard.press("ArrowLeft")
        expect(said).to_contain_text(": 0 kg")
        self.assert_accessible()
        self.assert_no_js_errors()

    def test_a_full_year_of_bars_has_a_few_lines_instead_of_numbers(self) -> None:
        squat, now = make_exercise("Back squat"), timezone.localtime()
        session = train(None, now, {squat: [(8, "100")]}, user=self.user)
        for weeks in range(52):
            self.eat(7 * weeks + 1, kcal=2000 + weeks, protein=100, carbs=200 if weeks % 2 else None)
            if weeks:
                train(None, now - timedelta(weeks=weeks), {squat: [(8, "100")] * 12}, user=self.user)
        self.assertEqual(SessionSet.objects.of(self.user).filter(session_exercise__session=session).count(), 1)
        for width in WIDTHS:
            with self.subTest(width=width):
                self.page.set_viewport_size({"width": width, "height": 800})
                self.page.goto(self.url(reverse("training:stats") + "?weeks=52"))
                self.wait_for_scripts()
                calories = self.page.locator(".stats-bars", has_text="Calories a day")
                expect(calories.locator(".stats-number")).to_have_count(0)
                expect(calories.locator(".stats-tick")).to_have_text(["0", "1,000", "2,000", "3,000"])
                expect(self.page.locator(".stats-bars", has_text="Carbs a day")).to_contain_text("gap is unknown")
                for chart in self.page.locator(".stats-bars").all():
                    self.assert_months_apart(chart)
                before = self.page.evaluate("document.documentElement.scrollHeight")
                calories.locator(".stats-plot").hover(position={"x": 5, "y": 40})
                expect(calories.locator(".stats-note [aria-live]")).not_to_contain_text("week so far")
                self.assertEqual(self.page.evaluate("document.documentElement.scrollHeight"), before)
                self.assertLessEqual(self.page.evaluate(OVERFLOW), 0)
        self.assert_accessible()
        self.assert_no_js_errors()

    def test_sections_are_apart_and_every_jump_lands_on_its_heading(self) -> None:
        squat, now = make_exercise("Back squat"), timezone.localtime()
        for weeks in range(3):
            when = now - timedelta(weeks=weeks)
            train(None, when, {squat: [(8, "100")]}, user=self.user)
            CheckIn.objects.create(user=self.user, day=timezone.localdate(when), weight=80 + weeks)
            self.eat(7 * weeks + 1, kcal=2000, protein=100)
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("training:stats")))

        levels = self.page.locator(".training :is(h1, h2, h3)").evaluate_all("all => all.map(one => +one.tagName[1])")
        self.assertEqual(levels[:2], [1, 2])
        self.assertTrue(all(after - before <= 1 for before, after in zip(levels, levels[1:], strict=False)), levels)
        size = "one => parseFloat(getComputedStyle(one).fontSize)"
        sizes = [
            self.page.locator(selector).first.evaluate(size)
            for selector in (".training-title", ".stats-heading", ".stats-sub", ".stats-chart-title")
        ]
        self.assertEqual(sizes, sorted(sizes, reverse=True))
        self.assertEqual(len(set(sizes)), 4, sizes)

        gaps = self.page.evaluate(
            """() => {
                const gap = (one, two) => two.getBoundingClientRect().top - one.getBoundingClientRect().bottom;
                const sections = [...document.querySelectorAll('.stats-section')];
                const charts = [...document.querySelectorAll('.stats-charts-three > *')];
                return [sections.slice(1).map((one, n) => gap(sections[n], one)), gap(charts[0], charts[1])];
            }"""
        )
        self.assertEqual(len(gaps[0]), 2)
        self.assertGreater(min(gaps[0]), gaps[1])
        for name in ("Training", "Measurements", "Macros"):
            with self.subTest(section=name):
                self.page.locator(".stats-sections a", has_text=name).click()
                expect(self.page.get_by_role("heading", name=name, exact=True)).to_be_in_viewport(ratio=1)
        self.assert_accessible()

        SessionSet.objects.of(self.user).delete()
        self.page.goto(self.url(reverse("training:stats")))
        expect(self.page.locator(".stats-sections a")).to_have_text(["Measurements", "Macros"])
        expect(self.page.locator(".stats-section")).to_have_count(2)

    def test_days_of_food_fit_a_phone_and_open_their_diary(self) -> None:
        for ago in range(50):
            self.eat(ago, kcal=12345, protein=1000, carbs=1000, fat=0 if ago % 2 else None)
            self.eat(ago, kcal=None, protein=None)
        for width in WIDTHS:
            with self.subTest(width=width):
                self.page.set_viewport_size({"width": width, "height": 800})
                self.page.goto(self.url(reverse("training:stats")))
                self.assertLessEqual(self.page.evaluate(OVERFLOW), 0)
        self.page.set_viewport_size({"width": 320, "height": 800})
        rows = self.page.get_by_role("table", name="By day").locator("tbody tr")
        expect(rows).to_have_count(14)
        expect(rows.first).to_contain_text("so far")
        expect(rows.first.locator("td")).to_have_text(
            [re.compile(r"12,345\s+1 of 2 meals")] + [re.compile("1,000")] * 2 + ["–unknown"]
        )
        expect(rows.nth(1).locator("td").last).to_contain_text("0 1 of 2 meals")
        lines = rows.first.locator("td > span:first-child").first.evaluate("one => one.getClientRects().length")
        self.assertEqual(lines, 1)
        older = self.page.locator("details", has=self.page.locator(".stats-days")).first
        older.locator("summary").click()
        expect(older.get_by_role("columnheader", name="protein, g")).to_be_visible()
        self.assertLessEqual(self.page.evaluate(OVERFLOW), 0)
        self.assert_accessible()
        rows.nth(1).get_by_role("link").click()
        expect(self.page.locator("h2.training-box-title")).to_contain_text("12345 kcal")
        self.assert_no_js_errors()
