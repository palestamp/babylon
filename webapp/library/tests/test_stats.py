from datetime import date, timedelta
from unittest.mock import Mock

from django.test import TestCase

from library.tests.factories import BookFactoryMixin, owner, read_work


class TestLibraryStats(BookFactoryMixin, TestCase):
    def _monthly_pages(self, start_year=2023, today=date(2023, 12, 15)):
        from library.services.library_stats import get_monthly_pages_read

        return {r["month"][:7]: r for r in get_monthly_pages_read(start_year, today=today, reader=owner().pk)}

    def _daily_pages(self, today=date(2023, 6, 10), days=365):
        from library.services.library_stats import get_daily_pages_read

        return {r["date"]: r for r in get_daily_pages_read(today=today, days=days, reader=owner().pk)}

    def test_daily_pages_use_the_same_spread_as_the_months(self):
        a = self._make_book("A", date(2023, 1, 1), 100, number_of_pages=20)
        self._add_review(a, date(2023, 3, 1))
        b = self._make_book("B", date(2023, 1, 1), 100, number_of_pages=400)
        self._add_review(b, date(2023, 6, 1))  # 20 days at 20 pages

        rows = self._daily_pages()

        self.assertEqual(rows["2023-03-01"]["pages"], 20)
        self.assertEqual(rows["2023-05-12"]["pages"], 0)
        self.assertEqual(rows["2023-05-13"]["pages"], 20)
        self.assertEqual(rows["2023-06-01"]["items"], [{"id": b.pk, "title": "B", "pages": 20}])
        self.assertEqual(rows["2023-06-02"]["items"], [])

    def test_daily_pages_cover_the_window_ending_today(self):
        rows = self._daily_pages(days=365)

        self.assertEqual(len(rows), 365)
        self.assertIn("2023-06-10", rows)
        self.assertNotIn("2022-06-10", rows)
        self.assertIn("2022-06-11", rows)
        self.assertEqual(rows["2023-06-10"]["weekday"], 5)  # a Saturday
        self.assertEqual(rows["2023-06-10"]["week"], "2023-06-05")

    def test_monthly_pages_spread_over_twenty_pages_a_day(self):
        a = self._make_book("A", date(2023, 1, 1), 100, number_of_pages=20)
        self._add_review(a, date(2023, 3, 1))
        b = self._make_book("B", date(2023, 1, 1), 100, number_of_pages=400)
        self._add_review(b, date(2023, 6, 1))  # 92 days later: 400 / 20 = 20 days

        rows = self._monthly_pages()

        self.assertEqual(rows["2023-03"]["pages"], 20)
        self.assertEqual(rows["2023-05"]["pages"], 20 * 19)  # May 13-31
        self.assertEqual(rows["2023-06"]["pages"], 20)  # Jun 1
        self.assertEqual(rows["2023-05"]["books"], 0)
        self.assertEqual(rows["2023-06"]["books"], 1)

    def test_monthly_pages_list_the_books_behind_each_month(self):
        a = self._make_book("A", date(2023, 1, 1), 100, number_of_pages=20)
        self._add_review(a, date(2023, 3, 1))
        b = self._make_book("B", date(2023, 1, 1), 100, number_of_pages=400)
        self._add_review(b, date(2023, 6, 1))

        rows = self._monthly_pages()

        self.assertEqual(rows["2023-03"]["items"], [{"id": a.pk, "title": "A", "pages": 20}])
        self.assertEqual(rows["2023-05"]["items"], [{"id": b.pk, "title": "B", "pages": 380}])
        self.assertEqual(rows["2023-04"]["items"], [])

    def test_monthly_pages_never_reach_past_the_previous_read(self):
        a = self._make_book("A", date(2023, 1, 1), 100, number_of_pages=20)
        self._add_review(a, date(2023, 3, 28))
        b = self._make_book("B", date(2023, 1, 1), 100, number_of_pages=400)
        self._add_review(b, date(2023, 4, 2))  # 5 days after A: 80 pages a day

        rows = self._monthly_pages()

        self.assertEqual(rows["2023-03"]["pages"], 20 + 80 * 3)  # Mar 29-31
        self.assertEqual(rows["2023-04"]["pages"], 80 * 2)  # Apr 1-2

    def test_monthly_pages_same_day_reads_share_the_gap(self):
        a = self._make_book("A", date(2023, 1, 1), 100, number_of_pages=20)
        self._add_review(a, date(2023, 5, 1))
        b = self._make_book("B", date(2023, 1, 1), 100, number_of_pages=200)
        c = self._make_book("C", date(2023, 1, 1), 200, number_of_pages=200)
        self._add_review(b, date(2023, 5, 3))
        self._add_review(c, date(2023, 5, 3))  # together 400 pages over 2 days

        self.assertEqual(self._monthly_pages()["2023-05"]["pages"], 20 + 400)

    def test_monthly_pages_lists_every_month_up_to_today_and_skips_other_years(self):
        a = self._make_book("A", date(2022, 1, 1), 100, number_of_pages=100)
        self._add_review(a, date(2023, 1, 3))  # spills into December 2022

        rows = self._monthly_pages(start_year=2023)

        self.assertEqual(sorted(rows), [f"2023-{m:02d}" for m in range(1, 13)])
        self.assertEqual(rows["2023-01"]["pages"], 60)  # Jan 1-3 of 5 days
        self.assertEqual(rows["2023-12"]["pages"], 0)

    def test_monthly_pages_include_books_never_purchased(self):
        borrowed = self._make_book("Borrowed", number_of_pages=20)  # no purchase date
        self._add_review(borrowed, date(2023, 3, 1))

        row = self._monthly_pages()["2023-03"]

        self.assertEqual((row["pages"], row["books"]), (20, 1))
        self.assertEqual(row["items"], [{"id": borrowed.pk, "title": "Borrowed", "pages": 20}])

    def test_monthly_books_count_finishes_of_unknown_length(self):
        from library.models import Work

        book = self._make_book("A", date(2023, 1, 1), 100)
        read_work(Work.objects.create(book=book, title="W", number_of_pages=40), date(2023, 2, 10))
        no_pages = self._make_book("B")  # borrowed
        self._add_review(no_pages, date(2023, 2, 12))
        self._add_review(no_pages, date(2023, 4, 12))
        read_work(Work.objects.create(book=self._make_book("C"), title="V"), date(2023, 5, 1))

        rows = self._monthly_pages()

        self.assertEqual((rows["2023-02"]["pages"], rows["2023-02"]["books"]), (40, 1))
        self.assertEqual(rows["2023-02"]["unmeasured"], [{"id": no_pages.pk, "title": "B"}])
        self.assertEqual((rows["2023-04"]["pages"], rows["2023-04"]["books"]), (0, 1))
        self.assertEqual((rows["2023-05"]["books"], len(rows["2023-05"]["unmeasured"])), (0, 1))  # a work is no book
        self.assertEqual((rows["2023-03"]["books"], rows["2023-03"]["unmeasured"]), (0, []))

    def test_months_and_years_count_the_same_finishes_for_each_reader(self):
        from library.services.library_stats import get_monthly_pages_read, get_yearly_reading_stats
        from library.tests.test_task_progress import person

        from .factories import make_review

        owner()  # the first superuser is the owner
        other = person("other")
        measured, unknown = self._make_book("M", number_of_pages=100), self._make_book("U")
        for day in (1, 9):
            self._add_review(unknown, date(2023, 3, day))
        self._add_review(measured, date(2023, 5, 1))
        make_review(unknown, date_read=date(2023, 7, 1), user=other)

        for reader, finished in ((owner().pk, 3), (other.pk, 1)):
            with self.subTest(finished=finished):
                months = get_monthly_pages_read(2023, today=date(2023, 12, 1), reader=reader)
                self.assertEqual(sum(row["books"] for row in months), finished)
                self.assertEqual(sum(row["all_books"] for row in get_yearly_reading_stats(reader=reader)), finished)

    def test_works_longer_than_their_book_count_as_the_book(self):
        from library.models import Work
        from library.services.library_stats import get_library_summary

        book = self._make_book("A", date(2023, 1, 1), 100, number_of_pages=100)
        for pages in (64, 72):
            read_work(Work.objects.create(book=book, title=str(pages), number_of_pages=pages), date(2023, 2, 1))

        self.assertEqual(get_library_summary(reader=owner().pk).read_percent_pages, 100.0)

    def test_work_pages_count_only_for_unreviewed_owned_books(self):
        from datetime import date

        from library.services.library_stats import (
            get_library_summary,
            get_yearly_reading_stats,
        )

        unreviewed = self._make_book(
            "Collection", purchase_date=date(2023, 1, 1), purchase_price=100, number_of_pages=300
        )
        read_work(unreviewed.works.create(title="A", number_of_pages=40), date(2024, 3, 1))
        read_work(unreviewed.works.create(title="B", number_of_pages=10))  # no date_read
        unreviewed.works.create(title="C", number_of_pages=99)  # unread

        reviewed = self._make_book("Reviewed", purchase_date=date(2023, 1, 1), purchase_price=100, number_of_pages=200)
        read_work(reviewed.works.create(title="D", number_of_pages=77), date(2024, 5, 1))
        self._add_review(reviewed, date(2024, 6, 1))

        unowned = self._make_book("Unowned", number_of_pages=100)
        read_work(unowned.works.create(title="E", number_of_pages=55), date(2024, 5, 1))

        summary = get_library_summary(reader=owner().pk)
        self.assertEqual(summary.read_pages, 200 + 40 + 10)  # review + works A, B
        self.assertEqual(summary.read_count, 1)

        self.assertEqual(
            get_yearly_reading_stats(reader=owner().pk),
            [
                {
                    "year": 2024,
                    "books": 1,
                    "pages": 200 + 40,
                    "book_ids": [reviewed.pk],  # review + work A
                    # ... plus work E of the book that was never purchased
                    "all_books": 1,
                    "all_pages": 200 + 40 + 55,
                    "all_book_ids": [reviewed.pk],
                },
            ],
        )

    def test_yearly_stats_year_with_only_work_pages(self):
        from datetime import date

        from library.services.library_stats import get_yearly_reading_stats

        book = self._make_book("Collection", purchase_date=date(2023, 1, 1), purchase_price=100, number_of_pages=300)
        read_work(book.works.create(title="A", number_of_pages=25), date(2022, 2, 2))

        self.assertEqual(
            get_yearly_reading_stats(reader=owner().pk),
            [
                {
                    "year": 2022,
                    "books": 0,
                    "pages": 25,
                    "book_ids": [],
                    "all_books": 0,
                    "all_pages": 25,
                    "all_book_ids": [],
                }
            ],
        )

    def test_get_library_summary_empty_library(self):
        from library.services.library_stats import get_library_summary

        summary = get_library_summary(reader=owner().pk)

        self.assertEqual(summary.total_cost, 0)
        self.assertEqual(summary.size, 0)
        self.assertEqual(summary.read_count, 0)
        self.assertEqual(summary.read_percent_books, 0.0)
        self.assertEqual(summary.total_pages, 0)
        self.assertEqual(summary.read_pages, 0)
        self.assertEqual(summary.read_percent_pages, 0.0)

    def test_get_library_summary(self):
        from datetime import date

        from library.services.library_stats import get_library_summary

        # Owned, read, has pages.
        read_book = self._make_book(
            "Read Book", purchase_date=date(2023, 1, 1), purchase_price=1000, number_of_pages=300
        )
        self._add_review(read_book, date(2023, 6, 1))
        self._add_review(read_book, date(2024, 6, 1))  # re-read

        # Owned, unread, has pages.
        self._make_book("Unread Book", purchase_date=date(2023, 1, 1), purchase_price=500, number_of_pages=200)

        # Owned, read, no page count.
        no_pages_book = self._make_book("No Pages Book", purchase_date=date(2023, 1, 1), purchase_price=750)
        self._add_review(no_pages_book, date(2023, 7, 1))

        # Not owned (no purchase_date): should be excluded entirely.
        unowned_book = self._make_book("Unowned Book", number_of_pages=100)
        self._add_review(unowned_book, date(2023, 8, 1))

        summary = get_library_summary(reader=owner().pk)

        self.assertEqual(summary.total_cost, 22.5)  # (1000 + 500 + 750) / 100
        self.assertEqual(summary.size, 3)
        self.assertEqual(summary.read_count, 2)  # read_book, no_pages_book (distinct)
        self.assertAlmostEqual(summary.read_percent_books, 2 / 3 * 100)
        self.assertEqual(summary.total_pages, 500)  # 300 + 200 (no_pages_book contributes 0)
        self.assertEqual(summary.read_pages, 300)  # only read_book has pages
        self.assertAlmostEqual(summary.read_percent_pages, 300 / 500 * 100)

    def test_get_yearly_reading_stats_empty(self):
        from library.services.library_stats import get_yearly_reading_stats

        self.assertEqual(get_yearly_reading_stats(reader=owner().pk), [])

    def test_get_yearly_reading_stats(self):
        from datetime import date

        from library.services.library_stats import get_yearly_reading_stats

        book_a = self._make_book("Book A", purchase_date=date(2022, 1, 1), purchase_price=100, number_of_pages=200)
        book_b = self._make_book("Book B", purchase_date=date(2022, 1, 1), purchase_price=100, number_of_pages=100)
        unowned_book = self._make_book("Unowned", number_of_pages=9999)

        # Two reads of book_a in 2023 (re-read), one read of book_b in 2023.
        self._add_review(book_a, date(2023, 3, 1))
        self._add_review(book_a, date(2023, 11, 1))
        self._add_review(book_b, date(2023, 5, 1))

        # One read in 2024.
        self._add_review(book_b, date(2024, 1, 1))

        # Review of an unowned book: must be excluded.
        self._add_review(unowned_book, date(2023, 6, 1))

        stats = get_yearly_reading_stats(reader=owner().pk)

        self.assertEqual(
            stats,
            [
                # 200 + 200 + 100; the re-read counts twice but links to book A once
                {
                    "year": 2023,
                    "books": 3,
                    "pages": 500,
                    "book_ids": sorted([book_a.pk, book_b.pk]),
                    # the review of the book that was never purchased counts in the totals
                    "all_books": 4,
                    "all_pages": 500 + 9999,
                    "all_book_ids": sorted([book_a.pk, book_b.pk, unowned_book.pk]),
                },
                {
                    "year": 2024,
                    "books": 1,
                    "pages": 100,
                    "book_ids": [book_b.pk],
                    "all_books": 1,
                    "all_pages": 100,
                    "all_book_ids": [book_b.pk],
                },
            ],
        )

    def test_get_yearly_purchase_stats_empty(self):
        from library.services.library_stats import get_yearly_purchase_stats

        self.assertEqual(get_yearly_purchase_stats(reader=owner().pk), [])

    def test_get_yearly_purchase_stats(self):
        from datetime import date

        from library.services.library_stats import get_yearly_purchase_stats

        a = self._make_book(
            "Book A",
            purchase_date=date(2022, 3, 1),
            purchase_price=100,
            sale_date=date(2023, 2, 1),
            sale_price=50,
        )
        b = self._make_book("Book B", purchase_date=date(2022, 6, 1), purchase_price=100)
        c = self._make_book("Book C", purchase_date=date(2023, 1, 1), purchase_price=100)
        self._make_book("Not Owned")  # excluded: no purchase_date

        stats = get_yearly_purchase_stats(reader=owner().pk)

        self.assertEqual(
            stats,
            [
                {"year": 2022, "books": 2, "book_ids": [a.pk, b.pk], "sold": 0, "sold_book_ids": []},
                {"year": 2023, "books": 1, "book_ids": [c.pk], "sold": 1, "sold_book_ids": [a.pk]},
            ],
        )

    def test_get_completion_projection_empty_library(self):
        from library.services.library_stats import get_completion_projection

        projection = get_completion_projection(reader=owner().pk)

        self.assertEqual(projection.size, 0)
        self.assertEqual(projection.read_count, 0)
        self.assertIsNone(projection.projected_date)
        self.assertEqual(projection.history, [])
        self.assertEqual(projection.projection, [])

    def test_get_completion_projection_not_enough_data(self):
        from datetime import date

        from library.services.library_stats import get_completion_projection

        book = self._make_book("Book A", purchase_date=date(2023, 1, 1), purchase_price=100)
        self._add_review(book, date(2023, 6, 1))
        self._make_book("Book B", purchase_date=date(2023, 1, 1), purchase_price=100)

        projection = get_completion_projection(reader=owner().pk)

        # Only one "first read" data point: can't fit a line.
        self.assertEqual(projection.read_count, 1)
        self.assertIsNone(projection.projected_date)
        self.assertEqual(projection.projection, [])

    def test_get_completion_projection_steady_pace(self):
        from datetime import date

        from library.services.library_stats import get_completion_projection

        # 4 owned books, read one every 100 days starting 2023-01-01, all
        # within the one-year window ending on `today` below.
        books = [self._make_book(f"Book {i}", purchase_date=date(2023, 1, 1), purchase_price=100) for i in range(4)]
        self._add_review(books[0], date(2023, 1, 1))
        self._add_review(books[1], date(2023, 4, 11))  # +100 days
        # Re-read of books[1]: must not shift its first-read date.
        self._add_review(books[1], date(2023, 5, 1))

        projection = get_completion_projection(today=date(2023, 4, 11), reader=owner().pk)

        self.assertEqual(projection.size, 4)
        self.assertEqual(projection.read_count, 2)
        self.assertAlmostEqual(projection.rate_per_year, 365.25 / 100, places=4)
        self.assertIsNotNone(projection.projected_date)
        # 2 books remaining at 1 book/100 days from the last first-read date.
        self.assertEqual(projection.projected_date, date(2023, 4, 11) + timedelta(days=200))
        self.assertEqual(projection.projection[0]["count"], 2)
        self.assertEqual(projection.projection[-1]["count"], 4)

    def test_get_completion_projection_ignores_reads_older_than_a_year(self):
        from datetime import date

        from library.services.library_stats import get_completion_projection

        # 6 owned books: 5 read (so there's still 1 remaining to project
        # towards), 1 left unread.
        books = [self._make_book(f"Book {i}", purchase_date=date(2020, 1, 1), purchase_price=100) for i in range(6)]
        # Fast old pace, more than a year before `today`: must be excluded
        # from the rate calculation.
        self._add_review(books[0], date(2020, 1, 1))
        self._add_review(books[1], date(2020, 1, 2))
        self._add_review(books[2], date(2020, 1, 3))
        # Slow recent pace, within the last year: this is what should drive
        # the projection.
        self._add_review(books[3], date(2023, 1, 1))
        self._add_review(books[4], date(2023, 7, 1))  # +181 days

        projection = get_completion_projection(today=date(2023, 7, 1), reader=owner().pk)

        self.assertEqual(projection.read_count, 5)
        # Rate reflects only the two recent, 181-days-apart reads.
        self.assertAlmostEqual(projection.rate_per_year, 365.25 / 181, places=4)

    def test_get_completion_projection_no_recent_activity(self):
        from datetime import date

        from library.services.library_stats import get_completion_projection

        books = [self._make_book(f"Book {i}", purchase_date=date(2020, 1, 1), purchase_price=100) for i in range(3)]
        self._add_review(books[0], date(2020, 1, 1))
        self._add_review(books[1], date(2020, 2, 1))

        # `today` is more than a year after any read: no recent pace to
        # extrapolate from, even though there's reading history overall.
        projection = get_completion_projection(today=date(2023, 1, 1), reader=owner().pk)

        self.assertEqual(projection.read_count, 2)
        self.assertIsNone(projection.projected_date)
        self.assertEqual(projection.projection, [])

    def test_get_completion_projection_already_finished(self):
        from datetime import date

        from library.services.library_stats import get_completion_projection

        book = self._make_book("Book A", purchase_date=date(2023, 1, 1), purchase_price=100)
        self._add_review(book, date(2023, 6, 1))
        self._add_review(book, date(2023, 7, 1))  # re-read, same book

        projection = get_completion_projection(reader=owner().pk)

        self.assertEqual(projection.size, 1)
        self.assertEqual(projection.read_count, 1)
        # Only one distinct first-read point: not enough to fit a trend line,
        # but the whole (1-book) library is already read.
        self.assertEqual(projection.projected_date, date(2023, 6, 1))

    def test_get_projected_finish_history_empty(self):
        from library.services.library_stats import get_projected_finish_history

        self.assertEqual(get_projected_finish_history(reader=owner().pk), [])

    def test_get_projected_finish_history_uses_only_data_known_at_the_time(self):
        from datetime import date

        from library.services.library_stats import get_projected_finish_history

        # 2 books owned and read 100 days apart, then 4 more bought in March.
        early = [self._make_book(f"Early {i}", purchase_date=date(2023, 1, 1), purchase_price=100) for i in range(2)]
        for i in range(4):
            self._make_book(f"Late {i}", purchase_date=date(2023, 3, 1), purchase_price=100)
        self._add_review(early[0], date(2023, 1, 1))
        self._add_review(early[1], date(2023, 1, 21))

        history = get_projected_finish_history(today=date(2023, 3, 31), reader=owner().pk)
        by_date = {h["date"]: h["projected"] for h in history}

        # End of January: library of 2 is fully read at that point.
        self.assertEqual(by_date["2023-01-31"], "2023-01-31")
        # End of February: still only 2 owned, still finished.
        self.assertEqual(by_date["2023-02-28"], "2023-02-28")
        # After the purchase, 4 books remain at 1 book / 20 days.
        self.assertEqual(by_date["2023-03-31"], "2023-04-11")

    def test_monthly_backlog_flow(self):
        from datetime import date

        from library.services.library_stats import get_monthly_backlog_flow

        a = self._make_book("A", purchase_date=date(2021, 12, 1), purchase_price=100)
        b = self._make_book("B", purchase_date=date(2022, 1, 5), purchase_price=100)
        c = self._make_book("C", purchase_date=date(2022, 1, 20), purchase_price=100)
        self._add_review(a, date(2022, 2, 3))
        self._add_review(a, date(2022, 2, 20))  # re-read, not counted again
        self._add_review(b, date(2022, 2, 10))

        self.assertEqual(
            get_monthly_backlog_flow(2022, reader=owner().pk),
            [
                {"month": "2022-01-01", "bought": 2, "read": 0, "sold": 0, "net": 2, "book_ids": sorted([b.pk, c.pk])},
                {"month": "2022-02-01", "bought": 0, "read": 2, "sold": 0, "net": -2, "book_ids": sorted([a.pk, b.pk])},
            ],
        )

    def test_median_shelf_days_and_unread_value(self):
        from datetime import date

        from library.services.library_stats import (
            get_library_summary,
            get_median_shelf_days,
        )

        a = self._make_book("A", date(2023, 1, 1), 500)
        b = self._make_book("B", date(2023, 1, 1), 100)
        c = self._make_book("C", date(2023, 6, 1), 100)
        self._make_book("Unread", date(2022, 1, 1), 250)
        self._add_review(a, date(2023, 1, 11))  # 10 days
        self._add_review(a, date(2024, 1, 1))  # re-read, ignored
        self._add_review(b, date(2024, 1, 1))  # 365 days
        self._add_review(c, date(2023, 5, 1))  # read before purchase: excluded

        self.assertEqual(get_median_shelf_days(reader=owner().pk), round((10 + 365) / 2))
        self.assertEqual(get_library_summary(reader=owner().pk).unread_value, 2.5)


class TestBookLifecycle(BookFactoryMixin, TestCase):
    def _lifecycle(self, **kwargs):
        from library.services.book_lifecycle import BookLifecycle

        defaults = {
            "book_id": 1,
            "purchased": date(2023, 1, 1),
            "purchase_price": 100,
            "sold": None,
            "sale_price": None,
            "pages": None,
            "reads": (),
        }
        return BookLifecycle(**{**defaults, **kwargs})

    def test_unsold_unread_book_stays_in_backlog(self):
        lc = self._lifecycle()
        self.assertIsNone(lc.left_backlog_on)
        self.assertTrue(lc.is_owned and not lc.is_read)
        self.assertFalse(lc.unread_on(date(2022, 12, 31)))  # not bought yet
        self.assertTrue(lc.unread_on(date(2030, 1, 1)))

    def test_first_read_leaves_backlog_rereads_do_not(self):
        lc = self._lifecycle(reads=(date(2023, 2, 1), date(2023, 6, 1)))
        self.assertEqual(lc.left_backlog_on, date(2023, 2, 1))
        self.assertTrue(lc.unread_on(date(2023, 1, 31)))
        self.assertFalse(lc.unread_on(date(2023, 2, 1)))

    def test_sale_before_read_leaves_backlog_by_sale(self):
        lc = self._lifecycle(sold=date(2023, 2, 1), reads=(date(2023, 3, 1),))
        self.assertTrue(lc.left_by_sale)
        self.assertEqual(lc.left_backlog_on, date(2023, 2, 1))
        self.assertTrue(lc.is_read and not lc.is_owned)  # still counts as read

    def test_same_day_read_and_sale_counts_as_read(self):
        lc = self._lifecycle(sold=date(2023, 2, 1), reads=(date(2023, 2, 1),))
        self.assertFalse(lc.left_by_sale)
        self.assertEqual(lc.left_backlog_on, date(2023, 2, 1))

    def test_read_then_sold_leaves_by_read(self):
        lc = self._lifecycle(sold=date(2023, 3, 1), reads=(date(2023, 2, 1),))
        self.assertFalse(lc.left_by_sale)
        self.assertEqual(lc.left_backlog_on, date(2023, 2, 1))

    def test_load_lifecycles(self):
        from library.services.book_lifecycle import load_lifecycles

        a = self._make_book(
            "A",
            date(2023, 1, 1),
            1000,
            120,
            sale_date=date(2023, 6, 1),
            sale_price=300,
        )
        self._add_review(a, date(2023, 4, 1))
        self._add_review(a, date(2023, 2, 1))
        self._make_book("Not purchased")

        reader = owner().pk
        with self.assertNumQueries(2):
            lifecycles = load_lifecycles(reader)

        self.assertEqual(len(lifecycles), 1)
        lc = lifecycles[0]
        self.assertEqual(
            (lc.book_id, lc.purchased, lc.purchase_price, lc.sold, lc.sale_price, lc.pages),
            (a.pk, date(2023, 1, 1), 1000, date(2023, 6, 1), 300, 120),
        )
        self.assertEqual(lc.reads, (date(2023, 2, 1), date(2023, 4, 1)))  # oldest first

    def test_stats_accept_preloaded_lifecycles_without_queries(self):
        from library.services.book_lifecycle import load_lifecycles
        from library.services.library_stats import (
            get_median_shelf_days,
            get_monthly_backlog_flow,
            get_shelf_timeline,
            get_yearly_purchase_stats,
        )

        a = self._make_book("A", date(2023, 1, 1), 100)
        self._add_review(a, date(2023, 2, 1))
        reader = owner().pk
        lifecycles = load_lifecycles(reader)

        with self.assertNumQueries(0):
            get_shelf_timeline(lifecycles, reader=reader, since=date(2023, 1, 1))
            get_median_shelf_days(lifecycles, reader=reader)
            get_monthly_backlog_flow(2023, lifecycles, reader=reader)
            get_yearly_purchase_stats(lifecycles, reader=reader)


class BookEventReviewTextTests(TestCase):
    def _render(self, review_text):
        from django.template.loader import render_to_string

        from library.services.book_events import BookReadEvent

        event = BookReadEvent(
            book_id=1,
            review_id=2,
            read_date=date(2011, 1, 1),
            rating=4,
            review_text=review_text,
        )
        return render_to_string(
            "library/partials/book_event.html",
            {"book": Mock(id=1), "book_event": event},
        )

    def test_review_text_shown_in_event_box(self):
        html = self._render("Loved it\nTwice")
        self.assertIn("Loved it<br>Twice", html)

    def test_no_review_text_no_paragraph(self):
        self.assertNotIn("event-review-text", self._render(""))


class BookStatusTests(TestCase):
    def _status(self, **fields):
        from library.models import Book, Review
        from library.services.book_status import get_book_status

        ratings = fields.pop("ratings", [])
        book = Book(title="B", author="A", **fields)
        book.save()
        for rating in ratings:
            Review.objects.create(book=book, rating=rating, date_read=date(2024, 1, 1), user=owner())
        return get_book_status(Book.objects.prefetch_related("reviews").get(pk=book.pk))

    def test_not_owned_unread(self):
        status = self._status()
        self.assertEqual((status.ownership, status.is_read, status.rating), ("not owned", False, None))

    def test_owned_read_rating_is_rounded_average(self):
        status = self._status(purchase_date=date(2023, 1, 1), ratings=[4, 5])
        self.assertEqual((status.ownership, status.is_read, status.rating), ("owned", True, 4))

    def test_sold(self):
        status = self._status(purchase_date=date(2023, 1, 1), sale_date=date(2024, 1, 1), sale_price=100)
        self.assertEqual(status.ownership, "sold")
