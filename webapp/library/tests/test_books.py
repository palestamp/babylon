from datetime import date, timedelta
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from library.tests.factories import BookFactoryMixin, owner, read_work


class TestBookSelling(BookFactoryMixin, TestCase):
    def test_sold_book_is_not_owned_and_has_sold_event(self):
        from library.services.book_events import BookSoldEvent, get_book_events

        book = self._make_book("A", date(2023, 1, 1), 1000, sale_date=date(2023, 6, 1), sale_price=400)

        self.assertFalse(book.is_owned())
        self.assertTrue(book.is_sold())
        sold = [e for e in get_book_events(book) if isinstance(e, BookSoldEvent)]
        self.assertEqual(len(sold), 1)
        self.assertEqual(sold[0].sale_price, 400)

    def test_form_sale_validation(self):
        from library.forms import BookForm

        def errors(**data):
            form = BookForm(data)
            form.is_valid()
            return form.non_field_errors()

        self.assertFalse(errors(purchase_date="2023-01-01", purchase_price=1))
        self.assertTrue(errors(purchase_date="2023-01-01", sale_price=5))
        self.assertTrue(errors(sale_date="2023-02-01", sale_price=5))
        self.assertTrue(errors(purchase_date="2023-03-01", sale_date="2023-02-01", sale_price=5))
        self.assertFalse(errors(purchase_date="2023-01-01", sale_date="2023-02-01", sale_price=5))

    def test_sold_filter_and_own_filter(self):
        from library.models import Book

        kept = self._make_book("Kept", date(2023, 1, 1), 100)
        sold = self._make_book("Sold", date(2023, 1, 1), 100, sale_date=date(2023, 2, 1), sale_price=50)

        own = Book.objects.search("#own", owner().pk)
        self.assertEqual(list(own), [kept])
        self.assertEqual(list(Book.objects.search("#sold", owner().pk)), [sold])

    def test_search_honours_filters_chained_before_it(self):
        from library.models import Book

        kept = self._make_book("Kept", date(2023, 1, 1), 100)
        sold = self._make_book("Sold", date(2023, 1, 1), 100, sale_date=date(2023, 2, 1), sale_price=50)
        unowned = self._make_book("Unowned", None, None)

        self.assertEqual(list(Book.objects.owned().search("", None)), [kept])
        self.assertEqual(list(Book.objects.sold().search("", None)), [sold])
        self.assertEqual(list(Book.objects.filter(title="Unowned").search("", None)), [unowned])
        found = Book.objects.owned().search("", None)
        self.assertTrue(hasattr(found.get(), "avg_rating"))

    def test_search_stats_not_inflated_by_reviews_and_works(self):
        from library.models import Book, Work

        book = self._make_book("Many", date(2023, 1, 1), 100)
        for title in ("w1", "w2"):
            Work.objects.create(book=book, title=title)
        self._add_review(book, date(2023, 2, 1), 5)
        self._add_review(book, date(2023, 3, 1), 4)
        self._add_review(book, date(2023, 4, 1), 3)
        self._make_book("Bare", date(2023, 1, 1), 100)

        found = {b.title: b for b in Book.objects.search("", owner().pk)}
        self.assertEqual(found["Many"].works_count, 2)
        self.assertEqual(found["Many"].avg_rating, 4)
        self.assertEqual(found["Many"].latest_read, date(2023, 4, 1))
        self.assertEqual(found["Bare"].works_count, 0)
        self.assertIsNone(found["Bare"].avg_rating)
        self.assertIsNone(found["Bare"].latest_read)
        self.assertEqual(list(Book.objects.search("#works", owner().pk)), [book])
        self.assertEqual(list(Book.objects.search("#4s", owner().pk)), [book])

    def test_summary_counts_sold_books_as_read_but_not_owned(self):
        from library.services.library_stats import get_library_summary

        read_sold = self._make_book(
            "ReadSold",
            date(2023, 1, 1),
            1000,
            100,
            sale_date=date(2023, 3, 1),
            sale_price=400,
        )
        self._add_review(read_sold, date(2023, 2, 1))
        self._make_book(
            "UnreadSold",
            date(2023, 1, 1),
            500,
            100,
            sale_date=date(2023, 3, 1),
            sale_price=100,
        )
        kept = self._make_book("Kept", date(2023, 1, 1), 300, 100)
        self._add_review(kept, date(2023, 2, 2))
        self._make_book("UnreadKept", date(2023, 1, 1), 200, 100)

        summary = get_library_summary(reader=owner().pk)

        self.assertEqual(summary.size, 2)
        self.assertEqual(summary.read_count, 2)
        self.assertAlmostEqual(summary.total_cost, (2000 - 500) / 100)
        self.assertAlmostEqual(summary.unread_value, 2.0)
        self.assertEqual(summary.sold_count, 2)
        self.assertAlmostEqual(summary.sale_proceeds, 5.0)
        self.assertAlmostEqual(summary.read_percent_books, 50.0)

    def test_completion_projection_ignores_sold_unread_books(self):
        from library.services.library_stats import get_completion_projection

        a = self._make_book("A", date(2023, 1, 1), 100)
        b = self._make_book("B", date(2023, 1, 1), 100)
        self._make_book("Gone", date(2023, 1, 1), 100, sale_date=date(2023, 2, 1), sale_price=10)
        self._add_review(a, date(2023, 3, 1))
        self._add_review(b, date(2023, 4, 1))

        projection = get_completion_projection(today=date(2023, 5, 1), reader=owner().pk)

        self.assertEqual(projection.size, 2)
        self.assertEqual(projection.read_count, 2)
        self.assertEqual(projection.projected_date, date(2023, 4, 1))

    def test_finish_history_drops_sold_unread_from_sale_date(self):
        from library.services.library_stats import get_projected_finish_history

        a = self._make_book("A", date(2023, 1, 1), 100)
        self._make_book("Gone", date(2023, 1, 1), 100, sale_date=date(2023, 2, 15), sale_price=10)
        self._add_review(a, date(2023, 1, 20))

        by_date = {r["date"]: r for r in get_projected_finish_history(today=date(2023, 3, 10), reader=owner().pk)}
        # Jan 31: "Gone" is still on the shelf, unread -> not finished yet.
        self.assertNotEqual(by_date["2023-01-31"]["projected"], "2023-01-31")
        # Feb 28: sold, nothing unread left.
        self.assertEqual(by_date["2023-02-28"]["projected"], "2023-02-28")

    def test_monthly_backlog_flow_counts_unread_sale_once(self):
        from library.services.library_stats import get_monthly_backlog_flow

        self._make_book("A", date(2022, 1, 5), 100, sale_date=date(2022, 2, 1), sale_price=10)
        b = self._make_book("B", date(2022, 1, 5), 100, sale_date=date(2022, 3, 1), sale_price=10)
        self._add_review(b, date(2022, 2, 10))  # read, then sold: leaves by read

        rows = {r["month"]: r for r in get_monthly_backlog_flow(2022, reader=owner().pk)}
        self.assertEqual(rows["2022-02-01"]["sold"], 1)
        self.assertEqual(rows["2022-02-01"]["read"], 1)
        self.assertNotIn("2022-03-01", rows)
        self.assertEqual(rows["2022-02-01"]["net"], -2)

    def test_monthly_spend_sums_purchases_and_ignores_sales(self):
        from library.services.library_stats import get_monthly_spend

        self._make_book("A", date(2022, 1, 5), 1000)
        self._make_book("B", date(2022, 1, 20), 550, sale_date=date(2022, 2, 1), sale_price=300)
        self._make_book("C", date(2022, 3, 2), 200)

        self.assertEqual(
            get_monthly_spend(reader=owner().pk),
            [
                {"month": "2022-01-01", "spend": 15.5},
                {"month": "2022-03-01", "spend": 2.0},
            ],
        )

    def test_cost_graph_subtracts_sales(self):
        from datetime import datetime

        today = datetime.today().date()

        def d(days):
            return today - timedelta(days=days)

        read_sold = self._make_book("ReadSold", d(30), 1000, sale_date=d(5), sale_price=400)
        self._add_review(read_sold, d(10))
        self._make_book("UnreadSold", d(30), 500, sale_date=d(5), sale_price=100)
        self._make_book("Kept", d(30), 300)

        self.client.force_login(owner())  # the reader of the review above
        response = self.client.get(reverse("library:library_cost_graph"))
        self.assertEqual(response.status_code, 200)

        shelf = response.context["shelf_chart_data"][-1]
        self.assertEqual((shelf["owned"], shelf["unread"], shelf["read"]), (1, 1, 0))
        self.assertAlmostEqual(shelf["cost"], 3.0)
        self.assertContains(response, "1 with those since sold")

    def test_summary_pages_ignore_read_works_of_sold_books(self):
        from library.services.library_stats import get_library_summary

        kept = self._make_book("Kept", date(2023, 1, 1), 100, 100)
        sold = self._make_book(
            "Sold",
            date(2023, 1, 1),
            100,
            100,
            sale_date=date(2023, 3, 1),
            sale_price=10,
        )
        read_work(kept.works.create(title="K", number_of_pages=20))
        read_work(sold.works.create(title="S", number_of_pages=80))

        summary = get_library_summary(reader=owner().pk)

        self.assertEqual(summary.total_pages, 100)
        self.assertEqual(summary.read_pages, 20)
        self.assertAlmostEqual(summary.read_percent_pages, 20.0)

    def _shelf(self, since=date(2023, 1, 1), today=date(2023, 12, 31)):
        from library.services.library_stats import get_shelf_timeline

        rows = get_shelf_timeline(reader=owner().pk, since=since, today=today)
        for row in rows:
            self.assertTrue(0 <= row["unread"] <= row["owned"])
            self.assertEqual(row["read"] + row["unread"], row["owned"])
        return rows

    def test_shelf_timeline_is_a_snapshot_of_each_day(self):
        # Read and sold on the same day: gone, whatever it was.
        a = self._make_book("A", date(2023, 1, 1), 1000, sale_date=date(2023, 3, 1), sale_price=400)
        self._add_review(a, date(2023, 3, 1))
        self._add_review(a, date(2023, 4, 1))  # after the sale: not on the shelf
        self._make_book("B", date(2023, 1, 1), 500, sale_date=date(2023, 2, 1), sale_price=100)
        c = self._make_book("C", date(2023, 2, 1), 300)
        self._add_review(c, date(2023, 5, 1))
        self._add_review(c, date(2023, 6, 1))  # a reread is no second book
        self._make_book("D", date(2023, 2, 1), 200)

        self.assertEqual(
            [(r["date"], r["owned"], r["unread"], r["cost"]) for r in self._shelf()],
            [
                ("2023-01-01", 2, 2, 15.0),
                ("2023-02-01", 3, 3, 15.0),  # B left, C and D came
                ("2023-03-01", 2, 2, 5.0),
                ("2023-05-01", 2, 1, 5.0),
                ("2023-12-31", 2, 1, 5.0),
            ],
        )
        self.assertEqual(self._shelf()[-1]["percent_read"], 50.0)

    def test_shelf_timeline_counts_unpriced_gift_and_read_before_purchase(self):
        early = self._make_book("Early", date(2023, 2, 1), None)
        self._add_review(early, date(2022, 6, 1))
        self._make_book("Gift", date(2023, 2, 1), 0)
        self._make_book("Flipped", date(2023, 3, 1), 900, sale_date=date(2023, 3, 1), sale_price=900)

        last = self._shelf()[-1]

        self.assertEqual((last["owned"], last["unread"], last["read"]), (2, 1, 1))
        self.assertEqual((last["cost"], last["unpriced"]), (0.0, 1))
        self.assertEqual(max(r["owned"] for r in self._shelf()), 2)

    def test_shelf_timeline_carries_the_balance_over_a_quiet_window(self):
        self._make_book("Old", date(2020, 1, 1), 700)

        rows = self._shelf(since=date(2023, 1, 1))

        self.assertEqual(
            [(r["date"], r["owned"], r["cost"]) for r in rows], [("2023-01-01", 1, 7.0), ("2023-12-31", 1, 7.0)]
        )
        self.assertEqual(rows[0]["percent_read"], 0.0)

    def test_shelf_timeline_agrees_with_the_summary_and_search(self):
        from library.models import Book
        from library.services.library_stats import get_library_summary

        for n in range(6):
            book = self._make_book(f"B{n}", date(2023, 1, 1 + n), None if n == 1 else 100)
            if n % 2:
                self._add_review(book, date(2022, 1, 1) if n == 3 else date(2023, 2, n))
        self._make_book("Sold", date(2023, 1, 1), 100, sale_date=date(2023, 5, 1), sale_price=1)

        last, summary = self._shelf()[-1], get_library_summary(reader=owner().pk)

        self.assertEqual(last["owned"], summary.size)
        self.assertEqual(last["percent_read"], summary.read_percent_books)
        self.assertEqual(last["unread"], Book.objects.search("#own & ~#read", owner().pk).count())
        self.assertEqual(last["read"], Book.objects.search("#own & #read", owner().pk).count())

    def test_a_read_before_the_purchase_leaves_the_backlog_when_it_comes(self):
        from library.services.library_stats import get_monthly_backlog_flow

        early = self._make_book("Early", date(2023, 2, 1), 100)
        self._add_review(early, date(2021, 6, 1))

        (row,) = get_monthly_backlog_flow(2022, reader=owner().pk)

        self.assertEqual((row["month"], row["bought"], row["read"], row["net"]), ("2023-02-01", 1, 1, 0))


class TestBookUpdateFromKwargs(TestCase):
    def _book(self, **kwargs):
        from library.models import Book

        book = Book(title="Title", author="Author", description="", **kwargs)
        book.save()
        return book

    def test_sets_fields_without_saving(self):
        from library.models import Book

        book = self._book(publish_year=2000)

        book.update_from_kwargs(title="New", publish_year=None, sale_date=date(2024, 1, 1))

        self.assertEqual((book.title, book.publish_year, book.sale_date), ("New", None, date(2024, 1, 1)))
        stored = Book.objects.get(pk=book.pk)
        self.assertEqual((stored.title, stored.publish_year, stored.sale_date), ("Title", 2000, None))

    def test_ignores_keys_that_are_not_fields(self):
        book = self._book()

        book.update_from_kwargs(title="New", not_a_field="x")

        self.assertEqual(book.title, "New")
        self.assertFalse(hasattr(book, "not_a_field"))

    def test_never_changes_the_primary_key(self):
        from library.models import Book

        book = self._book()
        pk = book.pk
        other = self._book()

        book.update_from_kwargs(id=other.pk, pk=other.pk, title="New")
        book.save()

        self.assertEqual(book.pk, pk)
        self.assertEqual(Book.objects.get(pk=pk).title, "New")
        self.assertEqual(Book.objects.get(pk=other.pk).title, "Title")
        self.assertEqual(Book.objects.count(), 2)

    def test_empty_update_is_a_no_op(self):
        book = self._book()
        book.update_from_kwargs()
        self.assertEqual(book.title, "Title")

    def test_works_on_instances_with_deferred_fields(self):
        from library.models import Book

        book = self._book(publisher="Old")
        partial = Book.objects.defer("publisher", "description").get(pk=book.pk)

        partial.update_from_kwargs(publisher="New", description="Fresh")
        partial.save()

        stored = Book.objects.get(pk=book.pk)
        self.assertEqual((stored.publisher, stored.description), ("New", "Fresh"))
        self.assertEqual(stored.title, "Title")


class TestBookCreation(TestCase):
    PATCH = "library.services.book_creation."

    def _create(self, data, **options):
        from library.services.book_creation import CreationOptions, create_book

        notifier = Mock()
        notifier.saved_book.return_value = None
        with patch("library.models.Book.save", autospec=True, side_effect=self._save):
            return create_book(data, CreationOptions(**options), notifier)

    @staticmethod
    def _save(book, *args, **kwargs):
        from django.db.models import Model

        Model.save(book)

    def test_without_api_key_saves_book_with_warning(self):
        with override_settings(OPENAI_API_KEY=""):
            result = self._create({"title": "T", "author": "A"}, improve_description=True)
        self.assertIsNotNone(result.book.pk)
        self.assertTrue(any("OPENAI_API_KEY" in w for w in result.warnings))

    def test_every_external_call_failing_still_saves(self):
        from library.models import Book
        from library.services.ai import AIUnavailable

        with (
            override_settings(OPENAI_API_KEY="x"),
            patch(self.PATCH + "BookInfoProvider") as provider,
            patch(self.PATCH + "DescriptionImprover") as improver,
            patch(self.PATCH + "find_works", return_value=([], "Works lookup failed.")),
            patch("library.services.book_embedder.embed", side_effect=AIUnavailable("down")) as embed,
        ):
            provider.return_value.get_book_info.side_effect = KeyError("x")
            improver.return_value.improve_description.side_effect = RuntimeError("boom")
            result = self._create(
                {"title": "T", "author": "A", "isbn": "9780306406157"},
                collect_missing_attributes=True,
                improve_description=True,
                collect_works=True,
            )
        self.assertTrue(Book.objects.filter(pk=result.book.pk).exists())
        self.assertEqual(len(result.warnings), 3)
        embed.assert_called_once()

    def test_scrape_failure_without_title_raises(self):
        from library.services.book_creation import BookInfoNotFound

        with patch(self.PATCH + "BookInfoProvider") as provider:
            provider.return_value.get_book_info.return_value = None
            with self.assertRaises(BookInfoNotFound):
                self._create({"isbn": "9780306406157"}, collect_missing_attributes=True)

    def test_form_values_win_over_scraped_and_works_bulk_created(self):
        info = Mock()
        info.as_dict.return_value = {"title": "Scraped", "author": "Scraped Author"}
        candidate = Mock(number_of_pages=10)
        candidate.title = "Story"
        with (
            patch(self.PATCH + "BookInfoProvider") as provider,
            patch(self.PATCH + "find_works", return_value=([candidate], None)),
        ):
            provider.return_value.get_book_info.return_value = info
            result = self._create(
                {"title": "Mine", "isbn": "9780306406157"},
                collect_missing_attributes=True,
                collect_works=True,
            )
        self.assertEqual((result.book.title, result.book.author), ("Mine", "Scraped Author"))
        self.assertEqual(list(result.book.works.values_list("title", "number_of_pages")), [("Story", 10)])

    def test_view_rejects_other_methods_and_disables_improve_without_key(self):
        from library.forms import NewBookForm

        get_user_model().objects.create_superuser("u", password="p")
        self.client.login(username="u", password="p")
        self.assertEqual(self.client.put(reverse("library:book_new")).status_code, 405)
        with patch.dict("os.environ", {}, clear=True):
            self.assertTrue(NewBookForm().fields["improve_description"].disabled)


class TestBookSaveHasNoSideEffects(TestCase):
    """Saving a book never touches the network; cover and embedding work is explicit."""

    def test_plain_save_makes_no_network_calls(self):
        from library.models import Book

        book = Book(title="T", author="A", image_link="https://example.com/c.jpg")
        with (
            patch("requests.get") as get,
            patch("library.images.fetch.fetch_image") as fetch,
            patch("library.services.book_embedder.BookEmbedder") as embedder,
        ):
            book.save()
            book.title = "T2"
            book.save()
        get.assert_not_called()
        fetch.assert_not_called()
        embedder.assert_not_called()

    def test_refresh_cover_downloads_once_for_thumbnail_and_border_color(self):
        import io

        from PIL import Image

        from library.models import Book, ImageData
        from library.services.book_images import refresh_cover

        buf = io.BytesIO()
        Image.new("RGB", (20, 20), (255, 0, 0)).save(buf, format="PNG")
        book = Book(title="T", author="A", image_link="https://example.com/c.png")
        book.save()
        with patch("library.services.book_images.fetch_image", return_value=buf.getvalue()) as fetch:
            self.assertTrue(refresh_cover(book))
        fetch.assert_called_once()
        self.assertTrue(ImageData.objects.filter(book=book).exists())
        self.assertEqual(Book.objects.get(pk=book.pk).image_border_color, "ff0000")

    def test_refresh_cover_failure_is_logged_not_raised(self):
        from library.models import Book, ImageData
        from library.services.book_images import refresh_cover

        book = Book(title="T", author="A", image_link="https://example.com/c.png")
        book.save()
        with (
            patch("library.services.book_images.fetch_image", side_effect=OSError("down")),
            self.assertLogs("library.services.book_images", "ERROR"),
        ):
            self.assertFalse(refresh_cover(book))
        self.assertFalse(ImageData.objects.filter(book=book).exists())
