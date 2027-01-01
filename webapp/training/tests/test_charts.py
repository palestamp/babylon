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
        self.assertEqual(chart.ticks, [])
        self.assertEqual([mark.number for mark in chart.marks], ["0", "1", "2", "4", "–", "3"])
        self.assertEqual([mark.zero for mark in chart.marks], [True, *[False] * 5])
        self.assertEqual(chart.key_to_gaps, "")
        self.assertEqual([mark.y for mark in chart.marks][:4], ["0.00", "25.00", "50.00", "100.00"])
        self.assertEqual(chart.marks[0].text, "week of 16 Nov: 0 visits")
        self.assertEqual(chart.marks[4].text, "week of 14 Dec: nothing logged")
        self.assertEqual(chart.latest, "week of 21 Dec: 3 visits")
        self.assertEqual([name for _, name in chart.months], ["Nov", "Dec"])

    def year(self, values: dict[int, float | None], other: float | None = 0) -> charts.Bars:
        weeks = [date(2026, 1, 5) + timedelta(weeks=n) for n in range(52)]
        return charts.bars("k", "K", weeks, [values.get(n, other) for n in range(52)], str)

    def test_one_week_of_a_year_has_its_number_and_the_rest_are_explained(self) -> None:
        for other, key in ((0, "A thin line is a zero."), (None, "A gap is unknown.")):
            with self.subTest(other=other):
                chart = self.year({51: 12400}, other)
                self.assertEqual([mark.number for mark in chart.marks if mark.number], ["12,400"])
                self.assertEqual((chart.ticks, chart.marks[-1].y, chart.key_to_gaps), ([], "100.00", key))

    def test_a_full_year_has_a_few_lines_and_no_numbers(self) -> None:
        chart = self.year({n: 2000 + n for n in range(50)} | {50: None})
        self.assertEqual({mark.number for mark in chart.marks}, {""})
        self.assertEqual([label for _, label in chart.ticks], ["0", "1,000", "2,000", "3,000"])
        self.assertEqual(chart.key_to_gaps, "A thin line is a zero; a gap is unknown.")

    def test_nothing_but_zeros_or_unknown_needs_no_scale(self) -> None:
        for value, number in ((0, "0"), (None, "–")):
            chart = charts.bars("k", "K", WEEKS, [value] * 6, str)
            self.assertEqual([mark.number for mark in chart.marks], [number] * 6)
            self.assertEqual(self.year({}, value).ticks, [])

    def test_numbers_at_the_ends_are_moved_inside_before_they_are_compared(self) -> None:
        self.assertTrue(charts.fits(["12", *["0"] * 11, "12"]))
        self.assertTrue(charts.fits(["12,400", "", "", "", "", ""]))
        self.assertFalse(charts.fits([*[""] * 50, "9", "12,400"]))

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
