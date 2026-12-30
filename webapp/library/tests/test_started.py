"""Books read in part: found again with #started, without counting as read anywhere."""

from datetime import date

from django.test import TestCase, override_settings
from django.urls import reverse

from library.models import Book, Work
from library.services.book_search import QUICK_FILTERS, quick_filters
from library.services.library_stats import get_library_summary, load_finished_reads
from library.services.reading_budget import compute_reading_budget

from .factories import make_book, make_review, owner, read_work
from .test_task_progress import person

CONTINUE = next(query for label, query, _ in QUICK_FILTERS if label == "continue")


class StartedTests(TestCase):
    def setUp(self) -> None:
        self.me = owner().pk
        self.client.force_login(owner())
        self.book = self.collection("Tales", date(2024, 3, 1))

    def collection(self, title: str, day: date | None, **fields: object) -> Book:
        book: Book = make_book(title, purchase_date=date(2023, 1, 1), number_of_pages=100, **fields)
        read_work(Work.objects.create(book=book, title="One", number_of_pages=30), day)
        Work.objects.create(book=book, title="Two", number_of_pages=40)
        return book

    def titles(self, query: str, reader: int | None = None) -> list[str]:
        return [book.title or "" for book in Book.objects.search(query, reader or self.me)]

    def test_continue_lists_the_latest_first_without_sold_ones(self) -> None:
        self.collection("Undated", None)
        self.collection("Newer", date(2024, 9, 1))
        self.collection("Sold", date(2024, 10, 1), sale_date=date(2024, 11, 1), sale_price=1)
        borrowed = make_book("Borrowed")
        read_work(Work.objects.create(book=borrowed, title="One"), date(2024, 1, 1))
        make_book("Untouched")

        self.assertEqual(self.titles(CONTINUE), ["Newer", "Tales", "Borrowed", "Undated"])
        self.assertIn("Tales", self.titles("~#read"))  # still unread
        self.assertNotIn("Tales", self.titles("~#started"))

    def test_finishing_takes_it_out_and_removing_the_read_brings_it_back(self) -> None:
        def pages() -> list[int]:
            return [read.pages for read in load_finished_reads(self.me)]

        self.assertEqual((self.titles("#started"), pages()), (["Tales"], [30]))
        review = make_review(self.book, date(2024, 4, 1))
        self.assertEqual((self.titles("#started"), pages()), ([], [100]))
        self.client.post(reverse("library:review_delete", args=[self.book.pk, review.pk]))
        self.assertEqual((self.titles("#started"), pages()), (["Tales"], [30]))

    @override_settings(READING_BUDGET_START="2024-01-01")
    def test_looking_changes_no_count_and_no_budget(self) -> None:
        def state() -> tuple[object, object]:
            reads = load_finished_reads(self.me)
            return get_library_summary(reader=self.me), compute_reading_budget([], reads, today=date(2024, 6, 1))

        before = state()
        self.assertContains(self.client.get(reverse("library:book_list"), {"search": CONTINUE}), "Tales")
        self.assertContains(self.client.get(reverse("library:book_detail", args=[self.book.pk])), ">started<")
        self.assertEqual(state(), before)
        self.assertEqual(get_library_summary(reader=self.me).read_count, 0)

    def test_another_readers_progress_is_absent(self) -> None:
        other = person("other")
        self.assertEqual(self.titles("#started", other.pk), [])
        self.assertFalse(Book.objects.search("#started", None).exists())
        self.assertNotIn("continue", dict(quick_filters(None)))
