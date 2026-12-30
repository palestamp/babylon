"""The geometry of the stats page's charts."""

from datetime import date, timedelta
from unittest import TestCase

from training.services import charts

WEEKS = [date(2026, 11, 16) + timedelta(weeks=n) for n in range(6)]


class ChartTests(TestCase):
    def test_scales_are_round_and_hold_every_value(self) -> None:
        for low, high in ((0, 3), (0, 1), (0, 2350), (0, 18400), (79.4, 83.1), (80, 80), (0.1, 0.4)):
            with self.subTest(low=low, high=high):
                ticks = charts.scale(low, high)
                self.assertLessEqual(ticks[0], low)
                self.assertGreaterEqual(ticks[-1], high)
                self.assertTrue(2 <= len(ticks) <= 6, ticks)
        self.assertEqual(charts.scale(0, 1, whole=True), [0, 1])

    def test_bars_start_at_zero_and_an_unknown_week_is_not_a_zero(self) -> None:
        chart = charts.bars("k", "K", WEEKS, [0, 1, 2, 4, None, 3], lambda v: f"{v} visits")
        self.assertEqual(chart.ticks[0], ("0.00", "0"))
        self.assertEqual([mark.y for mark in chart.marks][:4], ["0.00", "25.00", "50.00", "100.00"])
        self.assertEqual(chart.marks[0].text, "week of 16 Nov: 0 visits")
        self.assertEqual(chart.marks[4].text, "week of 14 Dec: nothing logged")
        self.assertEqual(chart.latest, "week of 21 Dec: 3 visits")
        self.assertEqual([name for _, name in chart.months], ["Nov", "Dec"])

    def test_a_year_names_every_other_month(self) -> None:
        year = [date(2026, 1, 5) + timedelta(weeks=n) for n in range(52)]
        names = [name for _, name in charts.months(year)]
        self.assertEqual(names, ["Feb", "Apr", "Jun", "Aug", "Oct", "Dec"])

    def test_a_line_places_days_in_the_same_weeks(self) -> None:
        points = [(WEEKS[0], 80.0), (WEEKS[3], 82.0)]
        chart = charts.line("w", "W", WEEKS, points, lambda v: f"{v} kg")
        self.assertAlmostEqual(float(chart.marks[1].x), 50 + 0.5 / 42 * 100, places=1)
        self.assertEqual((chart.marks[0].y, chart.marks[1].y), ("0.00", "100.00"))
        self.assertTrue(chart.path.startswith("M1.19 100.00 L"))

    def test_a_spark_needs_two_days(self) -> None:
        self.assertEqual(charts.spark([(WEEKS[0], 1.0)]), "")
        self.assertEqual(charts.spark([(WEEKS[0], 5.0), (WEEKS[1], 5.0)]), "M0.00 50.00 L100.00 50.00")

    def test_the_week_that_is_not_over_says_how_far_it_got(self) -> None:
        last = WEEKS[-1]
        for so_far, said in (
            (last + timedelta(days=2), "week so far, 21–23 Dec: 1 visits"),
            (last, "week so far, 21 Dec: 1 visits"),
            (last - timedelta(days=1), "week so far: 1 visits"),
        ):
            with self.subTest(so_far=so_far):
                chart = charts.bars("k", "K", WEEKS, [1] * 6, lambda v: f"{v} visits", so_far=so_far)
                self.assertEqual(chart.latest, said)
                self.assertEqual([mark.current for mark in chart.marks], [False] * 5 + [True])
        self.assertEqual(charts.stretch(WEEKS[-1] + timedelta(days=7), date(2027, 1, 2)), "28 Dec–2 Jan")

    def test_logged_food_without_a_whole_day_is_not_nothing(self) -> None:
        chart = charts.bars("k", "K", WEEKS, [None] * 6, str, incomplete={WEEKS[0]})
        self.assertEqual(chart.marks[0].text, "week of 16 Nov: no complete day")
        self.assertEqual(chart.marks[1].text, "week of 23 Nov: nothing logged")
