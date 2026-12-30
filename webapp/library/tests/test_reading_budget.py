from datetime import date, timedelta

from django.test import SimpleTestCase, TestCase, override_settings

from library.models import Work
from library.services.book_lifecycle import BookLifecycle, load_lifecycles
from library.services.library_stats import FinishedRead, get_monthly_pages_read, load_finished_reads
from library.services.reading_budget import FACTOR_MIN, FACTOR_SPAN, _draw, compute_reading_budget, read_factor

from .factories import make_book, make_review, owner, read_work

START = date(2026, 1, 1)
BUDGET = {"READING_BUDGET_START": "2026-01-01", "READING_BUDGET_CENTS_PER_PAGE": 3, "READING_BUDGET_SEED": "seed"}


def read(day: date, pages: int = 100, key: str = "r:1") -> FinishedRead:
    return FinishedRead(day=day, key=key, book_id=1, title="T", pages=pages)


def lifecycle(
    purchased: date, price: int | None = None, sold: date | None = None, sale_price: int | None = None
) -> BookLifecycle:
    return BookLifecycle(
        book_id=1, purchased=purchased, purchase_price=price, sold=sold, sale_price=sale_price, pages=100
    )


class ReadingBudgetTests(SimpleTestCase):
    def test_off_without_start_date(self) -> None:
        with override_settings(READING_BUDGET_START=""):
            self.assertIsNone(compute_reading_budget([], [read(START)]))

    @override_settings(**BUDGET)
    def test_factor_in_range_and_deterministic(self) -> None:
        for i in range(200):
            r = read(START, key=f"r:{i}")
            factor = read_factor("seed", r)
            self.assertGreaterEqual(factor, FACTOR_MIN)
            self.assertLess(factor, FACTOR_MIN + FACTOR_SPAN)
            self.assertEqual(factor, read_factor("seed", r))
        self.assertNotEqual(_draw("a", "k"), _draw("b", "k"))

    @override_settings(**BUDGET)
    def test_read_waits_for_a_payday(self) -> None:
        # Find a read day that is not a payday, then check nothing is released that day.
        for offset in range(60):
            today = START + timedelta(days=offset)
            budget = compute_reading_budget([], [read(today)], today=today)
            if budget and budget.released == 0:
                self.assertEqual(budget.pending_reads, 1)
                self.assertIsNone(budget.last_payday)
                return
        self.fail("every day was a payday")

    @override_settings(**BUDGET)
    def test_payout_is_fair_over_many_reads(self) -> None:
        reads = [read(START + timedelta(days=i * 3), pages=300, key=f"r:{i}") for i in range(300)]
        today = START + timedelta(days=300 * 3 + 200)  # long tail so the pot drains
        budget = compute_reading_budget([], reads, today=today)
        assert budget is not None
        expected = 300 * 300 * 3
        self.assertAlmostEqual(budget.released / expected, 1.0, delta=0.05)

    @override_settings(**BUDGET)
    def test_purchases_subtract_and_sales_refund(self) -> None:
        books = [
            lifecycle(START, price=1500),
            lifecycle(START + timedelta(days=1), price=1000, sold=START + timedelta(days=2), sale_price=400),
            lifecycle(START - timedelta(days=5), price=9999),  # before the start: ignored
        ]
        budget = compute_reading_budget(books, [], today=START + timedelta(days=10))
        assert budget is not None
        self.assertEqual((budget.spent, budget.refunded, budget.balance), (2500, 400, -2100))

    @override_settings(**BUDGET, READING_BUDGET_INITIAL=5000)
    def test_initial_balance(self) -> None:
        budget = compute_reading_budget([], [], today=START)
        assert budget is not None
        self.assertEqual(budget.balance, 5000)

    @override_settings(**BUDGET)
    def test_reads_before_start_ignored(self) -> None:
        today = START + timedelta(days=100)
        budget = compute_reading_budget([], [read(START - timedelta(days=1), pages=1000)], today=today)
        assert budget is not None
        self.assertEqual((budget.released, budget.pending_reads), (0, 0))

    @override_settings(**BUDGET)
    def test_reads_of_unknown_length_are_not_credited(self) -> None:
        today = START + timedelta(days=1)
        self.assertEqual(
            compute_reading_budget([], [read(START, pages=0)], today=today), compute_reading_budget([], [], today=today)
        )

    def test_seed_changes_schedule_not_total(self) -> None:
        reads = [read(START + timedelta(days=i), pages=100, key=f"r:{i}") for i in range(50)]
        today = START + timedelta(days=600)
        with override_settings(**{**BUDGET, "READING_BUDGET_SEED": "one"}):
            a = compute_reading_budget([], reads, today=today)
        with override_settings(**{**BUDGET, "READING_BUDGET_SEED": "two"}):
            b = compute_reading_budget([], reads, today=today)
        assert a is not None and b is not None
        self.assertNotEqual(a.released, b.released)


class FinishedReadsTests(TestCase):
    def test_reviews_and_unreviewed_works_load(self) -> None:
        reviewed = make_book(number_of_pages=200)
        review = make_review(reviewed, date_read=date(2026, 2, 1))
        unreviewed = make_book(number_of_pages=500)
        work = read_work(Work.objects.create(book=unreviewed, title="W", number_of_pages=50), date(2026, 3, 1))
        unknown = make_review(
            make_book(number_of_pages=None), date_read=date(2026, 3, 2)
        )  # its length, not that it was read

        reads = load_finished_reads(owner().pk)
        self.assertEqual(
            {r.key: r.pages for r in reads}, {f"r:{review.pk}": 200, f"w:{work.pk}": 50, f"r:{unknown.pk}": 0}
        )
        self.assertEqual(
            get_monthly_pages_read(2026, today=date(2026, 3, 31), reads=reads, reader=owner().pk),
            get_monthly_pages_read(2026, today=date(2026, 3, 31), reader=owner().pk),
        )

    @override_settings(**BUDGET)
    def test_budget_from_database(self) -> None:
        book = make_book(number_of_pages=300, purchase_date=date(2026, 1, 5), purchase_price=1200)
        make_review(book, date_read=date(2026, 1, 20))
        budget = compute_reading_budget(
            load_lifecycles(owner().pk), load_finished_reads(owner().pk), today=date(2026, 6, 1)
        )
        assert budget is not None
        self.assertEqual(budget.spent, 1200)
        self.assertEqual(budget.balance, budget.released - 1200)
