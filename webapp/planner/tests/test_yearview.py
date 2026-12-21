from datetime import date, datetime, time
from typing import Any

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from planner.models import Series, Step
from planner.services.scheduler import Occurrence, replan
from planner.services.yearview import Year, add_months, build_year

from .helpers import AMS, NOW, FrozenClockMixin, at, make_chain, make_work

DECEMBER = date(2026, 12, 1)
BEGIN = datetime(2026, 6, 1, tzinfo=AMS)  # six months before December...
STOP = datetime(2027, 6, 1, tzinfo=AMS)  # ...and six from it on


def percent(moment: datetime) -> float:
    return (moment - BEGIN).total_seconds() / (STOP - BEGIN).total_seconds() * 100


def chain(pk: int = 1, title: str = "Ethics", **fields: Any) -> Series:
    return Series(title=title, kind=Series.Kind.CHAIN, pk=pk, color="#336699", **fields)


def part(series: Series, start: datetime, hours: int = 1, position: int = 1, **fields: Any) -> Occurrence:
    step = Step(series=series, position=position, title=f"Step {position}")
    return Occurrence(series, start, start.replace(hour=start.hour + hours), step=step, **fields)


def year_of(*occurrences: Occurrence, now: datetime = NOW, finished: set[int] | None = None) -> Year:
    return build_year(occurrences, DECEMBER, now, AMS, finished or set())


class MonthTests(TestCase):
    def test_add_months_crosses_years_both_ways(self) -> None:
        self.assertEqual(add_months(date(2026, 12, 1), 1), date(2027, 1, 1))
        self.assertEqual(add_months(date(2026, 3, 15), -6), date(2025, 9, 1))
        self.assertEqual(add_months(date(2026, 6, 1), 0), date(2026, 6, 1))


class LayoutTests(TestCase):
    def test_the_window_is_six_months_back_and_six_ahead(self) -> None:
        year = year_of()

        self.assertEqual((year.first, year.end, year.last), (date(2026, 6, 1), date(2027, 6, 1), date(2027, 5, 31)))
        self.assertEqual([m.first.month for m in year.months], [6, 7, 8, 9, 10, 11, 12, 1, 2, 3, 4, 5])
        self.assertAlmostEqual(year.months[0].left, 0)
        self.assertAlmostEqual(sum(m.width for m in year.months), 100)
        self.assertGreater(year.months[1].width, year.months[8].width)  # July has 31 days, February 28
        self.assertEqual((year.previous, year.next), (date(2026, 6, 1), date(2027, 6, 1)))
        self.assertAlmostEqual(year.today_left or 0, percent(NOW))

    def test_today_is_left_out_of_a_window_that_doesnt_hold_it(self) -> None:
        self.assertIsNone(build_year((), date(2030, 1, 1), NOW, AMS).today_left)

    def test_a_chain_spans_from_its_first_part_to_its_last_with_a_tick_for_each(self) -> None:
        ethics = chain(deadline=at(2, 1, year=2027))
        late = part(ethics, at(3, 2, 18, year=2027), position=2, late=True)
        early = part(ethics, at(12, 8, 18))

        (row,) = year_of(late, early).rows

        self.assertEqual((row.first, row.last), (at(12, 8, 18), at(3, 2, 19, year=2027)))
        self.assertAlmostEqual(row.left, percent(at(12, 8, 18)))
        self.assertAlmostEqual(row.left + row.width, percent(at(3, 2, 19, year=2027)))
        self.assertEqual([tick.occurrence for tick in row.ticks], [early, late])  # by start
        self.assertAlmostEqual(row.ticks[1].left, percent(at(3, 2, 18, year=2027)))
        self.assertEqual(row.ticks[1].label, "2. Step 2")
        self.assertAlmostEqual(row.deadline_left or 0, percent(at(2, 1, year=2027)))
        self.assertTrue(row.late)
        self.assertFalse(row.from_before or row.runs_on or row.finished)

    def test_parts_outside_the_window_are_left_out_and_flagged(self) -> None:
        ethics = chain(deadline=at(9, 1, year=2027))
        inside = part(ethics, at(12, 8, 18))

        (row,) = year_of(part(ethics, at(3, 2, 18)), inside, part(ethics, at(7, 1, 18, year=2027))).rows

        self.assertEqual([tick.occurrence for tick in row.ticks], [inside])
        self.assertTrue(row.from_before and row.runs_on)
        self.assertIsNone(row.deadline_left)  # after the window

    def test_events_no_room_and_finished_chains(self) -> None:
        event = Occurrence(Series(title="Work", kind=Series.Kind.RECURRING, pk=9), at(12, 8, 9), at(12, 8, 17))
        ethics = chain()
        done = part(ethics, at(11, 2, 18), done=True, late=True)  # finished late: no longer late
        no_room = part(chain(2, "Ulysses"), at(12, 9, 18), no_room=True, late=True)

        (row,) = year_of(event, done, no_room, finished={1}).rows

        self.assertEqual(row.series.title, "Ethics")
        self.assertTrue(row.finished)
        self.assertFalse(row.late)

    def test_rows_go_by_first_start_then_priority(self) -> None:
        low, high, later = chain(1, "Low", priority=1), chain(2, "High", priority=9), chain(3, "Later", priority=50)

        rows = year_of(part(later, at(12, 10, 18)), part(low, at(12, 8, 18)), part(high, at(12, 8, 18))).rows

        self.assertEqual([row.series.title for row in rows], ["High", "Low", "Later"])


class YearPageTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))

    def get(self, **params: str) -> Any:
        return self.client.get(reverse("planner:year"), params)

    def test_the_page_shows_each_chain_and_links_to_it(self) -> None:
        make_work()
        driving = make_chain(2, window_start=time(18), window_end=time(22))
        replan()

        response = self.get()

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Jun 2026 – May 2027")
        self.assertContains(response, reverse("planner:series_detail", args=[driving.pk]))
        self.assertContains(response, 'class="year-tick', count=2)
        self.assertContains(response, 'class="year-row year-chain', count=1)  # the work event has no row
        self.assertContains(response, "?month=2026-06")  # previous
        self.assertContains(response, "?month=2027-06")  # next
        self.assertContains(response, f"{reverse('planner:week')}?start=2026-11-30")  # December's first week

    def test_month_moves_the_window_and_nonsense_falls_back_to_now(self) -> None:
        self.assertContains(self.get(month="2027-06"), "Dec 2026 – Nov 2027")
        for bad in ("soon", "2027-13", "0001-01", "9999-12"):
            with self.subTest(bad):
                self.assertContains(self.get(month=bad), "Jun 2026 – May 2027")

    def test_an_empty_year_says_so(self) -> None:
        self.assertContains(self.get(), "No chains in these months.")

    def test_the_old_week_address_leads_to_the_week(self) -> None:
        response = self.client.get("/planner/week/?start=2026-12-07")

        self.assertRedirects(response, f"{reverse('planner:week')}?start=2026-12-07")
